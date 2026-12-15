import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from ah.incremental.compiler import Anchor, Compiled, compile_prefix
from ah.incremental.constraints import TableFactor
from ah.incremental.driver import Driver, Turn
from ah.incremental.prefix_pairs import PrefixPairs
from scripts.measure_incremental_gsd import gold_trees


def project(value):
    if value is Anchor.ROOT:
        return (0, "root")
    a = value.arc
    return (
        a.head + 1,
        {"neg": "advmod", "flat": "flat:name" if a.rule == "proper_name" else "flat"}.get(a.label, a.label),
    )


def flat_space(step, gold):
    prefix = PrefixPairs()
    for t, d in zip(step.tokens, step.domains, strict=True):
        prefix.append(t, d)
    compiled = compile_prefix(prefix, closed=True)
    solution = compiled.solve()
    if not solution.exists:
        return False, None
    supports = solution.supports()
    edges = []
    constraints = []
    for i, arc in enumerate(gold):
        key = "head", i
        options = {project(v) for v in supports[key]}
        edges.append(next(iter(options)) if len(options) == 1 else None)
        constraints.append(TableFactor((key,), [(v,) for v in supports[key] if project(v) == arc]))
    joint = replace(compiled, factors=(*compiled.factors, *constraints)).solve().exists
    return joint, edges if None not in edges else None


def observe(text, key, selector):
    calls = []
    original = Compiled.solve

    def capture(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        calls.append((len(self.versions), result.count))
        return result

    with patch.object(Compiled, "solve", capture):
        steps = Driver(selector).process(text, Turn(key))
    return [s for s in steps if s.boundary], calls


def evaluate(case, rows, selector=None):
    key = case["nodeid"]
    steps, calls = observe(case["text"], key, selector)
    tail = case["terminal_ignored_for_syntax"]
    view = [t for s in steps for t in (getattr(s, "syntax_tokens", ()) or s.tokens)]
    words = [t.surface for t in view]
    native = view == [t for s in steps for t in s.tokens]
    result = dict(
        id=key,
        tokens=[(t.surface, t.start, t.end) for t in view],
        fragments=len(steps),
        solves=calls,
        regions=[(z.kind, z.members, z.head) for s in steps for z in s.decision.regions],
        issues=sorted({(x.subcode or x.code, x.disposition or "") for s in steps for x in s.decision.issues}),
        admissible=[s.decision.admissible for s in steps],
        probes=[(p.slot, p.span, p.responses, p.effect) for s in steps for p in s.decision.probes],
    )
    if words + ([tail] if tail else []) != [r[1] for r in rows] or len(steps) != 1:
        return dict(result, status="alignment" if len(steps) == 1 else "boundaries")
    step = steps[0]
    gold = [(int(r[6]), r[7]) for r in rows[: len(words)]]
    present, selected = flat_space(step, gold) if native else (False, None)
    syntax = getattr(step, "syntax", None)
    result["flat"] = present
    if syntax is not None:
        result["local"] = syntax.local
        result["options"] = syntax.options
        result["states"] = syntax.states
        result["joint"] = syntax.contains(gold)
        present |= result["joint"]
        if selected is None:
            selected = syntax.selected
    reading = step.decision.reading
    if reading and native:
        result["reading"] = [(a.head, a.dependent, a.label, a.rule) for a in reading.arcs]
        if len(reading.roots) == 1:
            from ah.incremental.compiler import Attachment

            mapping = {a.dependent: project(Attachment(a)) for a in reading.arcs}
            mapping[reading.roots[0]] = (0, "root")
            if len(mapping) == len(gold) == len(reading.arcs) + 1:
                selected = [mapping[i] for i in range(len(gold))]
                present |= selected == gold
    result.update(present=present, status="selected" if selected else "open", correct=selected == gold)
    if selected:
        full = selected + ([(selected.index((0, "root")) + 1, "punct")] if tail else [])
        reference = [(int(r[6]), r[7]) for r in rows]
        result.update(
            arcs=selected,
            n=len(gold),
            uas=sum(a[0] == b[0] for a, b in zip(selected, gold)),
            las=sum(a == b for a, b in zip(selected, gold)),
            n_full=len(rows),
            las_full=sum(a == b for a, b in zip(full, reference)),
            uas_full=sum(a[0] == b[0] for a, b in zip(full, reference)),
            las_base=sum(
                a[0] == b[0] and a[1].split(":")[0] == b[1].split(":")[0] for a, b in zip(full, reference)
            ),
        )
    return result


def main(selection, corpus, target):
    trees = dict(gold_trees(corpus))
    cases = json.loads(selection.read_text())["records"]
    results = [evaluate(c, trees[c["nodeid"]]) for c in cases]
    totals = {
        key: sum(r.get(key, 0) for r in results)
        for key in (
            "flat",
            "present",
            "correct",
            "uas",
            "las",
            "n",
            "uas_full",
            "las_full",
            "las_base",
            "n_full",
        )
    }
    totals["statuses"] = Counter(r["status"] for r in results)
    print(totals)
    target.write_text(
        json.dumps(totals)[:-1]
        + ', "records":[\n'
        + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in results)
        + "\n]}\n"
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
