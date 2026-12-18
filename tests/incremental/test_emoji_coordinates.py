"""P03.4: Проверка координат.

Передать «Ёж 🦔» двумя порциями, вторую повторить. Эмодзи занимает одну
кодовую точку, две единицы UTF-16 и четыре байта UTF-8. Повтор порции не
сдвигает координаты.
"""

from ah.incremental.portions import PortionStream
from ah.incremental.segmentation import source_tokens


class FakeDriver:
    """Captures the text passed to process()."""

    def __init__(self):
        self.processed = []

    def process(self, text, turn):
        self.processed.append(text)
        return text


def test_emoji_occupies_one_code_point_two_utf16_units_four_utf8_bytes():
    # Эмодзи «🦔» — одна кодовая точка, две единицы UTF-16, четыре байта UTF-8.
    emoji = "🦔"
    assert len(emoji) == 1
    assert len(emoji.encode("utf-16-le")) // 2 == 2
    assert len(emoji.encode("utf-8")) == 4
    # В исходной строке эмодзи занимает одну кодовую точку.
    text = "Ёж 🦔"
    tokens = source_tokens(text)
    hedgehog = next(t for t in tokens if t.surface == emoji)
    assert hedgehog.end - hedgehog.start == 1
    assert text[hedgehog.start:hedgehog.end] == emoji


def test_emoji_coordinates_after_two_portions_with_repeat():
    # «Ёж 🦔» двумя порциями, вторую повторить; координаты не сдвигаются.
    driver = FakeDriver()
    stream = PortionStream(driver, turn=None)
    stream.feed(0, "Ёж ")
    stream.feed(1, "🦔")
    stream.feed(1, "🦔")  # repeat the second portion
    result = stream.finish()
    assert result == "Ёж 🦔"
    # Эмодзи в собранном тексте — одна кодовая точка, две единицы UTF-16, четыре байта UTF-8.
    hedgehog = result[result.index("🦔"):]
    assert len(hedgehog) == 1
    assert len(hedgehog.encode("utf-16-le")) // 2 == 2
    assert len(hedgehog.encode("utf-8")) == 4
    # Повтор порции не сдвигает координаты: позиция эмодзи в исходной строке.
    tokens = source_tokens(result)
    hedgehog_token = next(t for t in tokens if t.surface == "🦔")
    assert result[hedgehog_token.start:hedgehog_token.end] == "🦔"
    assert hedgehog_token.end - hedgehog_token.start == 1