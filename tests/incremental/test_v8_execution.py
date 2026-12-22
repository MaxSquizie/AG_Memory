from ah.incremental.probe_templates import Axis
from hashlib import sha256
import pytest

from ah.core.journal import JournalChannel, JournalIntegrityError
from ah.formalizer.canonical_ledger import digest
from ah.incremental.costs import Costs, Exhausted
from ah.incremental.driver import Driver, Turn
from ah.incremental.execution import InputRun
from ah.incremental.probes import ask
from ah.incremental.server import ModelSession, Endpoint
from test_knowledge_write import open_store, submit


class Selector:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.prompts = []

    def select(self, prompt):
        self.prompts.append(prompt)
        return next(self.replies)


def probe(selector, word="слово", options=("one", "two")):
    return ask(
        selector,
        "s",
        (0, len(word)),
        word,
        Axis.SENSE,
        options,
        slot="sense",
        grounds=("current",),
    )


def test_ordered_retry_and_byte_replay(tmp_path):
    journal = JournalChannel(tmp_path / "input")

    def begin():
        return InputRun(Driver(), Turn("s"), "слово", journal)

    first = begin()
    assert journal.scan_unprocessed()[0]["payload"]["kind"] == "INPUT_RUN"
    with first.executing():
        selector = Selector([" extra ", " 2 ", "0"])
        assert [probe(selector)[1] for _ in range(2)] == ["2", "0"]
    assert [r["raw_response"] for r in first.calls.attempts(first.run_id, 1)] == [
        " extra ",
        " 2 ",
    ]
    assert first.calls.lookup(first.run_id, 2)["attempt"] == 1
    second = begin()
    with second.executing():
        assert [probe(Selector([]))[1] for _ in range(2)] == ["2", "0"]
    with begin().executing(), pytest.raises(ValueError, match="REPLAY_MISMATCH"):
        probe(Selector([]), options=("two", "one"))
    with pytest.raises(ValueError, match="conflict"):
        InputRun(Driver(), Turn("s"), "иное", journal)


def test_stream_handoff_and_hash(tmp_path):
    journal = JournalChannel(tmp_path / "input")
    first = Driver().portions(Turn("s"), journal=journal)
    first.feed(1, "тает.")
    second = Driver().portions(Turn("s"), journal=journal)
    second.feed(0, "Иван чи")
    second.finish()
    with pytest.raises(ValueError, match="Reopen"):
        first.feed(0, "Кто чи")
    rows = journal.scan_unprocessed(payload_kinds={"INPUT_END"})
    assert (
        rows[-1]["payload"]["text_hash"] == sha256("Иван читает.".encode()).hexdigest()
    )
    with pytest.raises(ValueError, match="conflict"):
        InputRun(Driver(), Turn("s"), "Иван пишет.", journal)


def test_separate_budgets_and_no_selection_on_exhaustion():
    costs = Costs({"structure": 1})
    steps = Driver(costs=costs).process("Иван читает книгу. Мария работает.", Turn("s"))
    first, second = [s for s in steps if s.boundary]
    assert (
        not first.decision.admissible
        and first.domains
        and first.decision.reading is None
    )
    assert first.decision.issues[0].code == "COMPUTATION_LIMIT"
    assert not any(i.code == "COMPUTATION_LIMIT" for i in second.decision.issues)
    (stop,) = costs.stops
    assert (stop.kind, stop.before, stop.debit, stop.remaining) == (
        "structure",
        1,
        0,
        0,
    )
    assert {"structure", "features", "solver"} <= {k for _, k in costs.used}


def test_retry_charged_at_initial_site_and_prompt_independent():
    costs = Costs({"calls": 0, "tokens": 0})
    key = ("s", 1, 0)
    with costs.window(key):
        probe(Selector(["text", "?"]))
    assert costs.used[key, "calls"] == 2 and (key, "tokens") in costs.estimated
    with Costs({"calls": 0}, max_prompt_chars=4).window(key), pytest.raises(Exhausted):
        probe(Selector([]))
    with Costs({"calls": 1}).window(key), pytest.raises(Exhausted):
        probe(Selector(["extraneous"]))


def test_wire_replay_does_not_discover_model_twice(tmp_path, monkeypatch):
    journal = JournalChannel(tmp_path / "log")
    requests = []

    class Transport:
        def _request(self, method, url, body):
            requests.append(body)
            return {
                "choices": [{"message": {"content": "1"}}],
                "usage": {"total_tokens": 17},
            }

        def chat_text(self, response):
            return response["choices"][0]["message"]["content"]

    monkeypatch.setattr(Endpoint, "client", lambda self: Transport())
    monkeypatch.setattr(
        Endpoint, "resolve", lambda self: "model" if not requests else pytest.fail()
    )
    for _ in range(2):
        run = InputRun(Driver(), Turn("s"), "слово", journal)
        with run.executing(), run.driver.costs.window(("s",)):
            assert (
                probe(ModelSession(Endpoint("http://localhost", key="secret-key")))[1]
                == "1"
            )
        assert run.driver.costs.used[("s",), "tokens"] == 17
    assert len(requests) == 1
    assert "secret-key" not in repr(journal.scan_unprocessed())
    assert "current" not in requests[0]["messages"][1]["content"]


def test_reuse_on_new_words_and_after_reopen(tmp_path):
    journal = JournalChannel(tmp_path / "log")
    totals = []
    selector = Selector(["1"] * 8)
    for n, word in enumerate("сосна река заяц гора щука стол облако стена".split()):
        run = InputRun(Driver(), Turn(str(n)), word, journal)
        rows = (
            {"tense": "past", "role": "agent"},
            {"tense": "past", "role": "patient"},
        )
        with run.executing():
            question, result = probe(selector, word, rows)
        assert word in selector.prompts[-1] and "past" not in selector.prompts[-1]
        assert question.options == ("role=agent", "role=patient") and result == "1"
        totals.append((run.templates.created, run.templates.reused))
    assert totals == [(1, 0)] + [(0, 1)] * 7
    assert len(journal.scan_unprocessed(payload_kinds={"PROBE_TEMPLATE"})) == 1


def test_changed_unit_rejected_before_application(tmp_path):
    live = open_store(tmp_path / "before")
    submit(live, "one")
    changed = JournalChannel(tmp_path / "after")
    for row in live._journal.scan_unprocessed():
        p = row["payload"]
        if p["kind"] == "canonical_unit" and p["decision"]:
            p["decision"]["plan_hash"] = "substitution"
            p.pop("unit_hash")
            p["unit_hash"] = digest(p)
        changed.append(row["channel"], p, run_id=row["run_id"])
    with pytest.raises(JournalIntegrityError):
        open_store(changed.path)._refresh()


def test_proof_budget_survives_reentry():
    from ah.formalizer.goal_forms import spend

    budget = [8]
    costs = Costs({"proof": 1})
    with costs.window(("s", 1, 0)):
        spend(budget)
    with costs.window(("s", 1, 0)), pytest.raises(Exhausted):
        spend(budget)
    assert budget == [7]
    assert costs.stops[-1].before == 1


def test_replay_does_not_send_new_question(tmp_path):
    journal = JournalChannel(tmp_path / "input")
    InputRun(Driver(), Turn("s"), "слово", journal)
    run = InputRun(Driver(replay_only=True), Turn("s"), "слово", journal)
    selector = Selector([])
    with run.executing(), pytest.raises(ValueError, match="REPLAY_MISMATCH"):
        probe(selector)
    assert not selector.prompts


def test_template_growth_across_48_sentences():
    class Select:
        def select(self, prompt):
            return "?"

    driver = Driver(Select())
    growth = []
    generated = []
    for name, role, obj, verb, place in [
        ("Нина", "архитектор", "проект", "изучает", "в офисе"),
        ("Руслан", "геолог", "образец", "рассматривает", "в лаборатории"),
        ("Алла", "пилот", "карту", "читает", "в кабине"),
        ("Борис", "историк", "письмо", "нашёл", "в архиве"),
        ("Регина", "редактор", "рукопись", "проверяет", "в редакции"),
        ("Денис", "врач", "документ", "подписал", "в больнице"),
        ("Вадим", "фотограф", "кадр", "выбрал", "в студии"),
        ("Светлана", "композитор", "песню", "пишет", "в парке"),
    ]:
        for k, line in enumerate(
            [
                f"{name} {role}.",
                f"{name} {verb} {obj} {place}.",
                f"{place.capitalize()} {role}.",
                f"Где {name}?",
                f"{role.capitalize()} {verb} {obj}.",
                f"{name} видит {obj}.",
            ]
        ):
            driver.process(line, Turn(name + str(k)))
        growth.append(driver.templates.created)
        generated.append(driver.templates.generated)
    assert generated == [2,3,3,3,4,4,4,4]
    assert driver.templates.generated_reused == 16
    assert growth == [2, 3, 3, 3, 4, 4, 4, 4]
    assert driver.templates.reused == 16


def test_expanded_context_reuses_the_original_token_window():
    costs = Costs({"calls": 1})
    costs.window_tokens = 16
    run = InputRun(Driver(costs=costs), Turn("s"))
    run.token_starts = list(range(0, 100, 2))
    selector = Selector(["1", "1"])
    with run.executing():
        ask(
            selector,
            "s",
            (34, 35),
            "а",
            Axis.SENSE,
            ("A", "B"),
            slot="sense",
            grounds=("current",),
            offset=34,
        )
        with pytest.raises(Exhausted):
            ask(
                selector,
                "s",
                (34, 35),
                "а " * 22,
                Axis.SENSE,
                ("A", "B"),
                slot="sense",
                grounds=("current",),
            )
        probe(selector)
    assert len(selector.prompts) == 2


def test_previous_context_is_scoped_to_authorized_span():
    from types import SimpleNamespace
    from ah.incremental.pragmatics import interpret

    turn = Turn("s", function="INFER", previous_source="p", previous_span=(0, 4))
    row = dict(
        turn=dict(scope="default"),
        text="Тест. Секрет.",
        fragments=[dict(source=["p", 0, 4]), dict(source=["p", 6, 12])],
    )
    conversation = SimpleNamespace(entries={"p": row}, withdrawn=set())
    step = Driver().process("Иван спит.", Turn("s"))[-1]
    selector = Selector(["?"])
    interpret(turn, step, "Иван спит.", selector, conversation)
    assert "Тест" in selector.prompts[0] and "Секрет" not in selector.prompts[0]
    conversation.withdrawn.add(("p", 0, 4))
    with pytest.raises(ValueError):
        interpret(turn, step, "Иван спит.", selector, conversation)
    assert len(selector.prompts) == 1
