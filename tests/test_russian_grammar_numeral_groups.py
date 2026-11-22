import pytest

from ah.russian_grammar import analyze


def tree(text):
    result = analyze(text)
    assert result.status == 'PARSED_FRAGMENT' and not result.probes, (result.reason, result.probes)
    return dict(zip((t.surface for t in result.tokens), result.analyses[0]))


@pytest.mark.parametrize(('sentence', 'head', 'role', 'outer', 'inner', 'number', 'value'), [
    ('Иван передал Марии две книги.', 'книги', 'object', 'accs', 'gent', 'sing', '2'),
    ('Иван читает 3 книги.', 'книги', 'object', 'accs', 'gent', 'sing', '3'),
    ('Иван помог двум ученикам.', 'ученикам', 'beneficiary', 'datv', 'datv', 'plur', '2'),
    ('Пришло пять студентов.', 'студентов', 'subject', 'nomn', 'gent', 'plur', '5'),
    ('Анна передала Олегу 12 писем.', 'писем', 'object', 'accs', 'gent', 'plur', '12'),
    ('Пётр купил 1,5 литра.', 'литра', 'object', 'accs', 'gent', 'sing', '1.5'),
    ('Анна боится 5 собак.', 'собак', 'stimulus', 'gent', 'gent', 'plur', '5'),
])
def test_group_case_and_word_inflection(sentence, head, role, outer, inner, number, value):
    links = tree(sentence)
    noun = links[head]
    assert (noun.role, noun.case, noun.morphology.case, noun.morphology.number) == (role, outer, inner, number)
    amount, = [link for link in links.values() if link.role == 'numeral']
    assert amount.quantity == value and list(links)[amount.head] == head


def test_quantity_rejects_incompatible_inflections():
    for sentence in ('Я читаю две книгу.', 'Два ученика упала.', 'Я помог двум ученика.'):
        assert analyze(sentence).status == 'UNRESOLVED'


def test_declined_count_inside_an_object_and_calendars_with_a_shared_unit():
    genitive = tree('Иван подготовил перевод трёх стихотворений.')
    assert (genitive['стихотворений'].role, genitive['стихотворений'].head) == ('genitive_modifier', 2)
    assert (genitive['трёх'].quantity, genitive['трёх'].head) == ('3', 4)

    for separator in (', ', ' '):
        dated = tree(f'Иван работал в 1998{separator}2003 или 2010 годах.')
        words = list(dated)
        assert [words[dated[y].head] for y in ('1998', '2003', '2010')] == ['годах', '1998', '1998']
        assert dated['или'].scope == 'alternative'
        assert all(dated[year].quantity_kind == 'ordinal' for year in ('1998', '2003', '2010'))


def test_nested_year_lists_keep_their_separate_object_hosts():
    result = analyze('Анна получала медаль в 2002 2004 и 2009 годах медаль в 2015 и 2017 годах.')
    first, second = [i for i, token in enumerate(result.tokens) if token.surface == 'медаль']
    tree, = result.analyses
    assert tree[first].role == 'object'
    assert (tree[second].role, tree[second].head) == ('nominal_conjunct', first)
    assert [tree[i].head for i, token in enumerate(result.tokens) if token.surface == 'в'] == [first, second]


def test_calendar_interval_is_distinct_from_a_range_of_counts():
    from ah.core import AHCore
    from ah.russian_grammar.memory import submit

    for dash in (' -- ', '–'):
        r = submit(AHCore(), f'Иван учился в 1992{dash}1993 годах.')
        assert r.status == 'AMBIGUOUS' and r.observation_ref is None
        assert {tree[3].quantity_kind for tree in r.analysis.analyses} == {'range', 'ordinal_range'}
        assert len(r.analysis.probes[-1].options) == 2
    core = AHCore()
    assert submit(core, 'Иван учился в 2000–2001 годах.').status == 'STORED'
    assert submit(core, 'Когда Иван учился?').text == 'в 2000–2001 годах'
    assert tree('Иван учился в 988–991 годах.')['988'].quantity == '988..991'
    quantity = tree('Иван купил 24 -- 26 книг.')
    assert quantity['24'].quantity_kind == 'range' and quantity['24'].quantity == '24..26'
