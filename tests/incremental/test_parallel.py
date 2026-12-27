import pytest
import test_session

from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture

memory_session = test_session.session


class Pick(NativeSelector):
    def __init__(self, choices):
        super().__init__()
        self.choices = choices

    def select_probe(self, text, p):
        return self.choices.get(p.slot, "?")


def saved(tmp_path, text, **answers):
    driver = Driver(Pick(answers))
    step = driver.process(text, Turn("s"))[-1]
    d = step.decision
    assert d.admissible, (d.probes, d.issues)
    store, b, r = native_fixture(tmp_path / "store")
    state, rep = commit_frontier(step, text, store, b, r, NativeSelector())
    assert rep.applied, state.diagnostics
    nodes = [
        store.ledger.data["nodes"][uid] for uid in rep.node_refs if uid.startswith("N:")
    ]

    def name(n, role):
        return (
            store._store.get_element_any_domain(n["actants"][role])
            .properties["name"]
            .value
        )

    return d, nodes, name, b.input_snapshot(rep.observation_id, 1)


@pytest.mark.parametrize(
    "text,verb,obj,count",
    [
        ("Иван купил книгу и Мария — ручку.", "купила", "ручку", 1),
        ("Иван купил книгу, а Мария — ручку.", "купила", "ручку", 1),
        ("Иван купил красную ручку, а Мария — синюю.", "купила", "синюю ручку", 2),
        ("Иван купил красную ручку, а Мария взяла синюю.", "взяла", "синюю ручку", 1),
        (
            "Иван купил ручку, а Мария — синюю шариковую.",
            "купила",
            "синюю шариковую ручку",
            2,
        ),
        ("Иван купил ручку, а дети — синие.", "купили", "синие ручки", 2),
        ("Иван прочитал книгу, а дети журналы.", "прочитали", "журналы", 1),
    ],
)
def test_origins_and_participants(tmp_path, text, verb, obj, count):
    d, nodes, name, snapshot = saved(tmp_path, text)
    assert not d.probes and len(nodes) == 2
    assert d.recovery.tokens[d.recovery.reading.roots[1]].surface == verb
    first, second = sorted(nodes, key=lambda n: name(n, "SUBJECT") != "Иван")
    assert name(second, "OBJECT") == obj
    assert set(first["actants"].values()).isdisjoint(second["actants"].values())
    ground = snapshot["ellipsis_ground"]
    assert ground["original"] == text[:-1]
    assert len(ground["inherited"]) == count
    for j in ground["inherited"]:
        source, left, right = ground["fragments"][j]
        assert source == "s" and 0 <= left < right <= ground["antecedent"][2]
        assert text[left:right] in {"купил", "прочитал", "ручку"}


@pytest.mark.parametrize(
    "text",
    [
        "Иван купил ручку, а Мария — синий.",
        "Иван купил книгу, а Мария — ручка.",
        "Иван не купил ручку, а Мария — книгу.",
        "Иван купил ручку, а Мария —.",
        "Иван идёт, а Мария — книгу.",
    ],
)
def test_no_unsupported_recovery(text):
    assert not Driver().process(text, Turn("s"))[-1].decision.recovery


def test_changed_source(tmp_path):
    text = "Иван купил ручку, а Мария — синюю."
    step = Driver().process(text, Turn("s"))[-1]
    store, b, r = native_fixture(tmp_path / "store")
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        commit_frontier(
            step, text.replace("купил", "продал"), store, b, r, NativeSelector()
        )
    assert not store.ledger.f_visible()


@pytest.mark.parametrize(
    "answer,role,target", [("1", "SUBJECT", "Иван"), ("2", "OBJECT", "Анну")]
)
def test_position_is_not_an_assertion(tmp_path, answer, role, target):
    text = "Иван любит Анну больше Петра."
    d, (node,), name, _ = saved(tmp_path, text, comparison_position=answer)
    assert [p.slot for p in d.probes] == ["comparison_position"]
    assert name(node, "OBJECT") == "Анну" and name(node, "SUBJECT") == "Иван"
    (q,) = [
        q for q in node["proposition"]["qualifications"] if q["kind"] == "comparison"
    ]
    assert q["values"][4:] == [role, 1]
    assert [w[0] for w in q["words"]] == [target, "больше", "Петра"]


@pytest.mark.parametrize("ending,role", [("Пётр", "SUBJECT"), ("Марию", "OBJECT")])
def test_case_selects_position(tmp_path, ending, role):
    d, _, _, _ = saved(tmp_path, "Иван любит Анну больше, чем " + ending + ".")
    assert not d.probes
    assert d.regions[0].evidence[4] == role


@pytest.mark.parametrize("answer", ["?", "0"])
def test_abstain(answer):
    d = (
        Driver(Pick({"comparison_position": answer}))
        .process("Иван любит Анну больше Петра.", Turn("s"))[-1]
        .decision
    )
    assert not d.admissible


@pytest.mark.parametrize(
    "text,shared,distinct",
    [
        ("Сестра купила хлеб и свежее масло.", "SUBJECT", "OBJECT"),
        ("Иван и Мария читали книгу.", "OBJECT", "SUBJECT"),
    ],
)
def test_distribution(tmp_path, text, shared, distinct):
    _, (a, b), _, _ = saved(tmp_path, text, group="2")
    assert a["actants"][shared] == b["actants"][shared]
    assert a["actants"][distinct] != b["actants"][distinct]


def test_reopen_and_withdraw(memory_session):
    reopen, actors = memory_session
    driver = reopen()
    text = "Иван купил красную ручку, а Мария — синюю."
    step = driver.process(text, Turn("s", *actors))[-1]
    address = step.decision.source
    assert driver.memory.outcomes[address].report.applied

    def ask(key, q):
        d = reopen()
        s = d.process(q, Turn(key, *actors))[-1]
        return [
            v
            for m in d.memory.outcomes[s.decision.source].matches
            for _, v, _ in m.answer
        ]

    assert ask("q1", "Что купила Мария?") == ["синюю ручку"]
    assert ask("q2", "Что купил Иван?") == ["красную ручку"]
    d = reopen()
    log = d.memory.conversation
    log.withdraw(d, address, actors[0], log.preview(address, actors[0]))
    assert not ask("q3", "Что купила Мария?")
    assert not ask("q4", "Что купил Иван?")


def test_recall_requires_predicate(memory_session):
    reopen, actors = memory_session
    for i, (text, expected) in enumerate(
        [
            ("Иван читает быстрее Марии.", []),
            ("Кто читает быстрее Марии?", ["Иван"]),
            ("Кто быстрее Марии?", []),
            ("Кто писал быстрее Марии?", []),
            ("Кто читал быстрее Марии?", []),
        ]
    ):
        driver = reopen()
        s = driver.process(text, Turn(str(i), *actors))[-1]
        out = driver.memory.outcomes[s.decision.source]
        assert [v for m in out.matches for _, v, _ in m.answer] == expected


@pytest.mark.parametrize("separator", ["— ", ""])
def test_homonyms_are_selected_after_alignment(tmp_path, separator):
    text = f"Оля купила сок, а Лена {separator}чай."
    d = Driver(Pick({})).process(text, Turn("s"))[-1].decision
    assert not d.admissible and len(d.probes) == 1
    p = d.probes[0]
    assert p.slot == "morphology" and text[slice(*p.span)] == "Лена"
    answer = next(str(i) for i, o in enumerate(p.options, 1) if "Name" in o)
    _, nodes, name, _ = saved(tmp_path, text, morphology=answer)
    assert {(name(n, "SUBJECT"), name(n, "OBJECT")) for n in nodes} == {
        ("Оля", "сок"),
        ("Лена", "чай"),
    }


def test_cross_sentence_source_is_required(tmp_path):
    from ah.formalizer.write_permissions import _REVISION
    from ah.incremental.ir_compiler import commit_ellipsis

    driver = Driver()
    text = "Иван купил красную ручку. А Мария — синюю."
    a, b = (s for s in driver.process(text, Turn("s")) if s.boundary)
    store, binding, release = native_fixture(tmp_path / "store")
    args = (store, binding, release, NativeSelector())
    _, first = commit_frontier(a, text, *args)
    _, second = commit_ellipsis(driver, b, *args)
    assert (
        first.applied
        and second.applied
        and second.node_refs[0] in store.ledger.f_visible()
    )
    store.retract_observation(
        first.observation_id, 1, trigger_ref="remove", writer=_REVISION
    )
    assert second.node_refs[0] not in store.ledger.f_visible()
    with pytest.raises(ValueError, match="ELLIPSIS_UNGROUNDED"):
        commit_ellipsis(driver, b, *args)


def test_comparison_alternative_is_not_forced():
    d = (
        Driver(Pick({"comparison": "2"}))
        .process("Иван читает быстрее Марии.", Turn("s"))[-1]
        .decision
    )
    assert all(r.kind != "comparison" for r in d.regions)
    assert d.probes[0].slot == "comparison" and any(p.slot == "role" for p in d.probes)
