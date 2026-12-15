import hashlib
import json
import platform
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

from ah.incremental.compiler import Anchor, compile_prefix
from ah.incremental.constraints import TableFactor
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs
from scripts.measure_incremental_gsd import edge, gold_trees


def address(tokens):
    return [(t.surface, t.start, t.end) for t in tokens]


def audit(case, rows, flat):
    tokens = occurrences(case["text"])
    prefix = PrefixPairs()
    for token in tokens:
        prefix.append(token)
    aligned = [t.surface for t in tokens] + (
        [case["terminal_ignored_for_syntax"]] if case["terminal_ignored_for_syntax"] else []
    ) == [r[1] for r in rows]
    item = dict(
        id=case["nodeid"],
        flat=flat["status"],
        tree=flat["gold"],
        tokens=address(tokens),
        aligned=aligned,
        forms=[
            [[m.lemma, m.pos, sorted(m.grammemes), m.source, m.correction] for m in d] for d in prefix.domains
        ],
    )
    if not aligned:
        return dict(item, first="alignment", expected=[r[1] for r in rows])
    compiled = compile_prefix(prefix, closed=True)
    supports = compiled.solve().supports()
    words = []
    joint = compiled
    viable = bool(supports)
    for i, row in enumerate(rows[: len(tokens)]):
        h, label = int(row[6]), row[7]
        local = {(a.head + 1, a.label, a.rule) for a in prefix.arcs if a.dependent == i}
        key = "head", i
        if Anchor.ROOT in compiled.domains[key]:
            local.add((0, "root", "finite"))
        options = [(v,) for v in compiled.domains[key] if edge(v) == (h, label)]
        if not prefix.domains[i]:
            loss = "no_forms"
        elif not any(a == h for a, b, c in local):
            loss = "missing" if h else "root"
        elif not any((a, b) == (h, label) for a, b, c in local):
            loss = "label"
        elif not options:
            loss = "assembly"
        elif not any(v in supports.get(key, ()) for (v,) in options):
            loss = "unsupported"
        else:
            loss = None
        if viable:
            joint = replace(joint, factors=(*joint.factors, TableFactor((key,), options)))
            viable = not loss and joint.solve().exists
            if not viable and not loss:
                loss = "incompatible"
        words.append(dict(gold=(h, label), local=sorted(local), loss=loss))
    assert bool(viable) == bool(flat["gold"])
    return dict(
        item,
        words=words,
        first=next(
            (w["loss"] for w in words if w["loss"] in {"missing", "label", "no_forms", "root"}),
            "present" if viable else "global",
        ),
    )


def main(selection, corpus, raw, target):
    data = json.loads(raw.read_text())
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (selection, corpus)}
    assert data["sha256"] == hashes
    cases = json.loads(selection.read_text())["records"]
    trees = dict(gold_trees(corpus))
    records = []
    for c, r in zip(cases, data["records"], strict=True):
        assert c["nodeid"] == r["nodeid"]
        records.append(audit(c, trees[c["nodeid"]], r))
    counts = Counter()
    for record in records:
        for word in record.get("words", []):
            if word["gold"][0]:
                counts[
                    word["loss"] if word["loss"] in {"missing", "label", "no_forms"} else "supported_locally"
                ] += 1
    summary = dict(
        sha256=hashes,
        python=platform.python_version(),
        pymorphy3=version("pymorphy3"),
        dictionary=version("pymorphy3-dicts-ru"),
        revision=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        first=Counter(r["first"] for r in records),
        arcs=counts,
    )
    print(summary)
    target.write_text(
        json.dumps(summary, ensure_ascii=False)[:-1]
        + ', "records":[\n'
        + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in records)
        + "\n]}\n"
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
