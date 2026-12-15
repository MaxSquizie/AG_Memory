import json
import sys
from pathlib import Path

from ah.incremental.driver import Driver, Turn


def measure(row):
    steps = Driver().process(row["text"], Turn(row["nodeid"]))
    return [
        {
            "span": d.source[1:],
            "admitted": d.admissible,
            "issues": [[x.subcode or x.code, x.disposition] for x in d.issues],
            "regions": [z.kind for z in d.regions],
            "probes": len(d.probes),
        }
        for step in steps
        if step.boundary
        for d in (step.decision,)
    ]


if __name__ == "__main__":
    corpus, scenarios, output = map(Path, sys.argv[1:])
    records = json.loads(corpus.read_text(encoding="utf-8"))["records"]
    cases = json.loads(scenarios.read_text(encoding="utf-8"))
    report = {
        "no_selector": {r["nodeid"]: measure(r) for r in records},
        "controlled": [
            {k: v for k, v in row.items() if k not in {"seconds", "peak_bytes", "trace"}}
            for row in cases
        ],
    }
    output.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
