from copy import deepcopy

import pytest

from ah.core.journal import JournalChannel, JournalIntegrityError
from ah.formalizer.canonical_ledger import digest
from ah.formalizer.decision_index import probe_record
from ah.formalizer.write_permissions import _FORMALIZATION
from ah.incremental.costs import Costs
from ah.incremental.driver import Driver, Turn
from ah.incremental.execution import InputRun
from ah.incremental.semantic_choices import resolve
from test_knowledge_write import open_store, submit
from test_session import session as session


def test_reopen_does_not_restore_spent_calls(session):
    reopen, actors = session
    turn = Turn("s", *actors)
    first, second = reopen(), reopen()
    for driver in (first, second):
        driver.costs = Costs({"calls": 2})
        driver.costs.window_tokens = 64
    first.portions(turn).feed(0, "Иван встретил друга с собакой. ")
    assert len(first.selector.calls) == 2
    stream = second.portions(turn)
    stream.feed(1, "Мария студентка. ")
    result = stream.finish()[-1]
    assert not second.selector.calls
    assert result.decision.issues[0].code == "COMPUTATION_LIMIT"
    assert second.costs.stops[-1].before == 2


@pytest.mark.parametrize("limit", ["tokens", "prompt"])
def test_restore_budget_stop(session, limit):
    reopen, actors = session
    turn = Turn("s", *actors)
    for _ in range(2):
        driver = reopen()
        driver.costs = (
            Costs({"tokens": 1}) if limit == "tokens" else Costs(max_prompt_chars=4)
        )
        step = driver.process("Антон студент.", turn)[-1]
        assert step.decision.issues[0].code == "COMPUTATION_LIMIT"
        assert not step.decision.admissible
        assert driver.costs.stops[-1].kind == limit


def test_resume_predication(session):
    reopen, actors = session
    turn = Turn("s", *actors)
    first = reopen()
    first.portions(turn).feed(0, "Антон студент. ")
    before = first.memory.ignition.tick_index
    second = reopen()
    stream = second.portions(turn)
    assert not second.selector.calls and second.memory.ignition.tick_index == before
    stream.feed(1, "Иван спит. ")
    assert len([s for s in stream.finish() if s.boundary]) == 2
    bindings = second.memory.conversation.journal.scan_unprocessed(
        payload_kinds={"run_bind"}
    )
    assert len(bindings) == 2 and len({r["payload"]["owner"] for r in bindings}) == 1


def test_absent_decision_is_not_a_legacy_write(tmp_path):
    live = open_store(tmp_path / "live")
    submit(live, "one")
    changed = JournalChannel(tmp_path / "changed")
    for row in live._journal.scan_unprocessed():
        p = deepcopy(row["payload"])
        if p["kind"] == "canonical_unit" and p["decision"]:
            p["decision"] = None
            del p["unit_hash"]
            p["unit_hash"] = digest(p)
        changed.append(row["channel"], p, run_id=row["run_id"])
    with pytest.raises(JournalIntegrityError):
        open_store(changed.path)._refresh()


def test_stale_empty_transaction_rechecks_latest(tmp_path):
    store = open_store(tmp_path / "journal")
    with store.canonical_transaction("outer", writer=_FORMALIZATION):
        submit(store, "inner")
    assert len(store.ledger.data["decisions"]) == 1


class First:
    def select(self, text):
        return "1"


def test_identical_label_changed_binding(tmp_path):
    journal = JournalChannel(tmp_path / "calls")

    def select(key):
        run = InputRun(Driver(replay_only=key != "x"), Turn("s"), "слово", journal)
        with run.executing():
            return resolve(
                "sense",
                First(),
                "s",
                (0, 5),
                "слово",
                ((key, "A"), ("b", "B")),
                ("frame",),
            )

    assert select("x").candidate == "x"
    with pytest.raises(ValueError, match="REPLAY_MISMATCH"):
        select("y")


def test_decision_keeps_selection_after_narrowing():
    step = Driver(First()).process("На столе стоит арбуз.", Turn("s"))[-1]
    assert step.decision.probes
    for p in step.decision.probes:
        item = probe_record(("s", 1), p)
        assert item["selected_ids"] == [item["candidates"][0]["candidate_id"]]


def test_boundary_does_not_see_unread_suffix(session):
    reopen, actors = session
    driver = reopen()
    calls = []

    class Inspect:
        def select_probe(self, text, probe):
            if probe.slot == "boundary":
                calls.append(text)
            return "1"

    driver.selector = Inspect()
    driver.portions(Turn("s", *actors)).feed(0, "Иван спит Мария работает. Секрет")
    assert calls == ["Иван спит Мария работает."]


def test_stale_update_reruns_validation(tmp_path):
    from ah.model import Domain

    store = open_store(tmp_path / "journal")
    observed = []

    def write(draft):
        observed.append(draft.store.has_uid("event"))
        if len(observed) == 1:
            submit(store, "inner")
        draft.add_entity(Domain.C, uid="outer")

    store.apply_transaction("outer", write, writer=_FORMALIZATION)
    assert observed == [False, True]
    assert store.has_uid("outer") and store.has_uid("event")
    revived = open_store(tmp_path / "journal")
    revived._refresh()
    assert revived.has_uid("outer") and revived.has_uid("event")


def test_new_semantic_family_persists_contrast_not_text_or_choice(tmp_path):
    journal = JournalChannel(tmp_path / "templates")
    for n, word in enumerate(("лук", "ключ", "коса")):
        run = InputRun(Driver(), Turn(str(n)), word, journal)
        rows = (
            ("a", dict(person="third", referent_type="tool")),
            ("b", dict(person="third", referent_type="plant")),
        )
        with run.executing():
            result = resolve(
                "referent_class",
                First(),
                str(n),
                (0, len(word)),
                word,
                rows if n != 1 else rows[::-1],
                ("local",),
            )
        assert result.candidate == ("b" if n == 1 else "a")
        assert "third" not in repr(result.probe.options)
        assert (
            word in result.probe.question and "referent type" in result.probe.question
        )
        assert run.templates.generated == int(n == 0)
        assert run.templates.generated_reused == int(n > 0)
    (saved,) = journal.scan_unprocessed(payload_kinds={"PROBE_TEMPLATE"})
    assert all(
        v not in str(saved["payload"]) for v in ("коса", "лук", "ключ", "plant", "tool")
    )


def test_rejection_has_exact_domain_and_uncertainty_excludes_nothing():
    class Select:
        def select(self, text):
            return self.choice

    selector = Select()
    for choice in ("0", "?", "invalid"):
        selector.choice = choice
        result = resolve(
            "sense", selector, "s", (0, 3), "лук", (("a", "A"), ("b", "B")), ("local",)
        )
        record = probe_record(("s", 1), result.probe)
        assert not record["selected_ids"]
        assert record["rejected_ids"] == (
            [v["candidate_id"] for v in record["candidates"]] if choice == "0" else []
        )


def test_generated_templates_transfer_between_sessions(tmp_path):
    from ah.incremental.probe_templates import Templates

    journal = JournalChannel(tmp_path / "growth")
    texts = [
        "Фотограф увидел человека с зонтом.",
        "Библиотекарь заметил девушку с книгой.",
        "На поляне стоит палатка.",
        "На реке стоит лодка.",
        "Охотник встретил путника с рюкзаком.",
        "На дороге стоит грузовик.",
        "Мальчик увидел собаку с ошейником.",
        "На крыше стоит антенна.",
    ]
    created = []
    reused = []
    for n, text in enumerate(texts):
        driver = Driver(First())
        driver.templates = Templates(journal)
        result = driver.process(text, Turn(str(n)))
        assert any(p for step in result for p in step.decision.probes)
        created.append(driver.templates.generated)
        reused.append(driver.templates.generated_reused)
    assert sum(created[:4]) > sum(created[4:])
    assert sum(reused[4:]) > 0
    assert all(
        "Фотограф" not in p["payload"]["pattern"]
        for p in journal.scan_unprocessed(payload_kinds={"PROBE_TEMPLATE"})
    )
