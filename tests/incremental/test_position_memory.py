"""Full P32.3 path. Each [word] marks the expected source of a single gap."""

import pytest
import test_session
from test_positions import CHANGES

from ah.incremental.driver import Turn
from tools.formalizer_v7_test_support import NativeSelector

memory_session = test_session.session


# Fixed witnesses, independent of the order of the syntactic forest.
WITNESSES = {
    "root": "Иван [купил] красную ручку, а Олег — красную ручку.",
    "nsubj": "[Иван] купил красную ручку, а — взял красную ручку.",
    "amod": "Иван купил [красную] ручку, а Олег купил — ручку.",
    "obj": "Иван купил красную [ручку], а Олег купил красную —.",
    "neg": "Пётр [не] читал книгу, а Иван — читал книгу.",
    "obl": "Иван помог [брату], а Олег помог —.",
    "xcomp": "Иван хочет [спать], а Пётр хочет —.",
    "punct": "Он знает[,] что брат спит, а Иван знает — что брат спит.",
    "mark": "Он знает, [что] брат спит, а Иван знает, — брат спит.",
    "advcl": "Иван пришёл, если Пётр [ушёл], а Олег пришёл, если Пётр —.",
    "ccomp": "Он знает, что брат [спит], а Иван знает, что брат —.",
    "cc": "Иван читал книгу [и] газету, а Олег читал книгу — газету.",
    "conj": "Иван читал книгу и [газету], а Олег читал книгу и —.",
    "nsubj:pass": "[Письмо] написано автором, а — сделано автором.",
    "nummod": "Я купил [две] книги, а он купил — книги.",
    "flat": "Иван [Иванов] купил машину, а Олег — купил машину.",
    "aux:pass": "Дом [был] построен вчера, а храм — построен вчера.",
    "advmod": "Дом был построен [вчера], а храм был построен —.",
    "nmod": "Иван купил обложку [книги], а Олег купил обложку —.",
    "acl": "Я видел [читающего] книгу мальчика, а он видел — книгу мальчика.",
    "case": "Дети пришли [из] школы, а друзья пришли — школы.",
    "compound": "[Двадцать] два ученика пришли, а — три ученика пришли.",
    "cop": "Экспедиция [была] очень сложной, а работа — очень сложной.",
    "acl:relcl": "Иван увидел дом, который [построил] Пётр, а Олег увидел дом, который — Пётр.",
    "iobj": "Иван разрешил [брату] читать книгу, а Пётр разрешил — читать книгу.",
    "vocative": "[Олег], Иван пришёл, а —, Пётр пришёл.",
    "discourse": "[Ну], Иван пришёл, а —, Пётр пришёл.",
    "appos": "Мой брат, [инженер], приехал, а мой брат, —, ушёл.",
    "parataxis": "Мой брат, [инженер], приехал, а мой брат, —, ушёл.",
    "clarification": "В городе, в [центре], стоял дом, а в городе, в —, виднелся дом.",
    "aux": "Иван [будет] читать книгу, а Пётр — читать книгу.",
}


class Answers(NativeSelector):
    def __init__(self, label="", reject=False):
        super().__init__()
        self.label = label
        self.reject = reject

    def select_probe(self, text, p):
        if self.reject and p.slot == "ellipsis":
            return "?"
        targets = {
            "modality": "DESIRE",
            "role": "LOCATION",
            "structure": "dependency=obj",
        }
        if self.label == "obl":
            targets["role"] = "RECIPIENT"
        if self.label == "nsubj:pass":
            targets["role"] = "SUBJECT"
        if self.label == "appos":
            targets.update(attachment="брат [", structure="dependency=appos")
        if self.label == "clarification":
            targets.update(attachment="городе [", structure="dependency=clarification")
        if "«дом»" in p.question:
            targets["attachment"] = "увидел ["
        if p.slot == "attachment" and "«книгу»" in p.question:
            targets["attachment"] = "читать ["
        return next(
            (
                str(i)
                for i, o in enumerate(p.options, 1)
                if targets.get(p.slot, "") in o
            ),
            "1",
        )


def run(memory_session, text, answers):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = answers
    if "вчера" in text:
        from copy import deepcopy

        from tools.formalizer_v7_test_support import digest, sign_test_release

        m = deepcopy(driver.memory.release.manifest)
        for e in m["entries"]:
            if e["kind"] == "TemporalRules":
                e["entries"] = [
                    {"pattern": "вчера", "kind": "DAY_INTERVAL", "day_offset": -1}
                ]
        m["coverage_report"]["units_by_kind"]["TemporalRules"] = 1
        m["coverage_report"]["resource_content_sha256"] = digest(
            {
                k: m[k]
                for k in (
                    "kind",
                    "version",
                    "schema_version",
                    "entries",
                    "dependency_versions",
                )
            }
        )
        driver.memory.release, _ = sign_test_release(m)
    steps = [
        s
        for s in driver.process(
            text,
            Turn(
                "s",
                *actors,
                function="ASSERTION",
                time_anchor="2026-12-14T12:00:00+03:00",
            ),
        )
        if s.boundary
    ]
    for step in steps:
        d = step.decision
        assert d.admissible, (d.issues, d.probes)
        out = driver.memory.outcomes[d.source]
        assert out.report and out.report.applied, (
            out.error,
            out.state and out.state.diagnostics,
        )
    return steps, reopen().memory.store.ledger


def test_inventory():
    assert set(WITNESSES) == set(CHANGES)


@pytest.mark.parametrize("label", WITNESSES)
def test_one_missing_position(memory_session, label):
    raw = WITNESSES[label]
    start = raw.index("[")
    end = raw.index("]") - 1
    text = raw.replace("[", "").replace("]", "")
    steps, ledger = run(memory_session, text, Answers(label))
    (step,) = steps
    d = step.decision
    r = d.recovery
    assert r
    (j,) = r.inherited
    assert r.fragments[j] == ("s", start, end)
    assert r.tokens[j].surface.lower() == text[start:end].lower()
    assert [t.surface.lower() for t in r.tokens] == [
        text[start:end].lower() if t.surface == "—" else t.surface.lower()
        for t in step.tokens
    ]
    assert ledger.f_visible()
    if label in {"acl", "acl:relcl"}:
        links = [
            v for v in ledger.data["usage_links"].values() if v["kind"] == "NOMINAL"
        ]
        assert len(links) == 2
        for link in links:
            assert link["node_ref"] not in ledger.f_visible()
            assert link["parent_ref"] in ledger.s_accessible()
            assert link["node_ref"] in ledger.s_accessible()
            assert link["root_support_ref"] in ledger.paths()
            assert link["host_role"] == ("SUBJECT" if label == "acl" else "OBJECT")
            assert (
                ledger.data["nodes"][link["node_ref"]]["actants"][link["host_role"]]
                == link["host_ref"]
            )
    elif label in {"advcl", "ccomp", "xcomp", "punct", "mark"}:
        assert all(
            child.operator
            == {"advcl": "IMPLIES", "xcomp": "EMBED"}.get(label, "CONTENT")
            for child in r.scope.tree.children
        )
    else:
        assert (
            next((a.label for a in r.reading.arcs if a.dependent == j), "root") == label
        )


@pytest.mark.parametrize("separator", [", а", ". А"])
@pytest.mark.parametrize("dash", ["— ", ""])
@pytest.mark.parametrize(
    "first,second,expected,label",
    [
        ("Иван подарил брату книгу", "Мария", "Мария подарила брату ручку", "obl"),
        ("Иван хочет читать книгу", "Пётр", "Пётр хочет читать журнал", "xcomp"),
    ],
)
def test_unmarked_and_control(
    memory_session, separator, dash, first, second, expected, label
):
    text = f"{first}{separator} {second} {dash}{expected.split()[-1]}."
    steps, ledger = run(memory_session, text, Answers(label))
    d = steps[-1].decision
    assert " ".join(t.surface for t in d.recovery.tokens).endswith(expected)
    assert len(d.recovery.inherited) == 2
    parents = [
        ledger.data["nodes"][k]["actants"]
        for k in ledger.f_visible()
        if k.startswith("N:")
    ]
    assert len(parents) == 2
    if label == "xcomp":
        for parent in parents:
            assert parent["OBJECT"] not in ledger.f_visible()
            assert (
                ledger.data["nodes"][parent["OBJECT"]]["actants"]["SUBJECT"]
                == parent["SUBJECT"]
            )
    else:
        assert all("RECIPIENT" in p for p in parents)


@pytest.mark.parametrize(
    "text",
    [
        "Иван знает, что брат спит. А Пётр —, что сын спит.",
        "Иван купил книгу и ушёл. А Пётр — журнал и ушёл.",
    ],
)
def test_previous_complex_scope_requires_original(memory_session, text):
    from ah.formalizer.write_permissions import _REVISION

    steps, ledger = run(memory_session, text, Answers())
    a, b = steps
    assert b.decision.recovery.scope == a.decision.scope
    reopen, _ = memory_session
    store = reopen().memory.store
    assert ledger.f_visible()
    from ah.formalizer.addressing import resolve_observation

    driver = reopen()
    oid = resolve_observation(*a.decision.source, binding=driver.memory.binding)
    store.retract_observation(oid, 1, trigger_ref="remove", writer=_REVISION)
    assert not reopen().memory.store.ledger.f_visible()


def test_no_guess_without_confirmation(memory_session):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Answers(reject=True)
    d = driver.process(
        "Иван подарил брату книгу, а Мария ручку.",
        Turn("s", *actors, function="ASSERTION"),
    )[-1].decision
    assert not d.admissible and any(p.slot == "ellipsis" for p in d.probes)
    assert not reopen().memory.store.ledger.f_visible()


def test_complete_predications_need_no_ellipsis(memory_session):
    text = "Иван подарил брату книгу, а Мария купила ручку."
    steps, _ = run(memory_session, text, Answers("obl"))
    (s,) = steps
    assert s.decision.recovery is None
    assert all(p.slot != "ellipsis" for p in s.decision.probes)


def test_several_unmarked_remnants(memory_session):
    steps, ledger = run(
        memory_session,
        "Иван подарил брату книгу, а Мария ручку, а Пётр тетрадь.",
        Answers("obl"),
    )
    r = steps[-1].decision.recovery
    assert [r.tokens[i].surface for i in r.inherited] == [
        "подарила",
        "брату",
        "подарил",
        "брату",
    ]
    parents = [
        ledger.data["nodes"][k]["actants"]
        for k in ledger.f_visible()
        if k.startswith("N:")
    ]
    assert len({p["OBJECT"] for p in parents}) == 3
    assert all("RECIPIENT" in p for p in parents)


@pytest.mark.parametrize("separator", [", а", ". А"])
def test_modal_scope_not_promoted_to_fact(memory_session, separator):
    class Modal(Answers):
        def select_probe(self, text, p):
            if p.slot == "modality":
                return str(1 + p.options.index("POSSIBLE"))
            return super().select_probe(text, p)

    steps, ledger = run(
        memory_session, f"Иван может читать книгу{separator} Пётр — журнал.", Modal()
    )
    tree = steps[-1].decision.recovery.scope.tree
    assert all(
        b.operator == "POSSIBLE"
        for b in (tree.children if tree.operator == "AND" else (tree,))
    )
    assert not any(n.startswith("N:") for n in ledger.f_visible())


def test_unresolved_inner_scope_never_materializes(memory_session):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Answers()
    text = (
        "Сквозь гильзу продет стержень, который может легко двигаться вдоль гильзы, "
        "а сквозь трубу продет стержень, который — легко двигаться вдоль гильзы."
    )
    d = driver.process(text, Turn("s", *actors, function="ASSERTION"))[-1].decision
    assert not d.admissible
    assert any(i.code == "SCOPE_NOT_COVERED" for i in d.issues)
    assert not reopen().memory.store.ledger.f_visible()


def test_recheck_modality_after_transfer(memory_session):
    class Unsure(Answers):
        def select_probe(self, text, p):
            if p.slot == "modality" and "Пётр" in text:
                return "?"
            return super().select_probe(text, p)

    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Unsure()
    steps = [
        s
        for s in driver.process(
            "Иван хочет читать книгу. А Пётр — журнал.",
            Turn("s", *actors, function="ASSERTION"),
        )
        if s.boundary
    ]
    assert steps[0].decision.admissible
    assert not steps[1].decision.admissible
    assert steps[1].decision.probes[-1].slot == "modality"
    assert len(reopen().memory.store.ledger.f_visible()) == 1


def test_passive_agent_requires_independent_support():
    from dataclasses import replace

    from ah.incremental.gap_alignment import bounded
    from ah.incremental.morphology import occurrences
    from ah.incremental.position_lattice import derivations, merge_passive
    from ah.incremental.syntax import Forest

    r = next(
        r
        for r in derivations(Forest(occurrences("Письмо написано автором.")), bounded)
        if any(a.rule == "passive_agent" for a in r.arcs)
    )
    assert list(merge_passive([r, r])) == [r]
    other = replace(
        r,
        arcs=tuple(
            replace(a, rule="passive_oblique") if a.rule == "passive_agent" else a
            for a in r.arcs
        ),
    )
    (merged,) = merge_passive([other, r])
    assert any(a.rule == "short_predication" for a in merged.arcs)
