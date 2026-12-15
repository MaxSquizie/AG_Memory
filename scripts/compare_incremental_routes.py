import json
import sys
from pathlib import Path
from collections import Counter

from scripts.measure_incremental_gsd import gold_trees


def support(local, head, label):
    if any((x, y) == (head, label) for x, y, _ in local):
        return "ok"
    if not head:
        return "root"
    return "label" if any(x == head for x, _, _ in local) else "pair"


def compare(folder, corpus):
    def records(name):
        return {
            r["id"]: r
            for r in json.loads((folder / f"{name}.json").read_text())["records"]
        }

    base, before, after = map(records, ("base", "before", "after"))
    assert base.keys() == before.keys() == after.keys()
    gold = dict(gold_trees(corpus))
    totals = Counter()
    for key, current in after.items():
        old = base[key]
        rows = gold[key]
        delta = []
        first = ["alignment" if not old["aligned"] else None, None]
        for j, local in enumerate(current["local"]):
            row = rows[j]
            assert current["tokens"][j][0] == row[1]
            head, label = int(row[6]), row[7]
            previous = (
                support(old["words"][j]["local"], head, label)
                if old["aligned"]
                else None
            )
            now = support(local, head, label)
            for i, status in enumerate((previous, now)):
                if status != "ok" and not first[i]:
                    first[i] = f"{j + 1} {status}"
            if head:
                totals[now] += 1
                if old["aligned"]:
                    totals["fixed_" + now] += 1
                    if label != "punct":
                        totals["content_" + now] += 1
            if previous != now or now != "ok":
                delta.append(
                    dict(word=j + 1, head=head, label=label, before=previous, after=now)
                )
        yield dict(
            id=key,
            first=first,
            changes=delta,
            trees=[r.get("present") for r in (before[key], current)],
            choices=[
                r.get("correct") if "arcs" in r else None
                for r in (before[key], current)
            ],
            issues=current["issues"],
        )
    print(dict(totals))


if __name__ == "__main__":
    folder, corpus = map(Path, sys.argv[1:])
    data = list(compare(folder, corpus))
    (folder / "changes.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    )
