from ah.core import AHCore
from ah.model import Domain
from ah.russian_grammar.memory import submit


def test_expanded_nominal_mentions_do_not_supply_a_holder():
    core = AHCore()
    reply = submit(core, 'Тихая ночь.')
    assert reply.status == 'STORED'
    observation = core.store.get_element(Domain.H, reply.observation_ref)
    assert observation.meta['root_status'] == 'nominal'
    adjective, noun = [core.store.get_element(Domain.H, ref.uid).meta for ref in observation.members]
    assert adjective['head'] == 1 and noun['head'] is None
    assert not noun.get('implicit_subject') and not noun.get('participant_ref')


def test_pronoun_apposition_needs_confirmation_without_commas():
    text = 'Она наша учительница пришла'
    core = AHCore()
    pending = submit(core, text)
    assert pending.status == 'AMBIGUOUS'
    assert not core.store.elements(Domain.H)
    reply = submit(core, text, lambda probe: 'учительница')
    assert reply.status == 'STORED'
    tree, = reply.analysis.analyses
    assert tree[1].role == 'possessive' and tree[1].head == 2
    assert tree[2].role == 'apposition' and tree[2].head == 0
    assert [link.role for link in tree].count('subject') == 1


def test_detached_apposition_requires_agreement_and_confirmation():
    core = AHCore()
    text = 'Была похожа сестра Анна (?) — невысокая женщина.'
    result = submit(core, text)
    assert result.status == 'AMBIGUOUS' and result.analysis.probes[-1].options == ('сестра',)
    assert submit(core, text.replace('невысокая женщина', 'невысокие женщины')).status == 'UNRESOLVED'
    assert not core.store.elements(Domain.H)


def test_editorial_doubt_stays_with_its_nominal_and_preserves_utterance_type():
    core = AHCore()
    reply = submit(core, 'Маша (?) пришла.')
    assert reply.status == 'STORED'
    group = core.store.get_element(Domain.H, reply.observation_ref)
    rows = [core.store.get_element(Domain.H, ref.uid).meta for ref in group.members]
    assert [(w['lemma'], w['assertion_status']) for w in rows if w['role'] != 'punctuation'] == [
        ('маша', 'doubt'), ('прийти', 'asserted')]
    assert submit(core, 'Кто пришёл?').status == 'UNKNOWN'
    assert submit(core, 'Маша пришла?').status == 'UNKNOWN'
    assert submit(core, 'Маша (?) пришла?').text == 'Да.'


def test_questioned_name_preserves_known_participant_and_independent_clause():
    core = AHCore()
    assert submit(core, 'Пришла учительница Анна (?).').status == 'STORED'
    assert submit(core, 'Учительница пришла?').text == 'Да.'
    assert submit(core, 'Анна пришла?').status == 'UNKNOWN'
    assert submit(core, 'Кто пришёл?').text == 'учительница'
    assert submit(core, 'Маша (?) ушла, а Мария осталась.').status == 'STORED'
    assert submit(core, 'Мария осталась?').text == 'Да.'
    assert submit(core, 'Маша ушла?').status == 'UNKNOWN'
