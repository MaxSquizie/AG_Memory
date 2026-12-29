"""Measure candidate and selected subject edges separately on UD Russian GSD."""

import json
import re
import sys
from pathlib import Path

from ah.incremental.costs import Costs
from ah.incremental.driver import Driver, Turn
from tools.v8_grammar_audit import Unknown


def sample(directory):
    for split in ("test", "dev"):
        path = directory / f"ru_gsd-ud-{split}.conllu"
        for block in path.read_text(encoding="utf-8").split("\n\n"):
            if not block.strip():
                continue
            text = re.search(r"^# text = (.*)", block, re.M)[1]
            rows = [
                line.split("\t")
                for line in block.splitlines()
                if line.split("\t")[0].isdigit()
            ]
            if len(text.split()) <= 15 and (
                any(row[7] == "acl:relcl" for row in rows)
                or re.search(r"\b(если|когда)\b", text, re.I)
                or "—" in text
                and sum(row[3] == "VERB" for row in rows) >= 2
            ):
                yield re.search(r"^# sent_id = (.*)", block, re.M)[1], text, rows


def audit(key, text, rows):
    costs = Costs(dict.fromkeys(["solver", "structure", "features"], 30000))
    selector = Unknown()
    steps = Driver(selector, costs=costs).process(text, Turn(key))
    final = steps[-1]
    d = final.decision
    result = dict(
        id=key,
        status="limit"
        if costs.stops
        else "probe"
        if selector.calls
        else "accepted"
        if d.admissible
        else "unresolved",
    )
    # Match the entire token sequence; allow a final sentence mark outside syntax.
    words = [t.surface for t in final.tokens]
    if [r[1] for r in rows] != words and not (
        rows[-1][7] == "punct" and [r[1] for r in rows[:-1]] == words
    ):
        return dict(result, aligned=False)
    positions = {r[0]: i for i, r in enumerate(rows)}
    gold = {
        (positions[r[6]], positions[r[0]])
        for r in rows
        if r[7] in ("nsubj", "nsubj:pass")
    }

    def subjects(arcs):
        return {
            (a.head, a.dependent) for a in arcs if a.label in ("nsubj", "nsubj:pass")
        }

    candidates = subjects(final.arcs)
    selected = subjects(d.reading.arcs) if d.admissible and d.reading else set()
    return dict(
        result,
        aligned=True,
        gold=sorted(gold),
        missing=sorted(gold - candidates),
        extra_candidates=sorted(candidates - gold),
        selected=sorted(selected),
        matched=sorted(gold & selected),
    )


if __name__ == "__main__":
    for case in sample(Path(sys.argv[1])):
        print(json.dumps(audit(*case)), flush=True)
