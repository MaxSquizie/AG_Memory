from ah.incremental.driver import Driver, Turn
from ah.incremental.segmentation import source_offsets


def test_emoji_coordinates_after_two_portions_with_repeat():
    driver = Driver()
    stream = driver.portions(Turn("emoji"))
    stream.feed(0, "Ёж ")
    stream.feed(1, "🦔")
    assert not stream.feed(1, "🦔")
    token = stream.finish()[-1].tokens[-1]
    text = driver.history["emoji"][1]
    assert text == "Ёж 🦔"
    assert (token.start, token.end) == (3, 4)
    assert source_offsets(text, token.start, token.end) == ((5, 9), (3, 5))
    assert source_offsets("Ёж\r\n🦔", 4, 5) == ((6, 10), (3, 5))
