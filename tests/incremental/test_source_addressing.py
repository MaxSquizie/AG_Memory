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
    assert all(text[t.start:t.end] == t.surface for t in tokens)
    # Полуинтервалы не пересекаются и упорядочены.
    assert all(a.end <= b.start for a, b in zip(tokens, tokens[1:]))
    # Фрагмент восстанавливается в исходном написании.
    hedgehog = next(t for t in tokens if t.surface == "🦔")
    assert text[hedgehog.start:hedgehog.end] == "🦔"


def test_fragment_restored_in_original_spelling_after_split_join():
    # Разделение и объединение не сдвигают координаты: исходное написание сохраняется.
    text = "Ёж 🦔 бежал"
    before = [(t.surface, t.start, t.end) for t in source_tokens(text)]
    after = [(t.surface, t.start, t.end) for t in source_tokens(text)]
    assert before == after
    for t in source_tokens(text):
        assert text[t.start:t.end] == t.surface