import pytest
import test_session
from test_parallel import Pick

from ah.incremental.centres import structures
from ah.incremental.driver import Driver, Turn
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs

memory_session = test_session.session


def process(text, **answers):
    return Driver(Pick(answers)).process(text + ".", Turn("s", function="ASSERTION"))


def test_prepositional_model_keeps_the_government():
    steps = process("Крыша из жести")
    assert any(a.rule == "prepositional_predication" for a in steps[-2].arcs)
    d = steps[-1].decision
    assert not d.admissible and d.probes[0].slot == "morphology"
    assert len(d.probes[0].options) == 2
    for i, option in enumerate(d.probes[0].options, 1):
        chosen = process("Крыша из жести", morphology=str(i))[-1].decision
        assert chosen.admissible
        _, prep, noun = chosen.reading.morphology
        if "PREP" in option:
            assert (prep.pos, noun.case) == ("PREP", "gent")
            assert any(
                a.label == "case" and a.head == 2 and a.dependent == 1
                for a in chosen.reading.arcs
            )
        else:
            assert (prep.pos, noun.case) == ("NOUN", "nomn")


def test_nested_ambiguity_is_resolved_within_the_selected_model():
    text = "Крыша из листов жести"
    prefix = PrefixPairs()
    for token in occurrences(text):
        prefix.append(token)
    rows = list(structures(prefix))
    assert sorted(s.count for _, _, s in rows) == [1, 2]
    reached = set()
    for attachment in ("1", "2"):
        for morphology in ("1", "2"):
            d = process(text, attachment=attachment, morphology=morphology)[-1].decision
            assert d.admissible
            reached.add((d.reading.roots[0], d.reading.morphology[1].pos))
    assert reached == {(2, "PREP"), (3, "PREP"), (3, "NOUN")}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Пётр без шапки", "без шапки"),
        ("Книга на столе", "на столе"),
        ("Книга на старом столе", "на старом столе"),
        ("Крыша из жести", "из жести"),
    ],
)
def test_preposition_is_kept_in_the_saved_predicate(memory_session, text, expected):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Pick({"morphology": "1"})
    d = driver.process(text + ".", Turn("s", *actors, function="ASSERTION"))[
        -1
    ].decision
    assert d.admissible and driver.memory.outcomes[d.source].report.applied
    store = reopen().memory.store
    (node,) = [
        store.ledger.data["nodes"][u]
        for u in store.ledger.f_visible()
        if u.startswith("N:")
    ]
    assert node["lexical_surface"] == expected
    assert set(node["actants"]) == {"SUBJECT"}


def test_predicate_can_be_reconsidered():
    steps = process("Книга на столе лежала", attachment="1")
    assert steps[2].decision.complete and not steps[2].decision.admissible
    assert steps[-1].decision.reading.roots == (3,)
    assert not process("Книга на столом")[-1].decision.admissible
    unknown = Driver(Pick({})).process("Девочка с косичками.", Turn("s"))[-1].decision
    assert not unknown.admissible and unknown.probes[0].slot == "predication"


def test_comparison_and_preposition_both_survive():
    label = process("Башня выше дома")[-1].decision
    assert label.probes[0].slot == "comparison"
    for choice, rule in (("1", "comparison_standard"), ("4", "predicate_case")):
        d = process("Башня выше дома", comparison=choice)[-1].decision
        assert d.admissible and any(a.rule == rule for a in d.reading.arcs)


def test_governed_links_extend_without_rebuilding_previous_pairs():
    from ah.incremental.centres import prepositional_links

    prefix = PrefixPairs()
    words = occurrences("Книга на столе в комнате")
    for w in words[:3]:
        prefix.append(w)
    (first,) = prepositional_links(prefix)
    for w in words[3:]:
        prefix.append(w)
    assert any(pair is first for pair in prepositional_links(prefix))
    prefix.replace_readings(1, tuple(f for f in prefix.domains[1] if f.pos != "PREP"))
    assert not any(case.dependent == 1 for _, case in prepositional_links(prefix))
    assert any(case.dependent == 3 for _, case in prepositional_links(prefix))
