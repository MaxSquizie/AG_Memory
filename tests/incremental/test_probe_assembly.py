from copy import deepcopy
import pytest
from ah.core import AHCore
from ah.core.journal import JournalChannel
from ah.formalizer.resources.loader import ResourceRelease
from ah.incremental.driver import Driver, Turn
from ah.incremental.probe_support import Evidence, Verdict, reduce_domain
from ah.incremental.probe_templates import Axis, Focus, Templates, UnsupportedContrast
from ah.incremental.semantic_choices import resolve, CONTRACTS
from tools.formalizer_v7_test_support import binary_rule, role, test_release


class Answers:
    def __init__(self, *answers):
        self.calls = []
        self.answers = iter(answers)

    def select_probe(self, text, probe):
        self.calls.append(probe)
        return next(self.answers)


def test_axis_reuse_is_bound_to_meaning(tmp_path):
    log = JournalChannel(tmp_path / "probes")
    for i, (axis, word) in enumerate(
        [(Axis.REFERENCE, "они"), (Axis.REFERENCE, "она"), (Axis.SCOPE, "только")]
    ):
        templates = Templates(log)
        question, labels = templates.build(
            axis, word, ({"span": "a", "number": 1}, {"span": "b", "number": 1})
        )
        assert word in question and labels == ("span=a", "span=b")
        assert templates.reused == int(i == 1)
    assert len(templates.patterns) == 2
    assert not any(x in str(log.scan_unprocessed()) for x in ("они", "она", "только"))


def test_full_support():
    yes = Evidence("one", Verdict.SUPPORTED, "case")
    no = Evidence("two", Verdict.CONTRADICTION, "agreement")
    wait = Evidence("three", Verdict.UNKNOWN, "case")
    for proof in ((no, yes), (yes, no), (no, wait), ()):
        assert reduce_domain(
            ("a", "b"), {"a": (yes,), "b": proof}, complete=True
        ).candidates == ("a", "b")
    for complete in (False, True):
        selected = resolve(
            "attachment",
            Answers(),
            "s",
            (0, 2),
            "он",
            (("a", "A"),),
            ("test",),
            forced=True,
            evidence={"a": (yes,)},
            complete=complete,
        )
        assert selected.candidate == ("a" if complete else None)
    assert not reduce_domain(("a",), {"a": (wait,)}, complete=True).proven
    assert not reduce_domain(("a",), {"a": (no,)}, complete=True).candidates


@pytest.mark.parametrize("family", tuple(CONTRACTS))
def test_answers_are_subsets(family):
    rows = (("a", "A"), ("b", "B"), ("c", "C"))
    yes = Evidence("1", Verdict.SUPPORTED, "compatible")
    no = Evidence("2", Verdict.CONTRADICTION, "case")
    for raw, expected in (
        ("1", "a"),
        ("2", "c"),
        ("0", None),
        ("?", None),
        ("3", None),
    ):
        selector = Answers(raw, raw)
        result = resolve(
            family,
            selector,
            "s",
            (0, 2),
            "он",
            rows,
            ("test",),
            complete=True,
            evidence={"a": (yes,), "b": (no, no), "c": (no, yes)},
        )
        assert result.candidate == expected
        assert selector.calls[0].options == ("A", "C")


def test_missing_primitive_or_indistinguishable_no_call():
    for family, options in (
        ("unknown_kind", ("A", "B")),
        ("role", ({"role": "x"}, {"other": "y"})),
        ("role", ("A", "A")),
    ):
        result = resolve(
            family, Answers(), "s", (0, 2), "он", tuple(zip("ab", options)), ("g",)
        )
        assert result.status == "UNRESOLVED"
    with pytest.raises(UnsupportedContrast):
        Templates().build(Focus(Axis.ROLE, rows=({"role": "x"},)), "он", ("a", "b"))


def framed(*frames):
    senses = []
    rules = []
    for n, (name, prep, case) in enumerate(frames):
        sid = "frame" + str(n)
        argument = role(name, (case,))
        argument["allowed_preps"] = [prep]
        senses.append((sid, "увидеть", "VERB", [role("SUBJECT"), argument]))
        rule = binary_rule("r" + str(n), "", second="abl")
        del rule["input_feature_pattern"]["captures"]["p"]["lemma"]
        rule["output"]["edges"][1]["role_id"] = name
        rules.append(rule)
    release = test_release(AHCore(), senses, rules)
    manifest = deepcopy(release.manifest)
    del manifest["signed_review_id"], manifest["coverage_report"]
    manifest["schema_version"] = "v8"
    for n, frame in enumerate(
        next(r for r in manifest["entries"] if r["kind"] == "R-V")["entries"]
    ):
        frame["construction_id"] = rules[n]["rule_id"]
    return ResourceRelease(manifest, require_review=False)


def test_attachment_does_not_assign_role():
    text = "Я увидел туриста с биноклем."
    for reply, name in (("1", "LOCATION"), ("2", "TOOL"), ("?", None), ("0", None)):
        selector = Answers("1", reply)
        release = framed(
            ("TOOL", "с", "abl"),
            ("LOCATION", "с", "abl"),
            ("TIME", "в", "abl"),
            ("CAUSE", "с", "dat"),
        )
        d = Driver(selector, release=release).process(text, Turn("s"))[-1].decision
        assert [p.slot for p in selector.calls] == ["attachment", "role"]
        assert set(selector.calls[1].options) == {"TOOL", "LOCATION"}
        assert dict(d.roles).get(4) == name
        assert d.admissible == bool(name)
    selector = Answers("2")
    d = Driver(selector).process(text, Turn("n"))[-1].decision
    assert d.admissible and not d.roles and len(selector.calls) == 1


def test_only_supported_role_bypasses_model():
    selector = Answers("1")
    d = (
        Driver(selector, release=framed(("TOOL", "с", "abl"), ("TIME", "в", "abl")))
        .process("Я увидел туриста с биноклем.", Turn("s"))[-1]
        .decision
    )
    assert d.admissible and d.roles == ((4, "TOOL"),)
    assert [p.slot for p in selector.calls] == ["attachment"]


def test_equivalent_results_after_elimination():
    no = Evidence("read", Verdict.CONTRADICTION, "case")
    result = resolve(
        "scope",
        Answers(),
        "s",
        (0, 2),
        "он",
        (("a", "A"), ("b", "B"), ("c", "C")),
        ("g",),
        evidence={"c": (no,)},
        complete=True,
        outcomes={"a": ["x"], "b": ["x"], "c": ["y"]},
    )
    assert result.status == "IRRELEVANT" and not result.candidate


def test_missing_dictionary_does_not_invent_role():
    selector = Answers("1", "?")
    d = Driver(selector).process("Я увидел туриста с биноклем.", Turn("s"))[-1].decision
    assert not d.roles and not d.admissible
    assert [p.slot for p in selector.calls] == ["attachment", "role"]
    assert "TOOL" in selector.calls[-1].options


def test_transfer_without_lexical_rules(tmp_path):
    journal = JournalChannel(tmp_path / "transfer")
    for n, (text, role) in enumerate(
        (
            ("Турист рассматривал горы в бинокль.", "TOOL"),
            ("Фотограф заметил птицу в полдень.", "TIME"),
        )
    ):
        selector = Answers("1", "?")
        driver = Driver(selector)
        driver.templates = Templates(journal)
        driver.process(text, Turn(str(n)))
        assert [p.slot for p in selector.calls] == ["attachment", "role"]
        assert role in selector.calls[1].options
        assert driver.templates.generated_reused == 2 * n
        assert text.split()[-1].rstrip(".") in selector.calls[1].question
        if n:
            assert "бинокль" not in selector.calls[1].question


def test_inventory_covers_all_calls():
    from tools.v8_probe_inventory import REPORT, report, inventory

    assert REPORT.read_text().partition("\n## Измерения без модели\n")[0] == report()
    assert len(CONTRACTS) == 22
    covered = {
        axis
        for _, _, _, tags, focus, _ in inventory()
        if focus != "передача исходной схемы"
        for axis in tags.split(", ")
    }
    assert covered | {c.axis.name for c in CONTRACTS.values()} | {
        "REFERENT_CLASS"
    } == set(Axis.__members__)


def test_missing_frame_does_not_close_the_search():
    base = framed(("LOCATION", "с", "abl"), ("TOOL", "с", "abl"))
    manifest = deepcopy(base.manifest)
    frames = next(r["entries"] for r in manifest["entries"] if r["kind"] == "R-V")
    del frames[-1]["construction_id"]
    release = ResourceRelease(manifest, require_review=False)
    selector = Answers("1", "?")
    d = (
        Driver(selector, release=release)
        .process("Я увидел туриста с биноклем.", Turn("s"))[-1]
        .decision
    )
    assert not d.roles and not d.admissible
    assert {"LOCATION", "TOOL"} <= set(selector.calls[-1].options)


def test_impossible_verbal_attachment_leaves_nominal_without_probe():
    selector = Answers()
    release = framed(("LOCATION", "в", "abl"), ("TIME", "с", "dat"))
    d = (
        Driver(selector, release=release)
        .process("Я увидел туриста с биноклем.", Turn("s"))[-1]
        .decision
    )
    assert d.admissible and not d.roles and not selector.calls
    assert any(
        a.head == 2 and a.dependent == 4 and a.label == "nmod" for a in d.reading.arcs
    )
    assert any(
        kind == "head" and index == 4 and choice.arc.head == 1 and reason == "VALENCY"
        for (kind, index), choice, reason in d.exclusions
    )


def test_no_admissible_role_or_other_host_blocks_without_call():
    selector = Answers()
    release = framed(("LOCATION", "в", "abl"), ("TIME", "с", "dat"))
    d = (
        Driver(selector, release=release)
        .process("Я увидел с биноклем туриста.", Turn("s"))[-1]
        .decision
    )
    assert not selector.calls and not d.admissible and not d.roles
    assert any(issue.subcode == "NO_ALTERNATIVE" for issue in d.issues)


def test_valency_factors_are_reversible_and_do_not_multiply_structural_choices():
    from ah.incremental.compiler import compile_prefix
    from ah.incremental.morphology import occurrences
    from ah.incremental.incremental_solver import IncrementalSolver
    from ah.incremental.valency import with_valency
    from ah.incremental.probes import restrict

    prefix = Driver(
        release=framed(("LOCATION", "с", "abl"), ("TOOL", "с", "abl"))
    ).new_prefix()
    for token in occurrences("Я увидел туриста с биноклем"):
        prefix.append(token)
    compiled = compile_prefix(prefix, closed=True)
    engine = IncrementalSolver()
    initial = compiled.solve(engine)
    joint = with_valency(compiled, prefix, initial.supports())
    assert initial.count == 2 and joint.solve(engine).count == 3
    for role in ("LOCATION", "TOOL"):
        selected = restrict(
            joint,
            ("role", 4),
            [b for b in joint.domains["role", 4] if b and b.name == role],
        )
        result = selected.solve(engine)
        assert result.count == 1
        assert next(iter(result.supports()["head", 4])).arc.head == 1
        assert result.supports() == selected.solve().supports()
    assert compiled.solve(engine).supports() == initial.supports()


def test_every_site_recipe_builds_and_transfers_without_model(tmp_path):
    from ah.incremental.probe_templates import Assembly, BindingKind
    from tools.v8_probe_inventory import recipes

    sites = list(recipes())
    assert sites
    for i, site in enumerate(sites):
        journal = JournalChannel(tmp_path / str(i))
        for index, word in enumerate(("лес", "переход")):
            templates = Templates(journal)
            params = {}
            if BindingKind.PAIR in site.bindings:
                params["pair"] = (word, "B")
            if BindingKind.GOVERNOR in site.bindings:
                params["governor"] = "видит"
            if BindingKind.PREVIOUS in site.bindings:
                params["previous"] = "context"
            labels = ("first", "second")
            options = labels
            if site.fields:
                rows = tuple(
                    {f: value if f == site.fields[0] else "shared" for f in site.fields}
                    for value in labels
                )
                if site.compact:
                    params["rows"] = rows
                else:
                    options = rows
            focus = Focus(site.axis, **params)
            built = Assembly.compose(focus, word, options)
            assert tuple(b.kind for b in built.bindings) == site.bindings, site
            question, shown = templates.build(focus, word, options)
            assert word in question and "shared" not in repr(shown), site
            assert len(shown) == len(labels) and all(
                v in z for v, z in zip(labels, shown)
            ), site
            assert templates.reused == index, site
            assert all(
                value in question for b in built.bindings for value in b.values
            ), site


def test_unrenderable_binding_and_indistinguishable_values_do_not_reach_model():
    from ah.incremental.probes import ask

    for focus, labels in (
        (Focus(Axis.CLAUSE, pair="ab"), ("a", "b")),
        (Focus(Axis.SCOPE, pair=("a", "b"), governor="x"), ("a", "b")),
        (Axis.ROLE, ("too close", "too  close")),
        (Axis.REFERENCE, ({"id": 1}, {"id": "1"})),
    ):
        selector = Answers()
        probe, answer = ask(
            selector, "s", (0, 2), "он", focus, labels, slot="test", grounds=("test",)
        )
        assert (
            not selector.calls
            and answer == "?"
            and "UNSUPPORTED_CONTRAST" in probe.grounds
        )


def test_contradictions_are_addressable_and_incomplete_search_is_not_a_proof():
    rows = (("a", "one"), ("b", "two"))
    no = Evidence("r1", Verdict.CONTRADICTION, "case")
    evidence = {key: (no,) for key, _ in rows}
    selector = Answers()
    result = resolve(
        "role",
        selector,
        "s",
        (0, 2),
        "он",
        rows,
        ("test",),
        evidence=evidence,
        complete=True,
    )
    assert result.status == "NO_ALTERNATIVE" and not selector.calls
    assert dict(result.rejected) == evidence
    result = resolve(
        "role", None, "s", (0, 2), "он", rows, ("test",), evidence=evidence
    )
    assert result.status == "UNRESOLVED" and not result.rejected
    assert not reduce_domain(
        ("a",), {"a": (Evidence("r1", "unsupported", "case"),)}, complete=True
    ).proven


def test_occupied_direct_object_eliminates_verbal_attachment_before_question():
    selector = Answers()
    decision = (
        Driver(selector, release=framed(("OBJECT", "с", "abl")))
        .process("Я увидел туриста с биноклем.", Turn("s"))[-1]
        .decision
    )
    assert decision.admissible and not selector.calls
    assert any(a.head == 2 and a.dependent == 4 for a in decision.reading.arcs)


@pytest.mark.parametrize(
    "text,dep",
    [
        ("Турист рассматривал горы биноклем.", 3),
        ("Турист рассматривал горы в бинокль.", 4),
        ("Фотограф заметил птицу в полдень.", 4),
    ],
)
def test_unframed_retains_semantic_choice_and_explains_occupied_object(text, dep):
    selector = Answers(*(["1", "?"] if dep == 4 else ["?"]))
    d = Driver(selector).process(text, Turn("s"))[-1].decision
    assert [p.slot for p in selector.calls] == (
        ["attachment", "role"] if dep == 4 else ["role"]
    )
    options = selector.calls[-1].options
    assert {"TOOL", "TIME", "MATERIAL"} <= set(options) and "OBJECT" not in options
    assert (("role", dep), "OBJECT", "OCCUPIED:obj:1:2") in d.exclusions
    assert not d.roles and not d.admissible


def test_missing_required_object_does_not_promote_a_location():
    selector = Answers()
    d = Driver(selector).process("Иван положил на стол.", Turn("s"))[-1].decision
    assert not selector.calls and not d.admissible and not d.roles
    assert any(i.subcode == "SLOT_UNDECIDED" for i in d.issues)


@pytest.mark.parametrize("maximum", [None, 2])
def test_unproven_or_multiple_cardinality_preserves_the_attachment(maximum):
    manifest = deepcopy(framed(("OBJECT", "с", "abl")).manifest)
    frame = next(r for r in manifest["entries"] if r["kind"] == "R-V")["entries"][0]
    bounds = frame["roles"][1]["cardinality"]
    if maximum is None:
        del bounds["max"]
    else:
        bounds["max"] = maximum
    selector = Answers("?")
    decision = (
        Driver(selector, release=ResourceRelease(manifest, require_review=False))
        .process("Я увидел туриста с биноклем.", Turn("s"))[-1]
        .decision
    )
    assert not decision.admissible and not decision.roles
    assert [p.slot for p in selector.calls] == ["attachment"]
    assert len(selector.calls[0].options) == 2


def test_two_open_roles_do_not_establish_a_uniqueness_constraint():
    selector = Answers("1", "1", "1", "?")
    Driver(selector).process("Иван писал карандашом на бумаге.", Turn("s"))
    probes = [p for p in selector.calls if p.slot == "role"]
    assert len(probes) == 2
    assert probes[0].options[0] in probes[1].options
