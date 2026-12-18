"""P03.3: Повторная передача порций.

Сверять номер и содержимое порции до чтения. Дождаться пропущенной порции,
совпавшую пропустить. Изменение принятого текста требует новой редакции.
"""

import pytest

from ah.incremental.portions import PortionStream


class FakeDriver:
    """Captures the text passed to process()."""

    def __init__(self):
        self.processed = []

    def process(self, text, turn):
        self.processed.append(text)
        return text


def test_portions_assembled_in_order():
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    stream.feed(0, "Ёж ")
    stream.feed(1, "🦔")
    result = stream.finish()
    assert result == "Ёж 🦔"
    assert driver.processed == ["Ёж 🦔"]


def test_out_of_order_portions_wait_for_missing():
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    stream.feed(1, "🦔")
    stream.feed(0, "Ёж ")
    result = stream.finish()
    assert result == "Ёж 🦔"


def test_missing_portion_raises():
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    stream.feed(0, "Ёж ")
    stream.feed(2, " бежал")
    with pytest.raises(ValueError, match="Missing portions"):
        stream.finish()


def test_matching_portion_skipped():
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    stream.feed(0, "Ёж ")
    stream.feed(0, "Ёж ")  # repeat - should be skipped
    stream.feed(1, "🦔")
    result = stream.finish()
    assert result == "Ёж 🦔"


def test_conflicting_portion_content_raises():
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    stream.feed(0, "Ёж ")
    with pytest.raises(ValueError, match="Portion content mismatch"):
        stream.feed(0, "Ёжик ")


def test_revision_mismatch_raises():
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    with pytest.raises(ValueError, match="Revision mismatch"):
        stream.feed(0, "Ёж ", revision=2)