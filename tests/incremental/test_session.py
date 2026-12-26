import pytest
from test_reference import with_coreference

from ah.config import IgnitionSettings, WorkspaceSettings
from ah.ignition import IgnitionEngine
from ah.incremental.admission import IncrementalStore
from ah.incremental.driver import Driver, Turn
from ah.incremental.learning import feedback
from ah.incremental.runtime import MemorySession
from ah.incremental.speech import InputStream
from ah.model import Domain
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


class Select(NativeSelector):
    def __init__(self):
        super().__init__()
        self.calls = []

    def select_probe(self, text, probe):
        self.calls.append(probe.slot)
        if probe.slot == "reference":
            return "0"
        if probe.slot == "role" and "LOCATION" in probe.options:
            return str(probe.options.index("LOCATION") + 1)
        return "1"


@pytest.fixture
def session(tmp_path):
    a, b, r = native_fixture(tmp_path / "ledger")
    store = IncrementalStore(a._store, a._journal, a._core)
    actors = [a._core.add_entity(Domain.C).uid for _ in range(2)]
    engine = IgnitionEngine(store._core, IgnitionSettings(), WorkspaceSettings(0.02))
    release = with_coreference(r)

    def reopen():
        return Driver(Select(), memory=MemorySession(store, b, release, engine))

    return reopen, actors


def test_packet_replay_and_question_address(session):
    reopen, actors = session
    first = reopen()
    for i, verb in enumerate(("спит", "работает")):
        stream = InputStream(first, Turn(str(i), *actors))
        for letter in "Кто " + verb + "?":
            stream.feed(letter)
        step = stream.finish()[-1]
        assert step.decision.query
    engine = first.memory.ignition
    tick = engine.tick_index
    d = reopen()
    d.process("Кто спит?", Turn("0", *actors))
    assert engine.tick_index == tick
    assert len(d.questions) == 2
    answer = d.process("Иван.", Turn("a", *actors[::-1], reply_to="0"))[-1]
    result = d.memory.outcomes[answer.decision.source]
    assert result.report and result.report.applied, result.error
    assert {k[0]: v.state for k, v in reopen().questions.items()} == {
        "0": "ANSWERED",
        "1": "OPEN",
    }
    log = d.memory.conversation
    address = answer.decision.source
    with pytest.raises(ValueError):
        log.preview(address, actors[0])
    log.withdraw(d, address, actors[1], log.preview(address, actors[1]))
    assert all(v.state == "OPEN" for v in reopen().questions.values())


def test_qualified_sources_and_atomic_replacement(session):
    reopen, actors = session
    d = reopen()
    s = d.memory.store
    for kind in (
        "PROMISE",
        "REQUEST",
        "HEARSAY",
        "IRONY",
        "HYPOTHESIS",
        "INDIRECT_REQUEST",
    ):
        d.process("Иван читает книгу.", Turn(kind, *actors, function=kind))
        assert not s.ledger.f_visible()
    z = d.process("Иван читает книгу.", Turn("old", *actors))[-1]
    source = z.decision.source
    visible = s.ledger.f_visible()
    assert visible
    with pytest.raises(ValueError):
        d.process("Он спит.", Turn("other", *actors[::-1], replacement=source))
    d.process("Иван", Turn("partial", *actors, replacement=source))
    assert s.ledger.f_visible() == visible
    d.process("Антон пишет письмо.", Turn("new", *actors, replacement=source))
    assert s.ledger.f_visible() and s.ledger.f_visible().isdisjoint(visible)
    for i, (query, answer) in enumerate(
        [
            ("Кто читает книгу?", []),
            ("Кто писал письмо?", []),
            ("Кто пишет письмо?", ["Антон"]),
        ]
    ):
        q = d.process(query, Turn(str(i), *actors))[-1]
        assert q.decision.query
        assert [
            a[1] for h in d.memory.outcomes[q.decision.source].matches for a in h.answer
        ] == answer


def test_withdrawing_confirmation_invalidates_only_dependent_readings(session):
    reopen, actors = session
    d = reopen()
    log = d.memory.conversation
    t = "На столе лежит книга."
    key = d.process(t, Turn("a", *actors))[-1].decision.source
    assert feedback(log, key, actors[0], True)
    assert not feedback(log, key, actors[0], True)
    d = reopen()
    copy = d.process(t, Turn("b", *actors))[-1]
    assert d.memory.outcomes[copy.decision.source].dependencies
    assert "role" not in d.selector.calls
    d.process("Мария работает.", Turn("c", *actors))
    assert len(d.memory.store.ledger.f_visible()) == 3
    log.withdraw(d, key, actors[0], log.preview(key, actors[0]))
    assert len(d.memory.store.ledger.f_visible()) == 1


def test_scoped_contrast_does_not_authorize_child_or_implicit_actor(session):
    reopen, actors = session
    d = reopen()
    text = "Я бы сходил в магазин, но не хочу тратить деньги."

    class Scope(Select):
        def select_probe(self, text, p):
            if p.slot == "modality":
                return str(p.options.index("DESIRE") + 1)
            return super().select_probe(text, p)

    d.selector = Scope()
    step = d.process(text, Turn("contrast", *actors))[-1]
    result = d.memory.outcomes[step.decision.source]
    assert result.report and result.report.applied, result.error
    ledger = d.memory.store.ledger
    nodes = ledger.data["nodes"]
    live = ledger.f_visible()
    assert {
        nodes[uid].get("function_id") or nodes[uid]["proposition"].get("modality")
        for uid in live
    } == {"AND", "NOT", "CONDITIONAL"}
    action = next(v for v in nodes.values() if v.get("lexical_anchor") == "тратить")
    assert action["uid"] not in live and action["actants"]["SUBJECT"] == actors[0]
    assert all(
        nodes[uid].get("lexical_anchor") not in {"сходить", "хотеть", "тратить"}
        for uid in live
    )


def test_addressed_withdrawal_of_nonfactual_act_is_durable(session):
    reopen, actors = session
    d = reopen()
    key = d.process("Кто спит?", Turn("q", *actors))[-1].decision.source
    log = d.memory.conversation
    log.withdraw(d, key, actors[0], log.preview(key, actors[0]))
    assert key not in reopen().questions
    assert not d.memory.store.ledger.f_visible()


def test_active_pronoun_requires_selection_and_cannot_bind_by_spelling(session):
    reopen, actors = session
    d = reopen()
    d.process("Виктор создал XRUN.", Turn("a", *actors))
    text = "Что он создал?"
    key = d.process(text, Turn("b", *actors))[-1].decision.source
    assert not d.memory.outcomes[key].matches

    class Resolve(Select):
        def select_probe(self, text, p):
            if p.slot == "reference":
                return str(
                    next(
                        i for i, v in enumerate(p.options, 1) if v.startswith("Виктор;")
                    )
                )
            return super().select_probe(text, p)

    d.selector = Resolve()
    key = d.process(text, Turn("c", *actors))[-1].decision.source
    assert [a[1] for h in d.memory.outcomes[key].matches for a in h.answer] == ["XRUN"]


def test_object_control_preserves_one_controller_and_distinct_inner_object(session):
    reopen, actors = session
    d = reopen()
    for i, text in enumerate(
        ("Антон попросил Ивана закрыть дверь.", "Мария попросила Антона вымыть посуду.")
    ):
        step = d.process(text, Turn(str(i), *actors))[-1]
        result = d.memory.outcomes[step.decision.source]
        assert result.report and result.report.applied, result.error
        ledger = d.memory.store.ledger
        (root,) = result.report.node_refs
        roles = ledger.data["nodes"][root]["actants"]
        child = ledger.data["nodes"][roles["OBJECT"]]["actants"]
        assert child["SUBJECT"] == roles["RECIPIENT"]
        assert len({child["SUBJECT"], child["OBJECT"], roles["SUBJECT"]}) == 3
        assert roles["OBJECT"] not in ledger.f_visible()


def test_pending_domain_reopens_only_from_matching_confirmation_once(session):
    reopen, actors = session
    d = reopen()

    class Wait(Select):
        def select_probe(self, text, p):
            if p.slot == "role":
                return "?"
            return super().select_probe(text, p)

    d.selector = Wait()
    text = "На столе лежит книга."
    key = d.process(text, Turn("pending", *actors))[-1].decision.source
    d.process(text, Turn("different", *actors, scope="other"))
    d = reopen()
    source = d.process(text, Turn("accepted", *actors))[-1].decision.source
    log = d.memory.conversation
    assert feedback(log, source, actors[0], True)
    event = log.feedback[-1]
    assert log.affected(event) == (key,)
    ((_, steps),) = log.reconsider(d, event)
    result = d.memory.outcomes[steps[-1].decision.source]
    assert result.report.applied and result.dependencies
    assert not log.reconsider(d, event)
    log.withdraw(d, source, actors[0], log.preview(source, actors[0]))
    assert not log.affected(event) and not d.memory.store.ledger.f_visible()


def test_coordinated_degrees_require_live_support_in_same_scope(session):
    reopen, actors = session
    driver = reopen()

    def run(source, text, scope="default"):
        step = driver.process(text, Turn(source, *actors, scope=scope))[-1]
        return step.decision.source, driver.memory.outcomes[step.decision.source]

    address, result = run("a", "Мария старше Ивана, но младше Анны.")
    assert result.report and result.report.applied, result.error
    assert {m.answer[0][1] for m in run("b", "Кто старше Ивана?")[1].matches} == {"Мария"}
    assert {m.answer[0][1] for m in run("c", "Мария младше кого?")[1].matches} == {"Анны"}
    assert not run("d", "Кто старше Анны?")[1].matches
    assert not run("e", "Кто старше Ивана?", "private")[1].matches
    log = driver.memory.conversation
    log.withdraw(driver, address, actors[0], log.preview(address, actors[0]))
    assert not run("f", "Кто старше Ивана?")[1].matches


def test_agent_sources_are_live_scoped_and_separate_from_parser(session):
    from ah.incremental.agent_input import build_input

    reopen, actors = session
    driver = reopen()

    def run(source, text, scope="default"):
        turn = Turn(source, *actors, scope=scope)
        steps = driver.process(text, turn)
        return steps[-1].decision.source, build_input(driver.memory, turn, text, steps, {})

    address, record = run("a", "Иван читает книгу.")
    assert record["fragments"][0]["recorded"]
    question = "Расскажи, кто читает книгу?"
    item = run("b", question)[1]
    assert [v["text"] for v in item["active_sources"]] == ["Иван читает книгу"]
    assert "evidence" not in driver.selector.calls
    other = run("d", question, "private")[1]
    assert not other["active_sources"] and not other["recent_dialogue"]
    log = driver.memory.conversation
    log.withdraw(driver, address, actors[0], log.preview(address, actors[0]))
    after = run("e", question)[1]
    assert not after["active_sources"]
    assert "Иван читает книгу." not in [v["text"] for v in after["recent_dialogue"]]


def test_universal_requires_matching_argument_and_live_membership(session):
    reopen, actors = session
    driver = reopen()

    def run(source, text):
        step = driver.process(text, Turn(source, *actors))[-1]
        return step.decision.source, driver.memory.outcomes[step.decision.source]

    assert run("rule", "Каждый ученик играет в теннис.")[1].report.applied
    address, membership = run("member", "Борис ученик.")
    assert membership.report.applied
    assert run("positive", "Борис играет в теннис?")[1].proof
    assert not run("object", "Борис играет в шахматы?")[1].proof
    assert not run("subject", "Иван играет в теннис?")[1].proof
    log = driver.memory.conversation
    log.withdraw(driver, address, actors[0], log.preview(address, actors[0]))
    assert not run("after", "Борис играет в теннис?")[1].proof


@pytest.mark.parametrize("statement,question,reason", [
    ("Я промок потому что шёл дождь", "Почему я промок?", "шёл дождь"),
    ("Я промок, потому что шёл дождь.", "Почему я промок?", "шёл дождь"),
    ("Анна ушла, так как Иван уснул.", "Почему Анна ушла?", "Иван уснул"),
    ("Так как Иван уснул, Анна ушла.", "Почему Анна ушла?", "Иван уснул"),
])
def test_explicit_cause(session, statement, question, reason):
    reopen, actors = session
    driver = reopen()

    def run(source, text, scope="default"):
        step = driver.process(text, Turn(source, *actors, scope=scope))[-1]
        return step.decision.source, driver.memory.outcomes[step.decision.source]

    address, result = run("a", statement)
    assert result.report and result.report.applied, result.error
    assert [m.answer[0][1] for m in run("b", question)[1].matches] == [reason]
    assert not run("c", question, "private")[1].matches
    assert not run("d", "Почему " + reason + "?")[1].matches
    log = driver.memory.conversation
    log.withdraw(driver, address, actors[0], log.preview(address, actors[0]))
    assert not run("e", question)[1].matches


def test_coordination_is_not_causality(session):
    reopen, actors = session
    driver = reopen()
    driver.process("Шёл дождь и я промок", Turn("a", *actors))
    step = driver.process("Почему я промок?", Turn("b", *actors))[-1]
    assert not driver.memory.outcomes[step.decision.source].matches


@pytest.mark.parametrize("answer", ["1","2","0","?"])
def test_coordination_has_only_tentative_explanations(session,answer):
    reopen, actors = session
    d = reopen()
    tag = d.process("Шёл дождь и я промок",Turn("a",*actors))[-1].decision.source
    d = reopen()
    class Choices(Select):
        def select_probe(self,text,p):
            if p.slot=="causal_hypothesis":
                return answer
            return super().select_probe(text,p)
    d.selector=Choices()
    def why(source):
        key=d.process("Почему я промок?",Turn(source,*actors))[-1].decision.source
        return d.memory.outcomes[key]
    before=d.memory.store.ledger.f_visible()
    result=why("b")
    assert not result.matches and not result.proof
    assert bool(result.hypotheses)==(answer=="1")
    assert before==d.memory.store.ledger.f_visible()
    if answer=="1":
        h=result.hypotheses[0]
        assert h["source"]["text"]=="Шёл дождь" and h["status"]=="HYPOTHESIS"
    log=d.memory.conversation
    log.withdraw(d,tag,actors[0],log.preview(tag,actors[0]))
    assert not why("c").hypotheses


@pytest.mark.parametrize("statement",["Поскольку шёл дождь, я промок","Шёл дождь, так что я промок","Я промок, поскольку шёл дождь"])
def test_relation_after_reopen(session,statement):
    reopen, actors=session
    d=reopen()
    d.process("Шёл дождь и я промок",Turn("x",*actors))
    d.process(statement,Turn("y",*actors))
    d=reopen()
    q=d.process("Почему я промок?",Turn("z",*actors))[-1]
    result=d.memory.outcomes[q.decision.source]
    assert not result.hypotheses
    assert [m.answer[0][1].lower() for m in result.matches]==["шёл дождь"]
    assert result.matches[0].relations[0]["kind"]=="CAUSE"


def test_stream_publishes_before_finish_and_replays_without_calls(session):
    reopen, actors = session
    driver = reopen()
    turn = Turn("early", *actors)
    stream = driver.portions(turn)
    steps = stream.feed(0, "Иван спит. ")
    assert steps[-1].boundary == "."
    assert driver.memory.outcomes[steps[-1].decision.source].report.applied
    stream.feed(1, "Анна читает.")
    all_steps = stream.finish()
    assert all_steps[0] is steps[0]
    again = reopen()
    restored = again.portions(turn)
    assert not restored.feed(1, "Анна читает.")
    assert len(restored.finish()) == len(all_steps)
    assert not again.selector.calls


def test_source_revision_same_range(session):
    reopen, actors = session
    driver = reopen()
    turn = Turn("updated", *actors)
    one = driver.process("Иван спит.", turn)[-1]
    first = driver.memory.outcomes[one.decision.source].report
    assert first.applied
    stream = driver.portions(turn, revision=2)
    stream.feed(0, "Яков спит.")
    two = stream.finish()[-1]
    outcome = driver.memory.outcomes[two.decision.source]
    assert outcome.report and outcome.report.applied, outcome.error
    assert outcome.report.observation_id == first.observation_id
    assert outcome.report.version == first.version + 1


def test_reopen_unfinished_turn_reuses_completed_frontier(session):
    reopen, actors = session
    first = reopen()
    turn = Turn("interrupted", *actors)
    stream = first.portions(turn)
    original = stream.feed(0, "Иван спит. ")
    report = first.memory.outcomes[original[-1].decision.source].report
    assert report.applied
    tick = first.memory.ignition.tick_index
    second = reopen()
    resumed = second.portions(turn)
    assert not resumed.feed(0, "Иван спит. ")
    assert not second.selector.calls
    assert tick == second.memory.ignition.tick_index
    resumed.feed(1, "Анна читает.")
    resumed.finish()
    row = second.memory.conversation.entries[turn.source]
    assert row["fragments"][0]["tag"] == [report.observation_id, report.version]
    assert len(row["fragments"]) == 2


def test_revision_changes_address_and_retires_old_support(session):
    reopen, actors = session
    driver = reopen()
    turn = Turn("resized", *actors)
    step = driver.process("Иван спит.", turn)[-1]
    first = driver.memory.outcomes[step.decision.source].report
    stream = driver.portions(turn, revision=2)
    stream.feed(0, "Мария спит.")
    outcome = driver.memory.outcomes[stream.finish()[-1].decision.source]
    assert outcome.report and outcome.report.applied, outcome.error
    new_id = outcome.report.observation_id
    assert new_id != first.observation_id
    assert driver.memory.binding.input_snapshot(new_id, 1)["supersedes_observation_id"] == first.observation_id
    assert not set(first.node_refs) & driver.memory.store.ledger.f_visible()


def test_durable_slot_index_keeps_source_and_frame(session):
    reopen, actors = session
    driver = reopen()
    turn = Turn("indexed", *actors)
    text = "Иван спит. Мария работает."
    steps = driver.process(text, turn)
    report = driver.memory.outcomes[steps[-1].decision.source].report
    store = driver.memory.store
    batch = next(r.payload for r in store.scan_unprocessed()
                 if r.payload.get("kind") == "BATCH" and r.payload["batch_hash"] == report.batch_hash)
    key, = batch["decision_index"]["decisions"]
    other = reopen()
    record = other.memory.store.read_decision(key)
    lo, hi = record["source"]["span"]
    assert record["text"] == text[lo:hi] == "Мария работает"
    assert record["version_state"] == record["decision"]["machine_state"] == "COMMITTED"
    assert record["coverage"]["level"] in {"OPEN_LEXICAL", "FULL_CANONICAL"}
    assert record["source"]["source_tag"] == [report.observation_id, report.version]
    value, = record["decision"]["selected_ids"]
    candidate = record["candidates"][value]
    parent, = candidate["parent_candidate_ids"]
    frame = record["candidates"][parent]
    assert frame["spans"] == [[lo, hi]]
    assert frame["pattern_ids"] and frame["resource_versions"]
    assert record["context_receipts"]
    assert not other.selector.calls


def test_input_run_owns_multiple_observations_and_reopen(session):
    reopen, actors = session
    driver = reopen()
    turn = Turn("owner", *actors)
    text = "Иван спит. Мария работает."
    steps = driver.process(text, turn)
    journal = driver.memory.conversation.journal
    marker, = journal.scan_unprocessed(payload_kinds={"INPUT_RUN"})
    owners = [r["payload"]["owner"] for r in journal.scan_unprocessed(payload_kinds={"run_bind"})]
    assert owners == [marker["run_id"]] * 2
    assert all(driver.memory.outcomes[s.decision.source].report.applied for s in steps if s.boundary)
    tick = driver.memory.ignition.tick_index
    replay = reopen()
    replay.process(text, turn)
    assert replay.memory.ignition.tick_index == tick
    assert len(journal.scan_unprocessed(payload_kinds={"run_bind"})) == 2


def test_stopped_fragment_cannot_write_or_stop_next_fragment(session):
    from ah.incremental.costs import Costs
    reopen, actors = session
    driver = reopen()
    driver.costs = Costs({"structure": 1})
    steps = driver.process("Иван читает книгу. Мария работает.", Turn("paused", *actors))
    first, second = [s for s in steps if s.boundary]
    assert not driver.memory.outcomes[first.decision.source].report
    assert driver.memory.outcomes[second.decision.source].report.applied


def test_reconsider_uses_activated_references_without_binding(session):
    reopen, actors = session
    driver = reopen()
    first = driver.process("Иван спит.", Turn("prior", *actors))[-1]
    assert first.decision.admissible
    step = driver.process("Вчера он.", Turn("next", *actors))[-1]
    assert step.review.context and not step.review.visited
    assert not step.decision.admissible
    assert not driver.memory.outcomes[step.decision.source].report


def test_reconsider_before_boundary_reads_active_entities_without_ignition(session):
    reopen, actors = session
    driver = reopen()
    first = driver.process("Иван спит.", Turn("earlier", *actors))[-1]
    memory = driver.memory
    uid = memory.outcomes[first.decision.source].report.node_refs[0]
    entity = memory.store.ledger.data["nodes"][uid]["actants"]["SUBJECT"]
    memory.ignition.seed(memory.store._core.ref(entity), .8)
    memory.ignition.tick(include_pacemaker=False)
    assert entity in {r.uid for r in memory.ignition.workspace_refs()}
    stream = InputStream(driver, Turn("current", *actors))
    stream.feed("Вчера он ")
    steps = stream.finish()
    assert steps[-2].review.context
    assert not steps[-2].review.visited
    assert not steps[-2].decision.admissible
