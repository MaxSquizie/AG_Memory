"""Closed-loop checks with explicit choices, without a language model."""

import pytest
import test_session

from ah.incremental.driver import Driver, Turn
from tools.formalizer_v7_test_support import NativeSelector

memory_session = test_session.session


class Pick(NativeSelector):
    def __init__(self, role=None):
        super().__init__()
        self.role = role

    def select_probe(self, text, p):
        options = {
            "role": self.role,
            "clause": "AND",
            "morphology": "ADJF",
            "attachment": "обложку",
        }
        target = options.get(p.slot)
        if p.slot == "morphology" and any("intr" in opt for opt in p.options):
            target = "intr"
        return next(
            (str(i) for i, opt in enumerate(p.options, 1) if target and target in opt),
            "?",
        )


def saved(session, text, role=None):
    reopen, actors = session
    dr = reopen()
    dr.selector = Pick(role)
    decisions = [
        s.decision
        for s in dr.process(text, Turn("s", *actors, function="ASSERTION"))
        if s.boundary
    ]
    for d in decisions:
        assert d.admissible, (d.probes, d.issues)
        out = dr.memory.outcomes[d.source]
        assert out.report and out.report.applied, out.error
    store = reopen().memory.store
    nodes = [
        store.ledger.data["nodes"][uid]
        for uid in store.ledger.f_visible()
        if uid.startswith("N:")
    ]
    return decisions[-1], store, nodes


def name(store, node, role):
    return (
        store._store.get_element_any_domain(node["actants"][role])
        .properties["name"]
        .value
    )


@pytest.mark.parametrize(
    "text,role,expected",
    [
        ("Иван помог брату, а Мария — сестре.", "RECIPIENT", "сестре"),
        ("Брату помог Иван, а сестре — Мария.", "RECIPIENT", "сестре"),
        (
            "Иван помог старшему брату, а Мария помогла младшему.",
            "RECIPIENT",
            "младшему брату",
        ),
        (
            "Иван подарил старшему брату красную ручку, а Мария подарила младшему синюю.",
            "RECIPIENT",
            "младшему брату",
        ),
        ("Иван помог брату, а Мария сестре.", "RECIPIENT", "сестре"),
        ("Иван гордится сыном, а Мария — дочерью.", "OBJECT", "дочерью"),
        ("Иван думает о работе, а Мария — об учёбе.", "OBJECT", "учёбе"),
        ("Иван подарил брату книгу, а Мария — сестре ручку.", "RECIPIENT", "сестре"),
        ("Иван подарил брату книгу, а Мария — ручку сестре.", "RECIPIENT", "сестре"),
        (
            "Иван помог старшему брату, а Мария — младшему.",
            "RECIPIENT",
            "младшему брату",
        ),
        ("Иван помог брату. А Мария — сестре.", "RECIPIENT", "сестре"),
        (
            "Иван подарил старшему брату красную ручку, а Мария — младшему синюю.",
            "RECIPIENT",
            "младшему брату",
        ),
    ],
)
def test_government(memory_session, text, role, expected):
    d, store, nodes = saved(memory_session, text, role)
    assert d.recovery and len(nodes) == 2
    second = next(n for n in nodes if name(store, n, "SUBJECT") == "Мария")
    assert name(store, second, role) == expected
    if "об учёбе" in text:
        r = d.recovery
        assert [
            (
                r.tokens[a.dependent].surface,
                r.tokens[a.head].surface,
                dict(d.roles)[a.head],
            )
            for a in r.reading.arcs
            if a.label == "case"
        ] == [("о", "работе", "OBJECT"), ("об", "учёбе", "OBJECT")]
    if "подарил" in text:
        assert name(store, second, "OBJECT") == (
            "синюю ручку" if "синюю" in text else "ручку"
        )
    for p in d.probes:
        assert d.source[1] <= p.span[0] < p.span[1] <= d.source[2]


@pytest.mark.parametrize("prep", ["", "для "])
def test_recursive_origins(memory_session, prep):
    text = f"Иван купил обложку {prep}красной книги, а Мария — {prep}синей."
    d, store, nodes = saved(memory_session, text)
    r = d.recovery
    assert [
        text[a:b] for j, (_, a, b) in enumerate(r.fragments) if j in r.inherited
    ] == ["купил", "обложку", "книги"]
    second = next(n for n in nodes if name(store, n, "SUBJECT") == "Мария")
    assert name(store, second, "OBJECT") == f"обложку {prep}синей книги"


@pytest.mark.parametrize("left,right", [("книгу", "ручку"), ("красную ручку", "синюю")])
def test_attribution(memory_session, left, right):
    d, _, nodes = saved(
        memory_session, f"Пётр сказал, что Иван купил {left}, а Мария — {right}."
    )
    assert d.recovery.scope.tree.operator == "CONTENT"
    assert len(d.recovery.reading.roots) == 3
    assert [n["lexical_lemma"] for n in nodes] == ["сказать"]


@pytest.mark.parametrize(
    "text,objects",
    [
        (
            "Иван купил книгу, Мария — ручку, а Олег — тетрадь.",
            ("книгу", "ручку", "тетрадь"),
        ),
        (
            "Иван купил красную ручку, а Мария — синюю, а Олег — зелёную.",
            ("красную ручку", "синюю ручку", "зелёную ручку"),
        ),
    ],
)
def test_several_gaps(memory_session, text, objects):
    d, store, nodes = saved(memory_session, text)
    assert len(nodes) == 3
    assert {name(store, n, "SUBJECT"): name(store, n, "OBJECT") for n in nodes} == dict(
        zip(("Иван", "Мария", "Олег"), objects, strict=True)
    )
    reopen, actors = memory_session
    dr = reopen()
    log = dr.memory.conversation
    log.withdraw(dr, d.source, actors[0], log.preview(d.source, actors[0]))
    assert not any(u.startswith("N:") for u in reopen().memory.store.ledger.f_visible())


@pytest.mark.parametrize(
    "text",
    [
        "Иван помог брату, а Мария — сестру.",
        "Иван думает о работе, а Мария — на работе.",
        "Иван подарил брату книгу, а Мария — ручку.",
        "Иван купил обложку красной книги, а Мария — синего.",
        "Иван помог брату, а Мария — сестре.",
    ],
)
def test_unsupported_or_undecided(memory_session, text):
    reopen, actors = memory_session
    dr = reopen()
    dr.selector = Pick(None if text.endswith("сестре.") else "RECIPIENT")
    d = dr.process(text, Turn("s", *actors, function="ASSERTION"))[-1].decision
    assert not d.admissible
    assert not any(u.startswith("N:") for u in reopen().memory.store.ledger.f_visible())


def test_partial_product_is_not_proof(monkeypatch):
    from ah.incremental import gap_alignment

    monkeypatch.setattr(gap_alignment, "MAX_ALTERNATIVES", 1)
    d = (
        Driver(Pick("OBJECT"))
        .process("Иван думает о работе, а Мария — об учёбе.", Turn("s"))[-1]
        .decision
    )
    assert not d.admissible and any(i.code == "COMPUTATION_LIMIT" for i in d.issues)


def test_nested_conjunction_never_escapes_content(memory_session):
    d, _, nodes = saved(
        memory_session,
        "Пётр сказал, что Иван купил книгу, а Мария — ручку, а Олег — тетрадь.",
    )
    assert d.recovery.scope.tree.operator == "CONTENT"
    assert len(d.recovery.reading.roots) == 4
    assert [n["lexical_lemma"] for n in nodes] == ["сказать"]
