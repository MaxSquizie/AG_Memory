import json
import sys
import time
import tracemalloc
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_ellipsis, commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


CASES = [
    ("Иван спит.", "ATOM", ""),
    ("Иван не пришёл.", "NEG", ""),
    ("Иван читает книгу.", "ATOM", ""),
    ("Книгу читает Иван.", "ATOM", ""),
    ("Иван положил", "DEFER", "2"),
    ("Иван положил книгу", "ATOM", ""),
    ("Иван положил книгу на", "END_OF_TEXT", ""),
    ("Иван положил книгу на стол.", "AMBIGUOUS", "?"),
    ("Иван положил книгу на стол.", "NO_ALTERNATIVE", "0"),
    ("Иван положил книгу на стол.", "PROBE_NO_ANSWER", "99"),
    ("Иван положил книгу на стол.", "ATOM", ("1", "LOCATION")),
    ("Иван положил книгу на стол.", "NOMINAL_GROUP", "2"),
    ("Иван читает книгу. А Мария — журнал.", "ELLIPSIS", ""),
    ("Иван читает. А Мария пишет.", "FULL", ("1", "1")),
    ("Иван любит свою мать. Мария — тоже.", "DEFER", "?"),
    ("Если Иван придёт, Мария обрадуется. А Пётр — тоже.", "DEFER", "?"),
    ("Что ты читал?", "QUERY", ""),
    ("Книгу.", "END_OF_TEXT", ""),
    ("Если Иван придёт, Мария обрадуется.", "IMPLIES", ""),
    ("Не каждый студент сдал экзамен и получил диплом.", "NOT", ""),
    ("Он купил книгу.", "X", ""),
    ("Он видел его.", "AMBIGUOUS", "?"),
    ("Он видел его.", "X2", "1"),
    ("Он смотрел на него.", "AMBIGUOUS", "?"),
    ("Иван спит. Мария читает книгу.", "ATOM", ""),
]


def run(index, text, expected, reply, directory):
    selector = Mock()
    replies = iter(reply if isinstance(reply,tuple) else (reply,reply))
    def respond(prompt):
        answer = next(replies)
        if answer.isdigit() or answer=="?":
            return answer
        return next(line.split(".")[0] for line in prompt.splitlines() if line.endswith(". "+answer))
    selector.select.side_effect = respond
    driver = Driver(selector if reply else None)
    store, binding, release = native_fixture(directory / str(index))
    tracemalloc.reset_peak()
    initial = tracemalloc.get_traced_memory()[0]
    start = time.perf_counter()
    steps = driver.process(text, Turn(str(index), "speaker", "listener"))
    elapsed = time.perf_counter() - start
    peak = tracemalloc.get_traced_memory()[1] - initial
    trace = []
    for step in steps:
        d = step.decision
        trace.append(
            dict(
                span=d.source,
                boundary=step.boundary,
                readings=d.readings,
                waits=[asdict(w) for w in d.expectations],
                issues=[asdict(i) for i in d.issues],
                probes=[asdict(p) for p in d.probes],
                admissible=d.admissible,
                metrics=[asdict(m) for m in step.metrics],
            )
        )
    d = steps[-1].decision
    outcome = "QUERY" if d.query else "REFUSED"
    if d.issues:
        outcome = (
            "DEFER"
            if any(i.disposition for i in d.issues)
            else d.issues[0].subcode or d.issues[0].code
        )
    result = {}
    if d.admissible:
        try:
            if d.recovery:
                parent=next(s for s in steps if s.boundary and s.decision.source==d.recovery.antecedent)
                _,premise=commit_frontier(parent,text,store,binding,release,NativeSelector())
                if not premise.applied:
                    raise ValueError("ELLIPSIS_UNGROUNDED")
                state, report = commit_ellipsis(
                    driver, steps[-1], store, binding, release, NativeSelector()
                )
            else:
                state, report = commit_frontier(
                    steps[-1], text, store, binding, release, NativeSelector()
                )
        except ValueError as exc:
            outcome = str(exc)
        else:
            outcome = report.terminal
            if report.applied:
                (root,) = report.node_refs
                node = store.ledger.data["nodes"][root]
                args = node.get("actants", {})
                xs = {
                    uid
                    for uid in args.values()
                    if store._store.get_element_any_domain(uid).meta.get(
                        "referential_placeholder"
                    )
                }
                outcome = node.get("function_id", "ATOM")
                if "OBJECT" in args:
                    ref = store._store.get_element_any_domain(args["OBJECT"])
                    value = ref.properties.get("name")
                    spans = (
                        binding.input_snapshot(report.observation_id, 1)
                        .get("frontier_evidence", {})
                        .get("mention_ranges", {})
                    )
                    if (
                        len(spans) == 1
                        and value
                        and value.value == text[slice(*next(iter(spans.values())))]
                        and "LOCATION" not in args
                    ):
                        outcome = "NOMINAL_GROUP"
                if xs:
                    outcome = "X2" if len(xs) == 2 else "X"
                elif d.recovery:
                    outcome = "ELLIPSIS"
                elif (
                    d.scope
                    and d.scope.operator == "ATOM"
                    and d.reading.morphology[0].pos == "CONJ"
                ):
                    outcome = "FULL"
                elif (
                    outcome == "NOT"
                    and node["polarity"] is False
                    and not store.ledger.data["nodes"][node["operands"][0]].get(
                        "function_id"
                    )
                ):
                    outcome = "NEG"
                result = dict(
                    root=root,
                    roles=args,
                    polarity=node.get("polarity"),
                    evidence=binding.input_snapshot(report.observation_id, 1)[
                        "frontier_evidence"
                    ],
                )
    errors = []
    if any(not s.boundary and s.decision.admissible for s in steps):
        errors.append("premature")
    if selector.select.call_count != (len(reply) if isinstance(reply,tuple) else 2 if reply == "99" else int(bool(reply))):
        errors.append("probe_count")
    if result:
        for word, i, j in result["evidence"]["tokens"]:
            raw = (
                binding.input_snapshot(report.observation_id, 1)["text"]
                if d.recovery
                else text
            )
            if raw[i:j] != word:
                errors.append("provenance")
        if not store.ledger.paths() or root not in store.ledger.f_visible():
            errors.append("support")
    elif store.ledger.f_visible():
        errors.append("unexpected_write")
    for step in steps:
        for wait in step.decision.expectations:
            if wait.closes_on == "obj" and (wait.blocks_frontier or not all(
                f.transitivity == "tran" for f in step.domains[wait.token]
            )):
                errors.append("valency")
    return dict(
        text=text,
        expected=expected,
        observed=outcome,
        match=outcome == expected and not errors,
        errors=errors,
        premature=sum(not s.boundary and s.decision.admissible for s in steps),
        probe_calls=selector.select.call_count,
        seconds=elapsed,
        peak_bytes=peak,
        trace=trace,
        result=result,
    )


if __name__ == "__main__":
    tracemalloc.start()
    with TemporaryDirectory() as tmp:
        records = [run(i, *case, Path(tmp)) for i, case in enumerate(CASES)]
    Path(sys.argv[1]).write_text(
        json.dumps(records, ensure_ascii=False, indent=2, default=str) + "\n"
    )
    if all(r["match"] for r in records):
        print(len(records), "matched")
    for row in records:
        if not row["match"]:
            print(row["text"], row["expected"], row["observed"])
    if not all(row["match"] for row in records):
        raise SystemExit(1)
