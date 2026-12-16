import json
import sys
from collections import defaultdict
from pathlib import Path


def score(rows):
    expected = defaultdict(set)
    queries = correct = empty = applied = missing = extra = 0
    failures = []
    for row in rows:
        if row["profile"]:
            continue
        if row["question"]:
            queries += 1
            if row["applied"]:
                raise ValueError("Query was asserted")
            target = expected[row["scope"], row["text"].split(maxsplit=1)[1][:-1]]
            got = set(row["answers"])
            empty += not target
            correct += got == target
            missing += len(target - got)
            extra += len(got - target)
            if got != target:
                failures.append(
                    dict(
                        turn=row["turn"], expected=sorted(target), received=sorted(got)
                    )
                )
        elif row["applied"]:
            applied += 1
            person, predicate = row["text"][:-1].split(maxsplit=1)
            expected[row["scope"], predicate].add(person)
    return dict(
        applied=applied,
        queries=queries,
        exact=correct,
        expected_empty=empty,
        missing=missing,
        extra=extra,
        failures=failures,
    )


if __name__ == "__main__":
    for name in sys.argv[1:]:
        data = [
            json.loads(line)
            for line in Path(name).read_text(encoding="utf-8").splitlines()
        ]
        counts = score(data)
        print(name, json.dumps(counts, ensure_ascii=False))
        if (
            counts["queries"] != 113
            or counts["exact"] != 113
            or counts["applied"] != (20 if data[0]["controlled"] else 14)
        ):
            raise SystemExit(1)
