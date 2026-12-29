from dataclasses import replace

import pytest
import test_session
from test_parallel import Pick

from ah.incremental import centres
from ah.incremental.driver import Driver, Turn
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs
from ah.russian_grammar.parser import AnalysisBudgetExceeded

memory_session = test_session.session


def prefix_of(text):
    prefix = PrefixPairs()
    for word in occurrences(text):
        prefix.append(word)
    return prefix


def test_open_pair_is_revisable():
    steps = Driver(Pick({})).process(
        "Врач Мария пришла.", Turn("s", function="ASSERTION")
    )
    pair = steps[1]
    assert any(
        (a.head, a.dependent, a.rule) == (1, 0, "nominal_predication")
        for a in pair.arcs
    )
    assert pair.decision.complete and not pair.decision.admissible
    assert any(
        e.rule == "predication" and e.blocks_frontier
        for e in pair.decision.expectations
    )
    assert not pair.decision.probes
    reading = steps[-1].decision.reading
    assert reading.roots == (2,)
    assert any(a.label == "appos" for a in reading.arcs)


def test_replace_readings_invalidates_root_proof():
    p = prefix_of("Мария врач")
    assert centres.complete_centre(p).roots == (1,)
    original = p.domains[1]
    p.replace_readings(1, tuple(replace(f, case="accs") for f in original))
    assert not tuple(centres.structures(p))
    p.replace_readings(1, original)
    assert centres.complete_centre(p) == centres.complete_centre(
        prefix_of("Мария врач")
    )
    old = p.predications[0]
    p.append(tuple(occurrences("Мария врач пришла"))[-1])
    assert any(a is old for a in p.predications)
    assert not tuple(centres.structures(p))


def test_interrupted_search_cannot_prove_uniqueness(monkeypatch):
    p = prefix_of("Дети дома")
    search = centres._structures

    def interrupt(prefix):
        yield next(search(prefix))
        raise AnalysisBudgetExceeded

    with monkeypatch.context() as patch:
        patch.setattr(centres, "_structures", interrupt)
        with pytest.raises(AnalysisBudgetExceeded):
            tuple(centres.structures(p))
    assert p.centre_proofs is None
    assert {m.subject.rule for m, _, _ in centres.structures(p)} == {
        "nominal_predication",
        "locative_predication",
    }
    assert centres.complete_centre(p) is None


def recorded(session, text):
    reopen, actors = session
    driver = reopen()
    driver.selector = Pick({})
    d = driver.process(text + ".", Turn("s", *actors, function="ASSERTION"))[
        -1
    ].decision
    assert d.admissible and not d.probes and d.recovery is None
    assert driver.memory.outcomes[d.source].report.applied
    store = reopen().memory.store
    nodes = [
        store.ledger.data["nodes"][u]
        for u in store.ledger.f_visible()
        if u.startswith("N:")
    ]
    assert len(nodes) == len(d.reading.roots) or d.regions
    return store, nodes


@pytest.mark.parametrize(
    "text,head,role,participant",
    [
        ("Мария врач", "врач", "SUBJECT", "Мария"),
        ("Врач Мария пришла", "пришла", "SUBJECT", "Врач Мария"),
        ("Задача — решить пример", "решить пример", "SUBJECT", "Задача"),
        ("Читать книги — понимать мир", "понимать мир", "SUBJECT", "Читать книги"),
        ("Врачом был Иван", "Врачом", "SUBJECT", "Иван"),
        ("Мой отец врач", "врач", "SUBJECT", "Мой отец"),
        ("Сестре холодно", "холодно", "EXPERIENCER", "Сестре"),
        ("Читать книги полезно", "полезно", "SUBJECT", "Читать книги"),
        ("Письмо было доставлено", "доставлено", "OBJECT", "Письмо"),
        ("Отец здесь", "здесь", "SUBJECT", "Отец"),
    ],
)
def test_visible_predicate_and_argument(memory_session, text, head, role, participant):
    store, (node,) = recorded(memory_session, text)
    assert node["lexical_surface"] == head
    assert set(node["actants"]) == {role}
    element = store._store.get_element_any_domain(node["actants"][role])
    assert element.properties["name"].value == participant


@pytest.mark.parametrize("conjunction", [", а ", " а ", " и "])
@pytest.mark.parametrize("separator", [" ", " — ", " – ", " - "])
def test_local_nominal_head_precedes_restoration(
    memory_session, separator, conjunction
):
    store, nodes = recorded(
        memory_session, "Иван купил книгу" + conjunction + "Мария" + separator + "врач"
    )
    assert len(nodes) == 2
    assert {
        n["lexical_surface"]: {
            r: store._store.get_element_any_domain(u).properties["name"].value
            for r, u in n["actants"].items()
        }
        for n in nodes
    } == {"купил": {"SUBJECT": "Иван", "OBJECT": "книгу"}, "врач": {"SUBJECT": "Мария"}}


def test_reported_nominal_is_not_independently_visible(memory_session):
    _, (node,) = recorded(memory_session, "Пётр сказал, что Мария — врач")
    assert node["lexical_surface"] == "сказал"
    assert set(node["actants"]) == {"SUBJECT", "OBJECT"}


@pytest.mark.parametrize(
    "text", ["Мария — опытное врач", "Дети дома", "Мария был врачом"]
)
def test_contradiction_or_unresolved_homonymy_blocks_write(memory_session, text):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Pick({})
    d = driver.process(text + ".", Turn("s", *actors, function="ASSERTION"))[
        -1
    ].decision
    assert not d.admissible
    assert not any(u.startswith("N:") for u in reopen().memory.store.ledger.f_visible())
