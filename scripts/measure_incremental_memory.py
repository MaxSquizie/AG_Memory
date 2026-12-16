import json
import sys
import time
from dataclasses import replace
from itertools import product
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory

from ah.config import IgnitionSettings, WorkspaceSettings
from ah.ignition import IgnitionEngine
from ah.incremental.admission import IncrementalStore
from ah.incremental.driver import Driver, Turn
from ah.incremental.runtime import MemorySession
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


class Independent(NativeSelector):
    def select_probe(self, text, probe):
        return "0" if probe.slot == "reference" else "?"


class Generated(Independent):
    def select_probe(self, text, probe):
        local = probe.span[0] - probe.context[0]
        if probe.slot == "relation":
            target = "nsubj" if local == 0 else "obj"
            if target in probe.options:
                return str(probe.options.index(target) + 1)
        if probe.slot == "morphology":
            key = text.split()[0].casefold()
            for index, option in enumerate(probe.options, 1):
                if (
                    local == 0
                    and option.startswith(key + " (")
                    and ("Name" in option or option.endswith("(NOUN)"))
                ):
                    return str(index)
                if local > 0 and "accs" in option and "inan" in option:
                    return str(index)
        return super().select_probe(text, probe)


def settings():
    yield {}
    for retention, threshold in product((0.8, 0.90, 0.96), (0.005, 0.01, 0.02, 0.04)):
        yield dict(event_retention=retention, threshold=threshold)
    for transfer, ticks in product((0.1, 0.25, 0.4), (1, 3, 5, 8)):
        yield dict(event_transfer=transfer, context_query_ticks=ticks)
    for budget, seed in product((1.0, 2.0, 4.0), (0.68, 0.85, 1.02)):
        yield dict(event_input_budget=budget, sensory_symbol=seed)


def run(base, out, turns, controlled=False):
    a, b, r = native_fixture(base / "journal")
    release = run_path("tests/incremental/test_reference.py")["with_coreference"](r)
    store = IncrementalStore(a._store, a._journal, a._core)
    cfg = IgnitionSettings()
    engine = IgnitionEngine(store._core, cfg, WorkspaceSettings(0.02))
    mem = MemorySession(store, b, release, engine)
    driver = Driver(Generated() if controlled else Independent(), memory=mem)

    def step(text, scope="default", profile=None):
        turn = Turn(str(len(driver.history)), scope=scope)
        before = time.perf_counter()
        z = driver.process(text, turn)[-1]
        elapsed = time.perf_counter() - before
        outcome = mem.outcomes[z.decision.source]
        assert not outcome.error, outcome.error
        assert driver.process(text, turn)[-1] is z
        record = dict(
            turn=turn.source,
            controlled=controlled,
            text=text,
            scope=scope,
            ms=round(elapsed * 1000, 3),
            profile=profile,
            workspace=len(outcome.active),
            candidates=len(outcome.reads[0]["rows"]),
            probes=len(z.decision.probes) + len(outcome.probes),
            applied=bool(outcome.report and outcome.report.applied),
            question=bool(z.decision.query),
            answers=[a[1] for h in outcome.matches for a in h.answer],
            links=sum(len(t["links"]) for t in outcome.trace),
            visible=len(store.ledger.f_visible()),
            graph=len(store._store.all_uids()),
            issues=[i.subcode or i.code for i in z.decision.issues],
        )
        print(json.dumps(record, ensure_ascii=False), file=out, flush=True)
        return record

    assert step("Иван читает книгу.")["applied"]
    for i in range(turns):
        names = ("Антон", "Ирина", "Роман", "Ольга", "Максим", "Мария")
        verbs = ("работает", "спит", "пишет письмо", "видит дом")
        name = names[i % len(names)]
        if i % 7 == 0:
            step(name + " " + verbs[(i // 7) % len(verbs)] + ".")
        else:
            step(
                ("Кто работает?", "Кто спит?", "Кто пишет письмо?", "Кто видит дом?")[
                    i % 4
                ]
            )
    assert step("Кто читает книгу?")["answers"] == ["Иван"]
    assert not step("Кто читает книгу?", "other")["answers"]
    from ah.formalizer.attention_context import attention_snapshot
    from ah.model import RuntimeState

    snap = attention_snapshot(engine)
    for rep in range(0 if controlled else 4):
        for p in list(settings())[:: (-1 if rep % 2 else 1)]:
            for state in ("cold", "partial", "warm"):
                keys = {
                    k: v
                    for k, v in p.items()
                    if k not in {"threshold", "sensory_symbol"}
                }
                params = replace(
                    cfg,
                    **keys,
                    seeds=replace(
                        cfg.seeds, sensory_symbol=p.get("sensory_symbol", 0.85)
                    ),
                )
                runtime = {
                    uid: RuntimeState(**v)
                    if state == "warm" or state == "partial" and i % 2
                    else RuntimeState()
                    for i, (uid, v) in enumerate(snap["runtime"].items())
                }
                for uid, _ in store._store.runtime_items():
                    runtime.setdefault(uid, RuntimeState())
                store._store._update_runtime_states(runtime)
                fresh = IgnitionEngine(
                    store._core, params, WorkspaceSettings(p.get("threshold", 0.02))
                )
                fresh.tick_index = snap["tick"]
                if state == "warm":
                    fresh._incoming.update(snap["incoming"])
                    fresh._event_external.update(snap["external"])
                mem.ignition = fresh
                step(
                    "Кто читает книгу?", profile=dict(params=p, state=state, repeat=rep)
                )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, open(sys.argv[1], "w") as out:
        run(Path(tmp), out, int(sys.argv[2]), "--controlled" in sys.argv)
