"""P03.2: Границы фрагмента.

Позиции считаются в символах (кодовых точках) исходной строки до нормализации.
Начало включается, конец исключается. Фрагмент восстанавливается в исходном
написании; разделение и объединение слов не сдвигают координаты.
"""

from ah.incremental.segmentation import source_tokens


def test_fragment_boundaries_are_code_point_half_open_intervals():
    text = "Ёж 🦔 бежал по лесу"
    tokens = source_tokens(text)
    # Позиции — кодовые точки исходной строки; начало включается, конец исключается.
    assert all(text[t.start : t.end] == t.surface for t in tokens)
    # Полуинтервалы не пересекаются и упорядочены.
    assert all(a.end <= b.start for a, b in zip(tokens, tokens[1:]))
    # Фрагмент восстанавливается в исходном написании.
    hedgehog = next(t for t in tokens if t.surface == "🦔")
    assert text[hedgehog.start : hedgehog.end] == "🦔"


def test_fragment_restored_in_original_spelling_after_split_join():
    # Разделение и объединение не сдвигают координаты: исходное написание сохраняется.
    from ah.incremental.segmentation import syntax_tokens, source_offsets

    text = "Иван-Пётр USB3"
    raw = source_tokens(text)
    tokens = syntax_tokens(raw)
    assert [t.surface for t in raw] == ["Иван-Пётр", "USB", "3"]
    assert [t.surface for t in tokens] == ["Иван", "-", "Пётр", "USB3"]
    assert (tokens[0].start, tokens[2].end) == (raw[0].start, raw[0].end)
    assert (tokens[-1].start, tokens[-1].end) == (raw[1].start, raw[2].end)
    for t in tokens:
        (a, b), (c, d) = source_offsets(text, t.start, t.end)
        assert text.encode("utf-8")[a:b].decode() == t.surface
        assert text.encode("utf-16-le")[2 * c : 2 * d].decode("utf-16-le") == t.surface
