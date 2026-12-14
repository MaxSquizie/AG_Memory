import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

from ah.incremental.compiler import Anchor, compile_prefix
from ah.incremental.constraints import TableFactor
from ah.incremental.incremental_solver import IncrementalSolver
from ah.incremental.prefix_pairs import PrefixPairs
from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import TOKEN


def gold_trees(path):
    for block in path.read_text().strip().split("\n\n"):
        rows = [
            line.split("\t")
            for line in block.splitlines()
            if line.split("\t")[0].isdigit()
        ]
        key = next(
            line.split(" = ")[1]
            for line in block.splitlines()
            if line.startswith("# sent_id")
        )
        yield key, rows


def edge(value):
    if value == Anchor.ROOT:
        return 0, "root"
    return value.arc.head + 1, value.arc.label


def evaluate(case, rows):
    prefix = PrefixPairs()
    solver = IncrementalSolver()
    for match in TOKEN.finditer(case["text"]):
        if match.start() >= len(case["text"]) - len(
            case["terminal_ignored_for_syntax"]
        ):
            break
        prefix.append(Occurrence(match[0], match.start(), match.end()))
        compiled = compile_prefix(prefix, closed=True)
        result = compiled.solve(solver)
        batch = compiled.solve()
        if result.count != batch.count or result.supports() != batch.supports():
            raise AssertionError((case["nodeid"], match.start()))
    words = [t.surface for t in prefix.tokens]
    info = dict(prefixes=len(words), count=result.count, metrics=asdict(result.metrics))
    if not result.exists:
        return dict(
            info,
            status="REFUSED",
            reasons=[asdict(d) for d in compiled.diagnose(result)],
            gold=False,
        )
    if [r[1] for r in rows] != words + (
        [case["terminal_ignored_for_syntax"]]
        if case["terminal_ignored_for_syntax"]
        else []
    ):
        return dict(info, status="ALIGNMENT", gold=None)
    gold = [(int(r[6]), r[7]) for r in rows[: len(words)]]
    supports = result.supports()
    factors = []
    predicted = []
    for i, target in enumerate(gold):
        key = ("head", i)
        predictions = {edge(v) for v in supports[key]}
        predicted.append(next(iter(predictions)) if len(predictions) == 1 else None)
        factors.append(
            TableFactor((key,), [(v,) for v in supports[key] if edge(v) == target])
        )
    contained = replace(compiled, factors=(*compiled.factors, *factors)).solve().exists
    if None in predicted:
        return dict(info, status="AMBIGUOUS", gold=contained)
    return dict(
        info,
        status="RESOLVED",
        gold=contained,
        arcs=predicted,
        uas=sum(a[0] == b[0] for a, b in zip(predicted, gold)),
        las=sum(a == b for a, b in zip(predicted, gold)),
    )


def main():
    selection, corpus, output = map(Path, sys.argv[1:])
    trees = dict(gold_trees(corpus))
    records = []
    for case in json.loads(selection.read_text())["records"]:
        key = case["nodeid"]
        print(key, flush=True)
        records.append(
            dict(nodeid=key, classes=case["classes"], **evaluate(case, trees[key]))
        )
    selected = [r for r in records if r["status"] == "RESOLVED"]
    tokens = sum(r["prefixes"] for r in selected)
    report = dict(
        command=sys.argv,
        sha256={
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (selection, corpus)
        },
        statuses=Counter(r["status"] for r in records),
        gold_present=sum(r["gold"] is True for r in records),
        prefixes=sum(r["prefixes"] for r in records),
        tokens=tokens,
        records=records,
    )
    for name in ("uas", "las"):
        report[name] = sum(r[name] for r in selected) / tokens if tokens else None
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
