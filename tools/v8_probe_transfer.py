import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ah.core.journal import JournalChannel
from ah.incremental.costs import Costs
from ah.incremental.driver import Driver, Turn
from ah.incremental.probe_templates import Templates


class Abstain:
    def __init__(self):
        self.calls = Counter()

    def select_probe(self, text, probe):
        self.calls[probe.slot] += 1
        return "?"


def measure(path, *, skip=0, count=100):
    if skip < 0 or count < 1:
        raise ValueError("Invalid sample range")
    texts = [
        line[9:]
        for line in path.read_text(encoding="utf8").splitlines()
        if line.startswith("# text = ") and 4 <= len(line[9:].split()) <= 10
    ][skip : skip + count]
    with TemporaryDirectory() as directory:
        journal = JournalChannel(Path(directory) / "transfer")
        for start in range(0, len(texts), 20):
            templates = Templates(journal)
            outcomes = Counter()
            selector = Abstain()
            for n, text in enumerate(texts[start : start + 20], start):
                costs = Costs({"solver": 30000, "structure": 30000, "features": 30000})
                driver = Driver(selector, costs=costs)
                driver.templates = templates
                before = sum(selector.calls.values())
                steps = driver.process(text, Turn(str(n)))
                if sum(selector.calls.values()) > before:
                    outcomes["with_call"] += 1
                elif any(
                    issue.code == "COMPUTATION_LIMIT"
                    for step in steps
                    for issue in step.decision.issues
                ):
                    outcomes["limit"] += 1
                elif steps and all(
                    step.decision.admissible for step in steps if step.boundary
                ):
                    outcomes["admissible"] += 1
                else:
                    outcomes["unresolved"] += 1
            yield dict(
                first=skip + start + 1,
                new=templates.generated,
                reused=templates.generated_reused,
                calls=dict(selector.calls),
                texts=dict(outcomes),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--count", type=int, default=100)
    args = parser.parse_args()
    for result in measure(args.corpus, skip=args.skip, count=args.count):
        print(result, flush=True)
