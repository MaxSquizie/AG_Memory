"""Reopen a broken prefix from right to left without committing a provisional choice."""

from dataclasses import dataclass

from .compiler import compile_prefix
from .costs import charge
from .morphology import Morph, lexical_readings
from .reference import compatible, reference_sites


@dataclass(frozen=True, slots=True)
class Review:
    target: int
    visited: tuple[int, ...] = ()
    # Each entry has a complete grammatical witness in a separate branch.
    alternatives: tuple[tuple[int, tuple[Morph, ...]], ...] = ()
    context: bool = False
    # Possible edges of the incoming word, never assertions or chosen roles.
    links: tuple[tuple[int, str, int], ...] = ()
    reopened: tuple[int, ...] = ()


def changed_support(previous, chart):
    # The chart has already solved these branches, so use its joint supports.
    # Local form IDs can change when tokenisation or domains change.
    if (
        not previous
        or not previous.count
        or not chart.count
        or previous.tokens != chart.tokens[:-1]
    ):
        return
    target = len(previous.tokens)
    visited = tuple(range(target - 1, -1, -1))
    changed = tuple(
        i
        for i in visited
        if {previous.forms[v][1] for v in previous.supported_forms[i]}.isdisjoint(
            chart.forms[v][1] for v in chart.supported_forms[i]
        )
    )
    if changed:
        links = tuple(
            (h - 1, label, dep)
            for dep, edges in enumerate(chart.options)
            for h, label in edges
            if h and target in (h - 1, dep)
        )
        return Review(target, visited, links=links, reopened=changed)


def retry_links(chart, start, end, seen):
    """Walk the packed derivations backwards, once per state, not once per tree."""
    stack = list(chart.spans.get((start, end), ()))
    links = set()
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        for head, dep, label in chart.paths.get(state, ()):
            charge("structure")
            h, d = chart.forms[head[2]][0], chart.forms[dep[2]][0]
            if end - 1 in (h, d):
                links.add((h, label, d))
            # The incoming word is in the rightmost child.
            stack.append(head if head[1] == end else dep)
    return tuple(sorted(links))


def historical_match(forms, history, turn):
    for step in history:
        d = step.decision
        if (
            not step.boundary
            or step.discourse_scope != turn.scope
            or not d.admissible
            or not d.reading
        ):
            continue
        if turn.reply_to and d.source[0] != turn.reply_to:
            continue
        for index in reference_sites(d.reading):
            prior = d.reading.morphology[index]
            for form in forms:
                if form.pos == prior.pos == "NOUN" and form.lemma != prior.lemma:
                    continue
                if compatible(form, {"number": prior.number, "gender": prior.gender}):
                    return True
    return False


def reconsider(
    prefix,
    chart,
    turn,
    history,
    working_set=None,
    source=None,
    text=None,
):
    target = len(prefix.tokens) - 1
    domains = prefix.domains
    forms = tuple(
        f
        for f in domains[target]
        if f.pos in {"NOUN", "NPRO"}
        and f.person not in {"1per", "2per", "1st", "2nd"}
        and not f.correction
    )
    if forms:
        if working_set is None:
            match = historical_match(forms, history, turn)
        else:
            match = working_set.matches_open(
                source, turn.scope, text, prefix.tokens[target], forms
            )
        if match:
            return Review(target, context=True)

    # Keep the original readings in the trial so that an edit is never mandatory.
    links = ()
    visited = []
    edits = {}
    # Each state can be reached from several longer spans.
    seen = set()
    for index in range(target - 1, -1, -1):
        visited.append(index)
        # Reuse the subtrees built for every earlier form, including ones
        # absent from a formerly complete prefix. Longer spans validate the
        # attachment against more left context.
        if chart.spans.get((index, target + 1)):
            links = tuple(
                sorted(set(links).union(retry_links(chart, index, target + 1, seen)))
            )
    for index in (*visited, target):
        domain = domains[index]
        if not any(f.open_nominal for f in domain) or any(f.correction for f in domain):
            continue
        proposals = tuple(f for f in lexical_readings(prefix.tokens[index]) if f.correction)
        if proposals:
            edits[index] = proposals

    alternatives = []
    if edits:
        # One variable per occurrence. The solution stores compatible states
        # across separators, never a list of spelling combinations.
        branch = prefix.branch_with_edits(edits)
        result = compile_prefix(branch, closed=True).solve()
        if result.exists:
            supports = result.supports()
            for index, proposals in edits.items():
                allowed = supports["morph", index]
                valid = tuple(f for f in proposals if f in allowed)
                if valid:
                    alternatives.append((index, valid))
    return Review(target, tuple(visited), tuple(alternatives), links=links)
