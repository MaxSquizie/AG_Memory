import pytest

from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from ah.incremental.syntax import Forest
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


class Select:
    def select_probe(self, text, probe):
        for i, label in enumerate(probe.options, 1):
            if label.startswith("работать") or label == "LOCATION":
                return str(i)
        return "?"


def commit(tmp_path, text):
    step = Driver(Select()).process(text, Turn("s"))[-1]
    assert step.decision.admissible
    store, binding, release = native_fixture(tmp_path / "store")
    _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
    assert report.applied
    (uid,) = report.node_refs
    return step, store, store.ledger.data["nodes"][uid]["actants"]


@pytest.mark.parametrize(
    "date", ["10 декабря", "29 февраля", "29 февраля 2024 года", "7 мая 1997"]
)
def test_date_is_one_time_argument(tmp_path, date):
    step, store, acts = commit(tmp_path, f"Иван пришёл {date}.")
    assert not step.decision.probes
    assert not any(r.kind == "quantity" for r in step.decision.regions)
    assert (
        store._store.get_element_any_domain(acts["TIME"]).properties["name"].value
        == date
    )


@pytest.mark.parametrize(
    "date", ["31 апреля", "29 февраля 2023 года", "0 мая", "32 января"]
)
def test_invalid_day_does_not_reuse_a_shorter_prefix(date):
    for text in (f"Иван пришёл {date}.", f"{date} Иван пришёл."):
        steps = Driver().process(text, Turn("s"))
        for step in steps:
            assert step.syntax.options == Forest(step.syntax_tokens).options
        assert not steps[-1].decision.admissible
        assert not steps[-1].decision.roles
        assert not any(
            label == "obl:calendar"
            for edges in steps[-1].syntax.options
            for _, label in edges
        )


@pytest.mark.parametrize(
    "verb,controller", [("начал", "SUBJECT"), ("попросил Анну", "RECIPIENT")]
)
def test_infinitive_uses_the_selected_controller_and_location(
    tmp_path, verb, controller
):
    step, store, outer = commit(tmp_path, f"Иван {verb} работать в Москве.")
    assert [p.slot for p in step.decision.probes] == ["structure", "role"]
    inner = store.ledger.data["nodes"][outer["OBJECT"]]["actants"]
    assert inner["SUBJECT"] == outer[controller]
    assert "LOCATION" in inner and "LOCATION" not in outer


def test_count_and_date_are_distinct_readings():
    text = "Иван пришёл 2 января."

    class Day:
        def select_probe(self, text, probe):
            assert probe.slot == "structure" and set(probe.options) == {
                "nummod",
                "calendar_day",
            }
            return str(probe.options.index("calendar_day") + 1)

    step = Driver(Day()).process(text, Turn("s"))[-1]
    assert step.decision.admissible and step.syntax.count == 1
    assert step.decision.roles == ((3, "TIME"),)
    assert not step.decision.regions
