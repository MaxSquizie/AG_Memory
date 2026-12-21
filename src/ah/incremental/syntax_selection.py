from .probe_templates import Contrast
from dataclasses import replace

from .compiler import Reading
from .diagnostics import issue
from .prefix_pairs import Arc
from .probes import ask, describe
from .scopes import Scope
from .slots import validate_slots


def choose_dependencies(forest, source, text, selector):
    probes = []
    uid, start, end = source
    while selector and forest.count:
        sites = [
            (len(options), i)
            for i, options in enumerate(forest.options)
            if len(options) > 1 and any(rel != "punct" for _, rel in options)
        ]
        if not sites:
            break
        _, i = min(sites)
        edges = forest.options[i]
        token = forest.tokens[i]
        options = tuple(
            f"{rel} · {describe(forest.tokens, h - 1)}" if h else "Main predicate" for h, rel in edges
        )
        probe, answer = ask(
            selector,
            uid,
            (token.start, token.end),
            text[start:end],
            Contrast(("structure",), describe(forest.tokens, i),
                     tuple({"dependency": rel, "governing_word": describe(forest.tokens, h-1) if h else "root"}
                           for h, rel in edges) if len({h for h, _ in edges}) == 1 or len({rel for _,rel in edges}) == 1 else ()),
            options,
            slot="structure",
            offset=start,
            grounds=("joint_dependencies", f"supported_readings={forest.count}"),
        )
        if answer in (None, "?", "0"):
            probes.append(probe)
            break
        reduced = forest.restrict(i, edges[int(answer) - 1])
        if not 0 < reduced.count < forest.count:
            raise ValueError("UNSUPPORTED_DEPENDENCY")
        probes.append(replace(probe, reduction=(forest.count, reduced.count)))
        forest = reduced
    return forest, tuple(probes)


def unique_reading(forest):
    if forest.count != 1:
        return
    (root,) = forest.tops
    forms = [None] * len(forest.tokens)
    arcs = []
    todo = [root]
    while todo:
        key = todo.pop()
        i, m = forest.forms[key[2]]
        forms[i] = m
        if key[1] == key[0] + 1:
            continue
        ((head, dep, label),) = forest.paths[key]
        j, n = forest.forms[dep[2]]
        if label == "advmod" and n.pos == "PRCL":
            if n.lemma != "не" or j + 1 != i:
                return
            label = "neg"
        rule = "joint_dependencies"
        if label == "obl:agent":
            label = "obl"
            rule = "passive_agent"
        elif label == "obl" and m.pos == "PRTS" and n.case == "ablt":
            rule = "passive_oblique"
        arcs.append(Arc(i, j, label, m, n, rule))
        todo.extend((head, dep))
    return Reading(
        tuple(forms), tuple(sorted(arcs, key=lambda a: a.dependent)), (forest.forms[root[2]][0],), ()
    )


def short_projection(forest, decision, text, selector):
    if not forest.count or decision.complete or decision.probes or decision.regions or decision.recovery:
        return decision, forest
    if not all(forest.forms[key[2]][1].pos in {"ADJS", "PRTS", "VERB"}
               and not forest.forms[key[2]][1].correction for key in forest.tops):
        return decision, forest
    supported = {"nsubj", "nsubj:pass", "amod", "nmod", "obl", "obl:agent", "case", "advmod", "root"}
    if not all(any(rel in supported for _, rel in choices) for choices in forest.options):
        return decision, forest
    if any(forest.forms[key[2]][1].pos == "VERB" for key in forest.tops):
        if forest.count != 1 or any(f.pos in {"CONJ", "PRCL"} for _,f in forest.forms):
            return decision, forest
    forest, probes = choose_dependencies(forest, decision.source, text, selector)
    if probes and probes[-1].effect in {"invalid", "uncertain", "rejected"}:
        last = probes[-1]
        reason = {"invalid": "PROBE_NO_ANSWER", "uncertain": "AMBIGUOUS", "rejected": "NO_ALTERNATIVE"}[
            last.effect
        ]
        return replace(
            decision,
            probes=probes,
            issues=(issue(reason, (decision.source[0], *last.span), last, terminal=True),),
        ), forest
    reading = unique_reading(forest)
    if not reading or not any(a.label in {"nsubj", "nsubj:pass"} for a in reading.arcs):
        return replace(decision, probes=probes), forest
    (root,) = reading.roots
    for arc in reading.arcs:
        allowed = (
            {"nsubj", "nsubj:pass", "obl", "advmod", "neg"} if arc.head == root else {"amod", "nmod", "case"}
        )
        if arc.label not in allowed or (arc.label == "amod" and arc.dependent_reading.pos != "ADJF"):
            return replace(decision, probes=probes), forest
    candidate = replace(
        decision,
        complete=True,
        readings=1,
        reading=reading,
        scope=Scope("ATOM", (), (root,)),
        probes=probes,
        expectations=(),
        issues=(),
        exclusions=(),
    )
    return validate_slots(candidate, forest.tokens, text, selector), forest
