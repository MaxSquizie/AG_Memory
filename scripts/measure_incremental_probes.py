import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

import pytest

from ah.incremental import probes


def main(destination):
    counts = defaultdict(Counter)
    original = probes.ask

    def measured(*args, **kwargs):
        probe, answer = original(*args, **kwargs)
        row = counts[probe.slot]
        row["sites"] += 1
        row["requests"] += len(probe.responses)
        row["retries"] += len(probe.responses) - 1
        row["selected" if answer not in (None, "0", "?") else probe.effect] += 1
        return probe, answer

    with patch.object(probes, "ask", measured):
        status = pytest.main(["-q", "tests/incremental", "--tb=line"])
    if status:
        raise SystemExit(status)
    Path(destination).write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
