import pytest

from ah.core.journal import JournalChannel
from ah.incremental.driver import Driver, Turn
from ah.incremental.portions import PortionStream


def test_ordered_progress_and_duplicate():
    driver = Driver()
    stream = driver.portions(Turn("a"))
    assert not stream.feed(1, "тает. ")
    assert not stream.feed(1, "тает. ")
    steps = stream.feed(0, "Иван чи")
    assert [s.boundary for s in steps] == [None, None, "."]
    assert not stream.feed(0, "Иван чи")
    assert not stream.pending
    assert stream.finish() == steps
    assert stream.finish() == steps
    with pytest.raises(ValueError, match="closed"):
        stream.feed(2, "ещё")


def test_missing_portion_raises():
    stream = PortionStream(Driver(), Turn("b"))
    stream.feed(0, "Ёж ")
    stream.feed(2, " бежал")
    with pytest.raises(ValueError, match="Missing portions"):
        stream.finish()
    stream.feed(1, "🦔")
    with pytest.raises(ValueError, match="Missing portions"):
        stream.finish(4)
    assert stream.finish(3)


def test_conflicting_portion_content_raises():
    stream = Driver().portions(Turn("id"))
    stream.feed(0, "Ёж ")
    with pytest.raises(ValueError, match="Portion content mismatch"):
        stream.feed(0, "Ёжик ")
    for n in (-1, True, 0.1):
        with pytest.raises(ValueError):
            stream.feed(n, "x")


def test_revision_mismatch_and_new_revision():
    driver = Driver()
    stream = driver.portions(Turn("id"))
    with pytest.raises(ValueError, match="Revision mismatch"):
        stream.feed(0, "Ёж ", revision=2)
    stream.feed(0, "Иван спит.")
    stream.finish()
    revised = driver.portions(Turn("id"), revision=2)
    revised.feed(0, "Иван гуляет.", revision=2)
    revised.finish()
    assert driver.history["id"][1] == "Иван гуляет."


def test_reopen_with_gap(tmp_path):
    path = tmp_path / "input"
    turn = Turn("stream")
    stream = Driver().portions(turn, journal=JournalChannel(path))
    stream.feed(0, "Иван ")
    stream.feed(2, "ет.")
    driver = Driver()
    reopened = driver.portions(turn, journal=JournalChannel(path))
    assert not reopened.feed(0, "Иван ")
    reopened.feed(1, "чита")
    steps = reopened.finish()
    assert driver.history[turn.source][1] == "Иван читает."
    assert driver.portions(turn, journal=JournalChannel(path)).finish() == steps


@pytest.mark.parametrize(
    "text",
    [
        "Иван спит. Идёт дождь!",
        "А. С. Пушкин",
        "Ёж 🦔\r\n\r\nИван",
        "Цена 1 234,56.",
        "Иван-Пётр идёт?!",
    ],
)
def test_split_at_every_character(text):
    turn = Turn("src")
    expected = Driver().process(text, turn)
    result = Driver().process(enumerate(text), turn)
    assert [(s.tokens, s.boundary, s.decision) for s in result] == [
        (s.tokens, s.boundary, s.decision) for s in expected
    ]


def test_stale_stream_cannot_poison_recovery(tmp_path):
    path = tmp_path / "input"
    turn = Turn("concurrent")
    first = Driver().portions(turn, journal=JournalChannel(path))
    second = Driver().portions(turn, journal=JournalChannel(path))
    first.feed(0, "Иван ")
    with pytest.raises(ValueError, match="Reopen stream"):
        second.feed(0, "Яков ")
    first.feed(1, "спит.")
    first.finish()
    driver = Driver()
    driver.portions(turn, journal=JournalChannel(path)).finish()
    assert driver.history["concurrent"][1] == "Иван спит."
