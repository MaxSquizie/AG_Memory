from pathlib import Path
from tempfile import TemporaryDirectory
from tools.formalizer_v7_test_support import NativeSelector
from ah.formalizer.selection_protocol import load_decision_schema
from ah.formalizer import v7_pipeline as v
from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
import time, json, statistics, random, sys
from tools.formalizer_v7_test_support import (
    AHCore,
    AHStore,
    JournalChannel,
    AHStoreAdapter,
    InterpretationRunBinding,
)
from tools.formalizer_v7_native_binding import fixture
from tools.formalizer_component_fixture import with_full_composition

core = AHCore(AHStore())
rel = with_full_composition(fixture(core, "native_language")[0], core=core)


def native_fixture(path):
    c = AHCore(core.store.clone())
    j = JournalChannel(path)
    return AHStoreAdapter(c.store, j, c), InterpretationRunBinding(j), rel


class Sel(NativeSelector):
    def __init__(self):
        super().__init__()
        self.calls = []

    def select(self, prompt):
        ids = [
            l.split(". ")[0]
            for l in prompt.split("closed set):")[1].split("Task:")[0].splitlines()
            if ". " in l
        ]
        self.calls.append(1)
        if ids[0].startswith("time:") or ids[0] in ["NOMINAL", "RELATION", "REVISE"]:
            return json.dumps(dict(outcome="NONE_FIT", selected=[]))
        return json.dumps(dict(outcome="ONE_SELECTED", selected=[ids[0]]))

    def propose(self, prompt):
        self.calls.append(prompt[:70])
        return None


for sense in rel.entries("R-S"):
    template = next(m for m in rel.entries("TemplateMap") if m["sense_id"] == sense["sense_id"])
    core.add_symbol_form(core.store.get_template(template["template_ref"]).predicate.uid, sense["lemma"])
from ah.formalizer.pipeline import MorphProvider
from time import perf_counter_ns as now

original = v.run_native


def wrap(*args, **kwargs):
    global frontend
    t = now()
    state = original(*args, **kwargs)
    frontend += now() - t
    return state


v.run_native = wrap
cases = [
    ("Иван спит.", "SLEEP", "Иван"),
    ("Пётр пришёл.", "ARRIVE", "Пётр"),
    ("Мария ушла.", "LEAVE", "Мария"),
    ("Студент работает.", "WORK", "Студент"),
    ("Иван читает книгу.", "READ", "Иван", "книгу"),
    ("Книгу читает Иван.", "READ", "Иван", "Книгу"),
    ("Мария открыла окно.", "OPEN", "Мария", "окно"),
    ("Студент сдал экзамен.", "PASS_EXAM", "Студент", "экзамен"),
    ("Иван написал письмо.", "WRITE", "Иван", "письмо"),
    ("Анна встретила Ивана.", "MEET", "Анна", "Ивана"),
    ("Пётр видел Марию.", "SEE", "Пётр", "Марию"),
    ("Девочка читала журнал.", "READ", "Девочка", "журнал"),
    ("Мальчик открыл дверь.", "OPEN", "Мальчик", "дверь"),
    ("Иван отправил письмо.", "SEND", "Иван", "письмо"),
    ("Мария передала книгу.", "TRANSFER", "Мария", "книгу"),
    ("Студент положил тетрадь.", "PUT", "Студент", "тетрадь"),
    ("Кот спит.", "SLEEP", "Кот"),
    ("Врач работает.", "WORK", "Врач"),
    ("Иван позвонил Марии.", "CALL", "Иван", "Марии"),
    ("Сестра открыла окно.", "OPEN", "Сестра", "окно"),
]


def go(i, new, morph):
    global frontend
    text, pred, *args = cases[i]
    with TemporaryDirectory() as p:
        store, b, r = native_fixture(Path(p) / "j")
        s = Sel()
        frontend = 0
        start = now()
        if new:
            step = Driver().process(text, Turn("speed", "speaker", "listener"))[-1]
            frontend = now() - start
            if not step.decision.admissible:
                return dict(error="not admitted")
            state, rep = commit_frontier(step, text, store, b, r, s, morph=morph)
        else:
            state, rep = v.interpret_full(
                text,
                load_decision_schema(),
                s,
                store,
                b,
                release=r,
                raw_input={"source_id": "speed", "revision": 1},
                morph=morph,
            )
        total = now() - start
        if (
            not rep.applied
            or len(store.ledger.data["nodes"]) != 1
            or set(rep.node_refs) != store.ledger.f_visible()
        ):
            return dict(error=rep.terminal)
        (node,) = store.ledger.data["nodes"].values()
        roles = {
            k: store._store.get_element_any_domain(j).properties["name"].value
            for k, j in node["actants"].items()
        }
        sig = [node["template_ref"], node["semantic_status"], node["temporal_mode"], node["polarity"], roles]
        if (
            sig[:2] != ["fixture:T:" + pred, "KNOWN"]
            or node["polarity"] != True
            or roles != dict(zip(["SUBJECT", "RECIPIENT" if pred == "CALL" else "OBJECT"], args))
        ):
            return dict(error=str(sig))
        return dict(ms=total / 1e6, front=frontend / 1e6, probes=len(s.calls), sig=sig)


if __name__ == "__main__":
    morph = MorphProvider()
    valid = []
    for i, case in enumerate(cases):
        try:
            a, b = [go(i, n, morph) for n in (0, 1)]
            ok = "error" not in a and a.get("sig") == b.get("sig")
            if ok:
                valid.append(i)
            print(
                i, ok, a.get("error", a.get("ms")), b.get("error", b.get("ms")), a.get("probes"), flush=True
            )
        except Exception as e:
            print(i, repr(e), flush=True)
    print(valid, flush=True)
    group = [1,2,3,4,5,6,7,8,10,12,17,19]
    assert set(group)<=set(valid)
    valid = group
    rng = random.Random(137)
    with open(sys.argv[1], "w") as f:
        for mode, provider, rounds in [("default", None, 6), ("reuse", morph, 10)]:
            for run in range(-1, rounds):
                rng.shuffle(valid)
                for j, i in enumerate(valid):
                    pair = {}
                    for n in [0, 1] if (run + i) % 2 else [1, 0]:
                        pair[["old", "new"][n]] = go(i, n, provider)
                    assert pair["old"]["sig"] == pair["new"]["sig"], pair
                    if run >= 0:
                        print(
                            json.dumps(
                                dict(mode=mode, run=run, i=i, text=cases[i][0], **pair), ensure_ascii=False
                            ),
                            file=f,
                            flush=True,
                        )
                print(mode, run, flush=True)
    if len(sys.argv) > 2:
        import gc
        import tracemalloc

        peaks = []
        for mode, provider in (("default", None), ("reuse", morph)):
            for i in sorted(valid):
                for n in (0, 1):
                    gc.collect()
                    tracemalloc.start()
                    try:
                        result = go(i, n, provider)
                        peak = tracemalloc.get_traced_memory()[1]
                        assert "sig" in result
                        peaks.append(dict(mode=mode, i=i, engine=("old", "new")[n], peak_bytes=peak))
                    finally:
                        tracemalloc.stop()
        Path(sys.argv[2]).write_text(json.dumps(peaks, indent=2) + "\n")
