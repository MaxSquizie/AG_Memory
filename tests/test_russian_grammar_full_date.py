from ah.core import AHCore
from ah.model import Domain
from ah.russian_grammar.memory import submit


def test_calendar_date_attaches_to_event_and_checks_leap_year():
    core = AHCore()
    result = submit(core, '29 февраля 2024 года Анна открыла окно.')
    assert result.status == 'STORED'
    observation = core.store.get_element(Domain.H, result.observation_ref)
    rows = [core.store.get_element(Domain.H, member.uid).meta for member in observation.members]
    assert rows[rows[0]['head']]['surface'] == 'открыла'
    assert [row['surface'] for row in rows[:4]] == ['29', 'февраля', '2024', 'года']
    assert submit(core, 'Когда Анна открыла окно?').text == '29 февраля 2024 года'
    assert submit(core, 'Когда Мария открыла окно?').status == 'UNKNOWN'
    empty = AHCore()
    assert submit(empty, '29 февраля 2023 года Анна открыла окно.').status == 'UNRESOLVED'
    assert not empty.store.elements(Domain.H)


def test_event_date_matches_in_both_word_orders():
    first = '29 февраля 2024 года Анна ушла'
    last = 'Анна ушла 29 февраля 2024 года'
    for fact, query in ((first, last), (last, first)):
        core = AHCore()
        assert submit(core, fact + '.').status == 'STORED'
        assert submit(core, query + '?').text == 'Да.'
        assert submit(core, query.replace('29', '28') + '?').status == 'UNKNOWN'


def test_calendar_ordinal_and_population_have_distinct_numeric_roles():
    core = AHCore()
    assert submit(core, 'В 2018 году было 235 человек').status == 'STORED'
    assert submit(core, 'Сколько человек было в 2018 году?').text == '235'
    assert submit(core, 'В 2017 году было 235 человек?').status == 'UNKNOWN'
    reply = submit(core, 'Иван ушёл в 1 году', lambda probe: '?')
    assert reply.status == 'AMBIGUOUS'
    assert {tree[3].quantity_kind for tree in reply.analysis.analyses} == {'ordinal', 'cardinal'}


def test_date_after_transitive_verb_can_be_the_object_or_the_time():
    text = 'Иван выбрал 12 июня 2020 года.'
    for answer, expected in [('12 июня 2020 года', 'object'), ('выбрал', 'temporal')]:
        core = AHCore()
        result = submit(core, text, lambda probe: answer)
        assert result.status == 'STORED'
        observation = core.store.get_element(Domain.H, result.observation_ref)
        rows = [core.store.get_element(Domain.H, member.uid).meta for member in observation.members]
        assert rows[2]['role'] == expected
        assert rows[2]['head'] == 1


def test_ordinal_interval_distinguishes_a_written_and_a_missing_dash():
    core = AHCore()
    result = submit(core, 'Храмы XII–XIV веков уничтожены.')
    assert result.status == 'STORED'
    group = core.store.get_element(Domain.H, result.observation_ref)
    rows = [core.store.get_element(Domain.H, member.uid).meta for member in group.members]
    assert (rows[1]['quantity_kind'], rows[1]['quantity'], rows[1]['head']) == ('ordinal_range', '12..14', 4)
    assert rows[3]['head'] == 1
    undecided = AHCore()
    result = submit(undecided, 'Храмы XII XIV веков уничтожены.')
    assert result.status == 'AMBIGUOUS'
    assert result.analysis.probes[-1].options == ('XII XIV веков',)
    assert not undecided.store.elements(Domain.H)


def test_accusative_quantity_marks_event_frequency_only_for_a_licensed_unit():
    for text, amount in [('Один раз алжирец появился.', '1'), ('Алжирец появился три раза.', '3')]:
        core = AHCore()
        reply = submit(core, text)
        assert reply.status == 'STORED'
        group = core.store.get_element(Domain.H, reply.observation_ref)
        rows = [core.store.get_element(Domain.H, member.uid).meta for member in group.members]
        number, = [row for row in rows if row['quantity'] == amount]
        freq = rows[number['head']]
        assert (freq['role'], rows[freq['head']]['lemma']) == ('frequency', 'появиться')
    result = submit(AHCore(), 'Одну книгу алжирец прочитал.')
    tree, = result.analysis.analyses
    assert tree[1].role == 'object'
    assert submit(AHCore(), 'Одну книгу алжирец появился.').status == 'UNRESOLVED'


def test_preposition_governs_the_calendar_year_and_retains_counted_years():
    from ah.russian_grammar.parser import analyze

    date, = analyze('Она работала с 1996 года.').analyses
    assert date[3].head == 4 and date[3].quantity_kind == 'ordinal'
    assert date[4].role == 'governed' and date[4].head == 2 and date[4].case == 'gent'
    spans = analyze('Башня простояла 1996 лет.').analyses
    assert spans and all(tree[2].quantity_kind == 'cardinal' and tree[2].head == 3 for tree in spans)


def test_four_digits_after_a_month_can_belong_to_a_following_counted_noun():
    from ah.russian_grammar.parser import analyze

    dated = analyze('В январе 1999 банк закрылся.').analyses
    assert dated and all(tree[2].rule == 'DATE.APPOS' and tree[2].head == 1 for tree in dated)
    counted, = analyze('В январе 1999 студентов сдали экзамен.').analyses
    assert counted[2].quantity_kind == 'cardinal' and counted[2].head == 3


def test_interval_at_a_personal_name_is_a_note_requiring_confirmation():
    for text, years in (('Иван Петров (1900–1950) — врач.', '1900–1950'),
                        ('Иван Петров 1900 1950 врач.', '1900 1950')):
        core = AHCore()
        result = submit(core, text)
        assert result.status == 'AMBIGUOUS' and not core.store.elements(Domain.H)
        assert result.analysis.probes[-1].options == (years,)
        tree, = result.analysis.analyses
        note = next(link for link in tree if link.rule == 'DATE.NOTE.INTERVAL')
        assert (note.role, note.head, note.quantity) == ('list_item', 0, '1900..1950')
        assert [link.lemma for link in tree if link.role == 'predicate'] == ['врач']


def test_parallel_number_can_share_the_previous_governed_ordinal_unit():
    from ah.russian_grammar import analyze

    text = 'Райс написала этот роман в 1973 году, а впервые он был напечатан в 1976.'
    reading = analyze(text)
    assert any(tree[2].scope == 'demonstrative' and tree[2].head == 3 and tree[3].role == 'object'
               and tree[-1].quantity_kind == 'ordinal' and tree[-1].ellipsis_source == 6
               for tree in reading.analyses)
    assert any(tree[-1].quantity_kind == 'cardinal' and tree[-1].ellipsis_source is None
               for tree in reading.analyses)
    separate = analyze('Книга издана в 1976.')
    assert separate.analyses and all(tree[-1].ellipsis_source is None for tree in separate.analyses)
