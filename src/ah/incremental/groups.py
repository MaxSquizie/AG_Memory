from dataclasses import dataclass

from .prefix_pairs import PrefixPairs, Arc
from .morphology import Morph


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
                a.label in {"amod", "nmod", "nummod", "flat", "compound", "conj", "cc"}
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


def project(prefix, indices):
    local = PrefixPairs()
    for i in indices:
        local.append(prefix.tokens[i], prefix.domains[i])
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
            "How does the detached opening relate to the clause?",
            ("Independent address or interjection", "Argument or separate assertion"),
        )
        == 0
    ):
        return
    arcs = list(edges)
    for i in range(split + 1):
        role, variants = removed.get(i, ("punct", prefix.domains[i]))
        if len(variants) > 1:
            labels = tuple(f"{v.lemma} ({', '.join(sorted(v.grammemes))})" for v in variants)
            index = choose(i, i, "morphology", "Which form fits the detached constituent?", labels)
            if index is None:
                return
            forms[i] = variants[index]
        else:
            forms[i] = variants[0]
        arcs.append(Arc(root, i, role, forms[root], forms[i], "detached"))
    return forms, tuple(arcs), root


def insertion(prefix, parse, choose):
    tokens = prefix.tokens
    commas = [i for i, t in enumerate(tokens) if t.surface == ","]
    if len(commas) != 2:
        return
    left, right = commas
    if not left or right <= left + 1 or right == len(tokens) - 1:
        return
    if any(
        f.pos == "VERB" and not f.correction for domain in prefix.domains[left + 1 : right] for f in domain
    ):
        return
    indices = (*range(left), *range(right + 1, len(tokens)))
    parsed = parse(indices)
    if not parsed:
        return
    forms, edges, root = parsed
    if not any(a.label == "nsubj" for a in edges):
        return
    host = forms[left - 1]
    matches = [
        f for f in prefix.domains[right - 1] if f.pos == "NOUN" and f.case == host.case and host.pos == "NOUN"
    ]
    options = ["Parenthetical comment", "Clarification or argument"]
    if matches:
        options.append("Apposition to the preceding noun")
    selected = choose(
        left + 1,
        right - 1,
        "group",
        "How does the enclosed group relate to the main clause?",
        tuple(options),
    )
    if selected != 0:
        return
    arcs = list(edges)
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
                "Which form fits the parenthetical?",
                tuple(f"{v.lemma} ({', '.join(sorted(v.grammemes))})" for v in choices),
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
    return forms, tuple(arcs), root


def abbreviation(prefix, parse, choose, regions):
    tokens = prefix.tokens
    pairs = [
        i for i in range(2, len(tokens) - 2) if tokens[i].surface == "(" and tokens[i + 2].surface == ")"
    ]
    if len(pairs) != 1:
        return
    (i,) = pairs
    name = tokens[i + 1].surface
    if not name.isalpha() or not 2 <= len(name) <= i:
        return
    members = tuple(range(i - len(name), i))
    if "".join(tokens[j].surface[0].casefold() for j in members) != name.casefold():
        return
    indices = (*range(i), *range(i + 3, len(tokens)))
    parsed = parse(indices)
    if not parsed:
        return
    forms, edges, root = parsed
    hosts = [
        a.dependent
        for a in edges
        if a.head == root
        and a.label in {"nsubj", "obj", "iobj"}
        and connected_members(edges, a.dependent) == members
    ]
    if len(hosts) != 1:
        return
    (host,) = hosts
    regions.append(Region("abbreviation", (*members, i + 1), host, evidence=(name,)))
    if (
        choose(
            members[0],
            i + 2,
            "designation",
            "Does the parenthesized abbreviation identify the preceding group?",
            ("Explicit short name", "Different meaning"),
        )
        != 0
    ):
        return
    arcs = list(edges)
    for j in range(i, i + 3):
        forms[j] = (
            Morph(lemma=tokens[j].surface, pos=None, source="notation")
            if j == i + 1
            else prefix.domains[j][0]
        )
        arcs.append(
            Arc(
                root,
                j,
                "parataxis" if j == i + 1 else "punct",
                forms[root],
                forms[j],
                "detached",
            )
        )
    return forms, tuple(arcs), root
