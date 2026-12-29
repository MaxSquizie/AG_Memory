from .probe_templates import Axis, form_rows
from dataclasses import dataclass, replace

from .prefix_pairs import PrefixPairs, Arc
from .morphology import Morph, discourse_form


@dataclass(frozen=True, slots=True)
class Region:
    kind: str
    members: tuple[int, ...]
    head: int
    parent: int | None = None
    evidence: tuple = ()


def ranges(tokens, members):
    intervals = []
    previous = None
    for i in sorted(set(members)):
        if previous is not None and previous + 1 == i:
            intervals[-1] = (intervals[-1][0], tokens[i].end)
        else:
            intervals.append((tokens[i].start, tokens[i].end))
        previous = i
    return tuple(intervals)


def unit_members(reading, index):
    return connected_members(reading.arcs, index)


def connected_members(arcs, index):
    members = {index}
    while True:
        previous = len(members)
        members.update(
            a.dependent
            for a in arcs
            if a.head in members
            and (
                a.label
                in {
                    "amod",
                    "nmod",
                    "appos",
                    "clarification",
                    "nummod",
                    "flat",
                    "compound",
                    "conj",
                    "cc",
                }
                or a.rule in {"attribute_degree", "infinitive_object", "predicate_case"}
                or (a.label == "punct" and a.rule in {"series", "detached_member"})
                or (a.label == "case" and a.head != index)
            )
        )
        if len(members) == previous:
            return tuple(sorted(members))


def delimit(stack, surface):
    pairs = {"«": "»", "(": ")", "[": "]", "{": "}", "„": "“", "“": "”", '"': '"'}
    if surface == "``" and (not stack or stack[-1]!="``"):
        stack.append(surface)
        return
    if stack and stack[-1]=="``" and surface in {"&#39;&#39;","&apos;&apos;"}:
        stack.pop()
        return
    if stack and stack[-1] == surface:
        stack.pop()
    elif surface in pairs:
        stack.append(pairs[surface])


def project(prefix, indices, *, previous=None, overrides=None):
    """Reuse unchanged pairs in a contiguous span with a fixed left edge."""
    from .centres import pair_links

    indices = tuple(indices)
    tokens, domains = prefix.tokens, prefix.domains
    contiguous = bool(indices) and indices[-1] - indices[0] == len(indices) - 1
    overrides = overrides or {}
    local = previous if previous is not None else PrefixPairs()
    if previous is not None and (
        not contiguous
        or len(local._tokens) > len(indices)
        or any(tokens[i] != t for i, t in zip(indices, local._tokens))
    ):
        local = PrefixPairs()
    for j, i in enumerate(indices):
        domain = overrides.get(i, domains[i])
        if j < len(local._tokens):
            if local._domains[j] != domain:
                local.replace_readings(j, domain)
            continue
        if not contiguous or any((k, i) not in prefix._pairs for k in indices[:j]):
            local.append(tokens[i], domain)
            continue
        # Complete checks before exposing the new token, including on exhaustion.
        changed = {}
        if overrides:
            for k in indices[:j]:
                if i in overrides or k in overrides:
                    left = k - indices[0]
                    first = local._domains[left]
                    changed[left] = (
                        local._check_pair(left, j, first, domain),
                        tuple(pair_links(left, j, first, domain)),
                    )
        local.append(tokens[i], domain, evaluate=False)
        for k in indices[:j]:
            left = k - indices[0]
            if left in changed:
                local._pairs[left, j], local._predications[left, j] = changed[left]
                local.pair_checks += 1
                local.reading_checks += 2 * len(local._domains[left]) * len(domain)
                continue
            for dest, src in (
                (local._pairs, prefix._pairs),
                (local._predications, prefix._predications),
            ):
                dest[left, j] = tuple(
                    replace(
                        a, head=a.head - indices[0], dependent=a.dependent - indices[0]
                    )
                    for a in src[k, i]
                )
    return local


def detached(prefix, parse, choose):
    tokens = prefix.tokens
    commas = [i for i, t in enumerate(tokens) if t.surface == ","]
    if not commas:
        return
    split = commas[0]
    if not split:
        return
    removed = {}
    first = tuple(f for f in prefix.domains[0] if f.pos == "INTJ" and not f.correction)
    if split == 1 and first:
        removed[0] = ("discourse", first)
        split = commas[1] if len(commas) > 1 else split
    begin = 2 if removed else 0
    if split > begin:
        head = split - 1
        nominal = tuple(
            f
            for f in prefix.domains[head]
            if f.pos == "NOUN" and f.case in {"nomn", "voct"} and not f.correction
        )
        if not nominal:
            return
        from ah.russian_grammar.rules import attribute_agrees

        for i in range(begin, head):
            adjectives = tuple(
                a
                for a in prefix.domains[i]
                if a.pos == "ADJF" and not a.correction and all(attribute_agrees(a, n) for n in nominal)
            )
            if not adjectives:
                return
            removed[i] = ("vocative", adjectives)
        removed[head] = ("vocative", nominal)
    if not removed or split + 1 >= len(tokens):
        return
    indices = tuple(range(split + 1, len(tokens)))
    result = parse(indices)
    if not result:
        return
    forms, edges, root = result
    if not any(a.label == "nsubj" for a in edges):
        return
    if (
        not choose(
            0,
            split,
            "detached",
            Axis.DETACHED,
            ("Independent address or interjection", "Argument or separate assertion"),
        )
        == 0
    ):
        return
    arcs = list(edges)
    for i in range(split + 1):
        role, variants = removed.get(i, ("punct", prefix.domains[i]))
        if len(variants) > 1:
            labels = form_rows(variants)
            index = choose(i, i, "morphology", Axis.MORPHOLOGY, labels)
            if index is None:
                return
            forms[i] = variants[index]
        else:
            forms[i] = variants[0]
        arcs.append(Arc(root, i, role, forms[root], forms[i], "detached"))
    return forms, tuple(arcs), root


def discourse(prefix, parse, choose, regions):
    tokens = prefix.tokens
    candidates = {}
    for i, (token, domain) in enumerate(zip(tokens, prefix.domains, strict=True)):
        if i and token.surface.istitle():
            continue
        form = discourse_form(token, domain)
        if form:
            candidates[i] = form
    if not candidates:
        return
    first, last = min(candidates), max(candidates)
    if last - first + 1 != len(candidates):
        return
    left, right = first, last + 1
    if left and tokens[left - 1].surface == ",":
        left -= 1
    if right < len(tokens) and tokens[right].surface == ",":
        right += 1
    kept = tuple(i for i in range(len(tokens)) if i < left or i >= right)
    if not kept:
        if all(f.pos == "INTJ" for f in candidates.values()):
            regions.append(Region("discourse", tuple(candidates), first))
        return
    if left and right < len(tokens) and (left != first) != (right != last + 1):
        return
    if not any(any(f.pos == "VERB" and not f.correction for f in prefix.domains[i]) for i in kept):
        return
    parsed = parse(kept)
    if not parsed:
        return
    forms, edges, root = parsed
    if not any(a.head == root and a.label == "nsubj" for a in edges):
        return
    if choose(
        first, last, "detached", Axis.DETACHED,
        ("Interjection or filler", "Meaningful part of the sentence"),
    ) != 0:
        return
    arcs = list(edges)
    for i in range(left, right):
        forms[i] = candidates.get(i, prefix.domains[i][0])
        label = "discourse" if i in candidates else "punct"
        arcs.append(Arc(root, i, label, forms[root], forms[i], "detached"))
    return forms, tuple(arcs), root


def insertion(prefix, parse, choose):
    tokens = prefix.tokens
    commas = [i for i, t in enumerate(tokens) if t.surface == ","]
    spans = list(zip(commas[::2], commas[1::2]))
    if not spans or len(commas) % 2:
        return
    omitted = set()
    for left, right in spans:
        if not left or right <= left + 1 or right == len(tokens) - 1 or left - 1 in omitted:
            return
        if any(f.pos == "VERB" and not f.correction for domain in prefix.domains[left + 1:right] for f in domain):
            return
        omitted.update(range(left, right + 1))
    parsed = parse(tuple(i for i in range(len(tokens)) if i not in omitted))
    if not parsed:
        return
    forms, edges, root = parsed
    if not any(a.label == "nsubj" for a in edges):
        return
    arcs = list(edges)
    for left, right in spans:
        if not insert_span(prefix, forms, arcs, root, left, right, choose):
            return
    return forms, tuple(arcs), root


def insert_span(prefix, forms, arcs, root, left, right, choose):
    from .nominal_projection import detached_layouts

    layouts = tuple(detached_layouts(prefix, forms[left-1], left, right))
    options = tuple(dict.fromkeys(x.kind for x in layouts)) + ("Parenthetical comment",)
    if len(options)==1:
        options += ("Unresolved insertion",)
    selected = choose(left + 1, right - 1, "group", Axis.GROUP, options)
    if selected is None or options[selected]=="Unresolved insertion":
        return
    if options[selected]!="Parenthetical comment":
        from .nominal_projection import resolve_forms
        layout = resolve_forms([x for x in layouts if x.kind==options[selected]], choose)
        if not layout:
            return
        forms.update(layout.forms)
        for h,label,d in layout.edges:
            rule = "attribute_degree" if label=="advmod" else "detached_member"
            arcs.append(Arc(h,d,label,forms[h],forms[d],rule))
        for j in (left,right):
            forms[j]=prefix.domains[j][0]
            arcs.append(Arc(left-1,j,"punct",forms[left-1],forms[j],"detached_member"))
        return True
    for i in range(left, right + 1):
        choices = tuple(f for f in prefix.domains[i] if not f.correction)
        if not choices:
            return
        index = (
            0
            if len(choices) == 1
            else choose(
                i,
                i,
                "morphology",
                Axis.MORPHOLOGY,
                form_rows(choices),
            )
        )
        if index is None:
            return
        forms[i] = choices[index]
        arcs.append(
            Arc(
                root,
                i,
                "punct" if i in (left, right) else "parataxis",
                forms[root],
                forms[i],
                "detached",
            )
        )
    return True


def abbreviation(prefix, parse, choose, regions):
    tokens = prefix.tokens
    stack = []
    pairs = []
    for i, t in enumerate(tokens):
        was = len(stack)
        delimit(stack, t.surface)
        if was == 1 and not stack and i >= 3 and tokens[i-2].surface in {"(", "["}:
            pairs.append(i-2)
    if stack or not pairs:
        return
    omitted = {j for i in pairs for j in range(i,i+3)}
    parsed = parse(tuple(j for j in range(len(tokens)) if j not in omitted))
    if not parsed:
        return
    forms, edges, root = parsed
    arcs = list(edges)
    for i in pairs:
        name = tokens[i + 1].surface
        hosts = [(a.dependent, connected_members(edges,a.dependent)) for a in edges
                 if a.head == root and a.label in {"nsubj", "obj", "iobj"}]
        hosts = [(h, m) for h,m in hosts if len(m) > 1 and m[-1] == i-1 and m == tuple(range(m[0],i))]
        if len(hosts) != 1 or not name.isalpha() or len(name) < 2:
            return
        host, members = hosts[0]
        initials = "".join(tokens[j].surface[0] for j in members)
        if name.casefold() != initials.casefold() and (len(name) == len(initials) or not name.isupper()):
            return
        if choose(members[0], i+2, "designation",
                  Axis.EQUIVALENCE,
                  ("Explicit short name", "Different meaning")) != 0:
            return
        regions.append(Region("abbreviation", (*members, i+1), host, evidence=(name,)))
        for j in range(i, i+3):
            forms[j] = Morph(lemma=name, pos=None, source="notation") if j == i+1 else prefix.domains[j][0]
            arcs.append(Arc(root,j,"parataxis" if j == i+1 else "punct",forms[root],forms[j],"detached"))
    return forms, tuple(arcs), root
