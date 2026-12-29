"""Check actual links and persisted identities on unseen clause combinations."""

import pytest
import test_session
from test_parallel import Pick
from test_predicate_boundaries import run

from ah.incremental.driver import Driver, Turn
from ah.incremental.costs import Costs

memory_session = test_session.session
answers = dict(temporal="2", subject="2", shared="1", scope="2", clause="5")


@pytest.mark.parametrize(
    "text,subjects,op",
    [
        ("Погаснет свет — зал опустеет", {(0, 1), (4, 3)}, "IMPLIES"),
        ("Свет погаснет — опустеет зал", {(1, 0), (3, 4)}, "IMPLIES"),
        ("Когда похолодало, вода замёрзла", {(4, 3)}, "AFTER"),
        ("Вода замёрзла, когда похолодало", {(1, 0)}, "AFTER"),
        ("Когда дети вернулись, стемнело", {(2, 1)}, "AFTER"),
        ("Когда стемнело, вернулись дети", {(3, 4)}, "AFTER"),
        ("Когда стемнело, дети вышли и запели", {(4, 3), (6, 3)}, "AFTER"),
        ("Письмо, которое написала Анна, исчезло", {(3, 4), (6, 0)}, "ATOM"),
        ("Исчезло письмо, которое написала Анна", {(0, 1), (4, 5)}, "ATOM"),
        (
            "Если наступит лето, прилетят птицы и зацветут сады",
            {(1, 2), (4, 5), (7, 8)},
            "AND",
        ),
    ],
)
def test_prefix_and_storage(memory_session, text, subjects, op):
    raw = text + "."
    turn = Turn("test", function="ASSERTION")
    full, streamed = [
        Driver(Pick(answers)).process(data, turn) for data in (raw, enumerate(raw))
    ]
    assert len(full) == len(streamed) == len(full[-1].tokens) + 1
    for i, (a, b) in enumerate(zip(full, streamed)):
        assert a.tokens == b.tokens and a.domains == b.domains
        assert set(a.arcs) == set(b.arcs)
        assert (
            a.decision.reading == b.decision.reading
            and a.decision.scope == b.decision.scope
        )
        if not a.boundary:
            assert len(a.tokens) == i + 1
            assert not a.decision.admissible and not b.decision.admissible
            assert not a.decision.probes and not b.decision.probes
            assert all(max(edge.head, edge.dependent) <= i for edge in a.arcs)
    d, applied, ledger, facts = run(memory_session, text, **answers)
    assert d.admissible and applied
    assert d.scope.operator == op
    assert {
        (a.head, a.dependent) for a in d.reading.arcs if a.label == "nsubj"
    } == subjects
    nodes = {
        n["lexical_surface"]: n["actants"]
        for u, n in ledger.data["nodes"].items()
        if u.startswith("N:")
    }
    tokens = full[-1].tokens
    for h, s in subjects:
        assert "SUBJECT" in nodes[tokens[h].surface]
    if op == "AFTER":
        assert not facts
        assert next(x for x in nodes.values() if "SUBJECT" not in x) == {}
        principal, subordinate = d.scope.tree.children
        if len(subjects) > 1:
            assert principal.operator == "AND"
            assert {n.root for n in principal.children} == {h for h, _ in subjects}
            assert tokens[subordinate.root].surface == "стемнело"
        else:
            assert [tokens[n.root].surface for n in (principal, subordinate)] == (
                ["стемнело", "вернулись"]
                if text.startswith("Когда дети")
                else [
                    tokens[min(subjects)[0]].surface,
                    "похолодало" if "похолодало" in text else "стемнело",
                ]
            )
    if len(subjects) > len({s for _, s in subjects}):
        assert nodes["вышли"]["SUBJECT"] == nodes["запели"]["SUBJECT"]
    if op == "ATOM":
        assert (
            nodes[tokens[d.reading.roots[0]].surface]["SUBJECT"]
            == nodes["написала"]["OBJECT"]
        )
        assert [n["lexical_surface"] for n in facts] == [
            tokens[d.reading.roots[0]].surface
        ]


@pytest.mark.parametrize(
    "text,choice",
    [
        ("Если дождь закончится, дети выйдут и птицы запоют", {}),
        ("Дождь закончится — дети выйдут и птицы запоют", {"clause": "5"}),
        ("Когда дождь закончится, дети выйдут и птицы запоют", {"temporal": "4"}),
    ],
)
@pytest.mark.parametrize(
    "scope,operator,visible",
    [("?", None, []), ("1", "IMPLIES", []), ("2", "AND", ["запоют"])],
)
def test_conditional_scope_after_choice(
    memory_session, text, choice, scope, operator, visible
):
    d, applied, _, facts = run(memory_session, text, scope=scope, **choice)
    assert d.probes[-1].slot == "scope"
    assert d.admissible == applied == (operator is not None)
    if applied:
        assert d.scope.tree.operator == operator
        implication = (
            d.scope.tree if operator == "IMPLIES" else d.scope.tree.children[0]
        )
        assert implication.operator == "IMPLIES"
        assert implication.children[1].operator == (
            "AND" if operator == "IMPLIES" else "ATOM"
        )
    assert [n["lexical_surface"] for n in facts] == visible


@pytest.mark.parametrize(
    "text,visible",
    [
        ("Если дождь закончится, дети выйдут и запоют и птицы улетят", {"улетят"}),
        (
            "Если дождь закончится, дети выйдут и птицы запоют и улетят",
            {"запоют", "улетят"},
        ),
    ],
)
def test_scope_does_not_split_shared_subject(memory_session, text, visible):
    d, applied, _, facts = run(memory_session, text, **answers)
    assert applied and [p.slot for p in d.probes] == ["shared", "scope"]
    assert len(d.probes[-1].options) == 2
    assert {n["lexical_surface"] for n in facts} == visible


@pytest.mark.parametrize(
    "text",
    [
        "Если дождь закончится, дети выйдут и запоёт",
        "Когда дети вернулась, стемнело",
        "Дети нашли книгу, который потерял ученик",
    ],
)
def test_no_invalid_agreement(memory_session, text):
    d, applied, _, facts = run(memory_session, text, **answers)
    assert not d.admissible and not applied and not facts


@pytest.mark.parametrize(
    "text",
    [
        "Когда стемнело, дети вышли и запели.",
        "Свет погаснет — опустеет зал.",
        "Письмо, которое написала Анна, исчезло.",
        "Если наступит лето, прилетят птицы и зацветут сады.",
    ],
)
def test_limit_never_proves_unique_reading(text):
    driver = Driver(Pick(answers), costs=Costs({"structure": 1}))
    d = driver.process(text, Turn("s", function="ASSERTION"))[-1].decision
    assert not d.admissible and not d.reading
    assert any(i.code == "COMPUTATION_LIMIT" for i in d.issues)


@pytest.mark.parametrize(
    "text,verb",
    [
        ("Врач, который работает, устал", "работает"),
        ("Врачи, которые работают, устали", "работают"),
        ("Река, которая течёт, замёрзла", "течёт"),
        ("Птицы, которые прилетели, поют", "прилетели"),
    ],
)
def test_relative_subject_before_closing_comma(memory_session, text, verb):
    steps = Driver(Pick({})).process(text + ".", Turn("s", function="ASSERTION"))
    for i, step in enumerate(steps):
        pairs = {
            (a.head, a.dependent)
            for a in step.arcs
            if a.label == "nsubj" and a.rule.startswith("relative_")
        }
        assert pairs == ({(3, 2)} if i >= 3 else set())
    d, applied, ledger, facts = run(memory_session, text)
    assert d.admissible and applied and not d.probes
    (child,) = [
        n
        for u, n in ledger.data["nodes"].items()
        if u.startswith("N:") and n.get("lexical_surface") == verb
    ]
    assert child["actants"]["SUBJECT"] == facts[0]["actants"]["SUBJECT"]


def test_revised_relative_reuses_unaffected_pairs():
    from ah.incremental.morphology import occurrences
    from ah.incremental.prefix_pairs import PrefixPairs
    from ah.incremental.dependent import relative_candidates, relative_projection

    p = PrefixPairs()
    for t in occurrences("Врачи, которые долго работают"):
        p.append(t)
        relative_candidates(p)
    child = relative_projection(p)[-1]
    row = child._pairs[1, 2]
    assert child.pair_checks == 2
    forms = p.domains[2]
    p.replace_readings(2, [f for f in forms if f.case != "nomn"])
    assert not any(a.label == "nsubj" for a in relative_candidates(p))
    p.replace_readings(2, forms)
    assert any(a.label == "nsubj" for a in relative_candidates(p))
    assert child is relative_projection(p)[-1] and child._pairs[1, 2] is row


@pytest.mark.parametrize(
    "text", ["Врачи, которые работаем, устали", "Река, которая текут, замёрзла"]
)
def test_relative_subject_rejects_mismatched_predicate(memory_session, text):
    d, applied, _, facts = run(memory_session, text)
    assert not d.admissible and not applied and not facts


def test_relative_preposition_and_inverted_subject(memory_session):
    text = "Пётр увидел сад, в котором работали дети"
    d, applied, ledger, facts = run(memory_session, text, role="6")
    assert applied and [p.slot for p in d.probes] == ["role"]
    assert {(a.head, a.label, a.dependent) for a in d.reading.arcs} >= {
        (5, "case", 4),
        (6, "obl", 5),
        (6, "nsubj", 7),
    }
    (child,) = [
        n
        for u, n in ledger.data["nodes"].items()
        if u.startswith("N:") and n.get("lexical_surface") == "работали"
    ]
    assert child["actants"]["LOCATION"] == facts[0]["actants"]["OBJECT"]


@pytest.mark.parametrize("reply", ["?", "2"])
def test_unconfirmed_shared_subject_blocks_write(memory_session, reply):
    d, applied, _, facts = run(
        memory_session, "Если дождь закончится, дети выйдут и запоют", shared=reply
    )
    assert not applied and not d.admissible and not facts
