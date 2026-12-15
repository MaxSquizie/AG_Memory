import json
import sys
from pathlib import Path
from collections import Counter

from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.morphology import occurrences
from scripts.measure_incremental_gsd import gold_trees


def trace(case, gold, record):
    step=PrefixPairs()
    for t in occurrences(case["text"]):
        step.append(t)
    words = [row[1] for row in gold]
    if case["terminal_ignored_for_syntax"]:
        words = words[:-1]
    result = {
        "id": case["nodeid"],
        "csp": record["status"],
        "gold": record["gold"],
    }
    if [t.surface for t in step.tokens] != words:
        return dict(result, first="alignment")
    for i, domain in enumerate(step.domains):
        if not domain:
            return dict(result, first="morphology", index=i)
    pairs = {(a.head + 1, a.dependent, a.label) for a in step.arcs}
    for i, row in enumerate(gold[: len(words)]):
        if row[6] != "0" and (int(row[6]), i, row[7]) not in pairs:
            return dict(result, first="pair", index=i, relation=row[7])
    return dict(result, first="global" if not record["gold"] else "present")


if __name__ == "__main__":
    selection, corpus, raw, target = map(Path, sys.argv[1:])
    trees = dict(gold_trees(corpus))
    data = json.loads(raw.read_text())
    cases = json.loads(selection.read_text())["records"]
    rows = [
        trace(c, trees[c["nodeid"]], r)
        for c, r in zip(cases, data["records"], strict=True)
        if c["nodeid"] == r["nodeid"]
    ]
    assert len(rows) == len(cases)
    report = dict(
        sha256=data["sha256"],
        statuses=data["statuses"],
        gold_present=data["gold_present"],
        prefixes=data["prefixes"],
        tokens=data["tokens"],
        uas=data["uas"],
        las=data["las"],
        stages=Counter(r["first"] for r in rows),
        records=rows,
    )
    print(report["stages"])
    target.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
