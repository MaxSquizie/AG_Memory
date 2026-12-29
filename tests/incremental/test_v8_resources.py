from copy import deepcopy
from dataclasses import replace

import pytest

from ah.core import AHCore
from ah.formalizer.resources.bundle import lexical_entry
from ah.formalizer.resources.coverage import construction_coverage
from ah.formalizer.resources.loader import ResourceRelease, ResourceMissing
from ah.formalizer.state import FormalizationState, MorphVariant, TokenEvidence
from ah.formalizer.syntax_rules import (
    SyntaxRuleError,
    enumerate_matches,
    grammar_only,
    validate_rules,
)
from tools.formalizer_v7_test_support import binary_rule, native_fixture, test_release


def test_release_is_pinned_before_lookup(tmp_path):
    _, _, release = native_fixture(tmp_path / "resources")
    pinned = release.pin()
    release.entries("R-S").clear()
    with pytest.raises(ResourceMissing, match="INTEGRITY"):
        lexical_entry(release, "люблю", "любить", "VERB")
    entry = lexical_entry(pinned, "люблю", "любить", "VERB")
    assert entry.senses == ("LIKE",)
    assert entry.frames[0]["sense_id"] == entry.templates[0]["sense_id"]
    assert lexical_entry(pinned, "читаю", "читать", "VERB").status == "KNOWLEDGE_ABSENT"
    oov = lexical_entry(pinned, "ALSAI", None, None)
    assert oov.surface == "ALSAI" and oov.status == "OOV_KEEP_AS_IS"
    bad = deepcopy(pinned.manifest)
    bad["signed_review_id"]["signature"] = "broken"
    with pytest.raises(ResourceMissing):
        ResourceRelease(bad)


@pytest.mark.parametrize(
    "kind,field,value",
    [
        ("EventIdentityRule", "merge_policy", "SAME_EVENT"),
        ("StateTransitionRule", "transition", "END"),
        ("ReportBridgingRule", "bridged_attitudes", ["QUOTED"]),
    ],
)
def test_policy_requires_declared_senses(tmp_path, kind, field, value):
    _, _, release = native_fixture(tmp_path / "ledger")
    manifest = deepcopy(release.manifest)
    del manifest["signed_review_id"], manifest["coverage_report"]
    row = dict(
        rule_id="R",
        roles=["SUBJECT"],
        sense_ids=["LIKE"],
        conditions=["same_source"],
        evidence_rule_id="E",
        **{field: value},
    )
    trigger = {
        "EventIdentityRule": "predicate_patterns",
        "ReportBridgingRule": "attitude_triggers",
    }.get(kind, "sense_ids")
    row[trigger] = row.pop("sense_ids")
    if kind == "EventIdentityRule":
        row["identity_conditions"] = row.pop("conditions")
    manifest["entries"].append(
        dict(
            kind=kind,
            version="1",
            schema_version="v7",
            entries=[row],
            dependency_versions={"R-S": "test-v1"},
        )
    )
    manifest["dependency_versions"][kind] = "1"
    assert ResourceRelease(manifest, require_review=False).entries(kind) == [row]
    row[trigger] = ["missing"]
    with pytest.raises(ResourceMissing):
        ResourceRelease(manifest, require_review=False)


def grammar():
    rule = binary_rule("transitive", "читать")
    with pytest.raises(SyntaxRuleError):
        grammar_only(rule["input_feature_pattern"])
    del rule["input_feature_pattern"]["captures"]["p"]["lemma"]
    grammar_only(rule["input_feature_pattern"])
    validate_rules([rule], {"SUBJECT", "OBJECT"})
    return rule


def state_for(text, case):
    state = FormalizationState.new(text)
    for n, (word, pos, cases) in enumerate(
        zip(
            text.split(),
            ("NOUN", "VERB", "NOUN"),
            (("nom",), (), (case,) if case else ()),
        )
    ):
        start = text.index(word)
        state.evidence.append(
            TokenEvidence(
                word,
                str(n),
                start,
                start + len(word),
                variants=(MorphVariant(word, pos, frozenset(cases)),),
            )
        )
    return state


def test_wait_for_missing_case_and_retry():
    state = state_for("автор пишет книгу", None)
    rule = grammar()
    assert not enumerate_matches(state, [rule], "T2", {"max_source_tokens": 64}, None)
    assert any(
        e.get("retry_on") == "FEATURE_CHANGED" and e["token_ref"] == "2"
        for e in state.syntax_trace
    )
    token = state.evidence[2]
    token.variants = (replace(token.variants[0], cases=frozenset({"acc"})),)
    assert enumerate_matches(state, [rule], "T2", {"max_source_tokens": 64}, None)


def test_constructions_and_lexical_removal(tmp_path):
    from ah.incremental.driver import Driver
    from ah.incremental.morphology import occurrences
    from ah.formalizer.resources.coverage import release_coverage

    manifest, entries = manifest_v8(tmp_path)
    releases = {}
    for mode in ("full", "without_entry", "grammar"):
        for key in ("R-S", "R-V", "TemplateMap"):
            if mode != "full":
                entries[key]["entries"] = [
                    row
                    for row in entries[key]["entries"]
                    if mode == "without_entry" and row["sense_id"] != "LIKE"
                ]
        releases[mode] = ResourceRelease(deepcopy(manifest), require_review=False)

    def evaluate(kind, text, mode):
        release = releases[mode]
        prefix = Driver(release=release).new_prefix()
        for token in occurrences(text):
            prefix.append(token)
        structures = set()
        for rid, bindings in prefix.rules.matches:
            if rid != kind:
                continue
            structures.add((rid, bindings))
            i, form = next((i, v) for k, i, v in bindings if k == "p")
            entry = lexical_entry(
                release, prefix.tokens[i].surface, form.lemma, form.pos
            )
            structures.update((rid, bindings, sense) for sense in entry.senses)
        return structures

    cases = {
        "transitive": (
            "студент любит книгу",
            "студент любит книгой",
            "учитель читает газету",
        )
    }
    text = cases["transitive"][0]
    full = evaluate("transitive", text, "full")
    reduced = evaluate("transitive", text, "without_entry")
    assert any(row[-1] == "LIKE" for row in full)
    assert reduced == {row for row in full if len(row) == 2}
    assert release_coverage(releases["full"], cases, evaluate) == {"transitive": ()}
    assert construction_coverage(["transitive", "missing"], cases, evaluate) == {
        "transitive": (),
        "missing": ("MISSING_SAMPLE",),
    }


def test_prefix_class_coverage():
    from ah.incremental.morphology import occurrences, lexical_readings
    from ah.incremental.prefix_pairs import relations

    cases = {
        "predicate_negation": ("читает не", "читает громко", "смотрит не"),
        "comparative_adverb": ("читает лучше", "идёт тихо", "идёт быстрее"),
        "adverbial": ("идёт тихо", "читает книгу", "пишет быстро"),
        "open_nominal_subject": ("видит ALSAI", "видит кошку", "берёт DRYQ"),
        "open_nominal_object": ("видит ALSAI", "идёт ALSAI", "берёт DRYQ"),
        "subject_agreement": ("читают дети", "читает дети", "идёт дождь"),
        "direct_object": ("видит кошку", "спит книгу", "пишет книгу"),
        "oblique_case": ("пишет ручкой", "видит кошку", "дарит другу"),
        "pp": ("лежит столе", "лежит быстро", "книга шкафу"),
        "numeral_agreement": ("книги две", "домов два", "домов пять"),
        "numeral_part": ("три пятьдесят", "три два", "четыре двадцать"),
        "proper_name": ("Иван Иванов", "Иван дверь", "Мария Петрова"),
        "attribute_agreement": ("книга синяя", "книга синий", "стол новый"),
        "fixed_possessive": ("книга его", "он его", "стол её"),
        "genitive": ("дверь дома", "стол окну", "край поля"),
        "preposition_government": ("столе на", "столе без", "шкафу в"),
    }

    import ast
    import inspect
    from functools import lru_cache
    from ah.incremental.templates import candidates
    from tools.formalizer_v7_test_support import role

    tree = ast.parse(inspect.getsource(relations))
    declared = {
        n.value.elts[1].value for n in ast.walk(tree) if isinstance(n, ast.Yield)
    }
    assert declared == cases.keys()

    @lru_cache(None)
    def releases(word):
        forms = lexical_readings(occurrences(word)[0])
        lemmas = sorted({(x.lemma, x.pos) for x in forms if x.pos and not x.correction})
        assert lemmas
        entries = [
            ("sense_" + str(i), lemma, pos, [role("SUBJECT")])
            for i, (lemma, pos) in enumerate(lemmas)
        ]
        entries.append(("retained", "наблюдение", "NOUN", [role("SUBJECT")]))
        core = AHCore()
        full = test_release(core, entries)
        manifest = deepcopy(full.manifest)
        del manifest["signed_review_id"], manifest["coverage_report"]
        for item in manifest["entries"]:
            if item["kind"] in {"R-S", "R-V", "TemplateMap"}:
                item["entries"] = [
                    row for row in item["entries"] if row["sense_id"] == "retained"
                ]
        reduced = ResourceRelease(manifest, require_review=False)
        reduced.validate_store(core.store)
        return {"grammar": None, "full": full, "without_entry": reduced}

    def evaluate(kind, text, mode):
        first, second = occurrences(text)
        release = releases(first.surface)[mode]
        head, dependent = map(lexical_readings, (first, second))
        readings = set()
        for h in head:
            meanings = ()
            if release:
                mappings = {h.lemma: release.entries("TemplateMap")}
                meanings = tuple(
                    candidates(release, mappings, h.lemma, h.pos, ["SUBJECT"])
                )
                if h.pos and not h.correction:
                    assert bool(meanings) == (mode == "full")
            for d in dependent:
                for label, reason in relations(h, d):
                    if reason == kind:
                        readings.add((h, d, label))
                        readings.update(
                            (h, d, label, m["sense_id"]) for m, _, _ in meanings
                        )
        return readings

    report = construction_coverage(declared, cases, evaluate)
    assert not {k: v for k, v in report.items() if v}


def test_v8_rejects_lexical_shortcuts_in_direct_ast(tmp_path):
    _, _, release = native_fixture(tmp_path / "ledger")
    manifest = deepcopy(release.manifest)
    del manifest["signed_review_id"], manifest["coverage_report"]
    manifest["schema_version"] = "v8"
    with pytest.raises(ResourceMissing, match="Direct lexical"):
        ResourceRelease(manifest, require_review=False)
    syntax = next(x for x in manifest["entries"] if x["kind"] == "SyntaxRules")
    syntax["entries"] = [grammar()]
    ResourceRelease(manifest, require_review=False)


def test_reject_cyclic_output_and_untyped_guard():
    rule = grammar()
    rule["output"]["edges"].append({"kind": "OPERAND", "from": "a", "to": "p"})
    with pytest.raises(SyntaxRuleError, match="cyclic"):
        validate_rules([rule], {"SUBJECT", "OBJECT"})
    rule = grammar()
    rule["input_feature_pattern"]["where"] = {
        "op": "feature_eq",
        "field": "a.number",
        "value": 2,
    }
    with pytest.raises(SyntaxRuleError, match="type mismatch"):
        validate_rules([rule], {"SUBJECT", "OBJECT"})


def manifest_v8(tmp_path):
    _, _, release = native_fixture(tmp_path / "data")
    manifest = deepcopy(release.manifest)
    del manifest["signed_review_id"], manifest["coverage_report"]
    manifest["schema_version"] = "v8"
    entries = {x["kind"]: x for x in manifest["entries"]}
    entries["SyntaxRules"]["entries"] = [grammar()]
    return manifest, entries


@pytest.mark.parametrize(
    "lookup",
    [
        {"missing_field": {"field": "a.lemma"}},
        {"lemma": {"field": "p.lemma"}, "meaning_en": "Private example"},
        {"lemma": {"field": "p.lemma"}, "sense_id": "LIKE"},
        {"lemma": {"field": "p.oov"}},
    ],
)
def test_lookup_requires_typed_general_fields(tmp_path, lookup):
    manifest, entries = manifest_v8(tmp_path)
    syntax = entries["SyntaxRules"]
    syntax["dependency_versions"] = {"R-S": "test-v1"}
    syntax["entries"][0]["input_feature_pattern"]["where"] = dict(
        op="schema_lookup", resource="R-S", key=lookup
    )
    with pytest.raises(ResourceMissing, match="SyntaxRules"):
        ResourceRelease(manifest, require_review=False)


def test_driver_rechecks_missing_case(tmp_path):
    from ah.incremental.driver import Driver, Turn
    from ah.incremental.morphology import occurrences, lexical_readings

    manifest, entries = manifest_v8(tmp_path)
    driver = Driver(release=ResourceRelease(manifest, require_review=False))
    text = "Автор пишет книгу"
    tokens = occurrences(text)
    prefix = driver.new_prefix()
    for token in tokens[:-1]:
        prefix.append(token)
    noun = next(x for x in lexical_readings(tokens[-1]) if x.case == "accs")
    prefix.append(tokens[-1], [replace(noun, case=None)])
    assert not prefix.rules.matches
    assert any(
        e.token == 2 and e.closes_on == "FEATURE_CHANGED" for e in prefix.rules.pending
    )
    prefix.replace_readings(2, [noun])
    assert prefix.rules.matches and not any(e.token == 2 for e in prefix.rules.pending)
    assert driver.process(text, Turn("s"))[-1].rule_matches


def test_required_role_and_repeated_expansion(tmp_path):
    from tools.formalizer_v7_test_support import role

    manifest, entries = manifest_v8(tmp_path)
    frame = next(row for row in entries["R-V"]["entries"] if row["sense_id"] == "LIKE")
    frame["roles"].append(role("LOCATION"))
    with pytest.raises(ResourceMissing, match="valency"):
        ResourceRelease(manifest, require_review=False)
    frame["roles"].pop()
    entries["PredicateSchema"]["entries"] = [
        dict(
            lemma="быть",
            value_ids=["HAVE"],
            value_expansions=[
                dict(rule_id=k, value_ids=["HAVE_PART"]) for k in ("a", "b")
            ],
        )
    ]
    with pytest.raises(ResourceMissing, match="repeated value expansion"):
        ResourceRelease(manifest, require_review=False)


@pytest.mark.parametrize(
    "kind,field,extra",
    [
        (
            "EventIdentityRule",
            "predicate_patterns",
            dict(identity_conditions=["undefined"], merge_policy="SAME_EVENT"),
        ),
        (
            "StateTransitionRule",
            "sense_ids",
            dict(conditions=["same_place"], transition="START"),
        ),
        (
            "ReportBridgingRule",
            "attitude_triggers",
            dict(conditions=["same_source"], bridged_attitudes=["QUOTED"]),
        ),
    ],
)
def test_policy_rejects_unknown_or_insufficient_conditions(
    tmp_path, kind, field, extra
):
    manifest, entries = manifest_v8(tmp_path)
    row = dict(
        rule_id="R",
        roles=["SUBJECT"],
        evidence_rule_id="E",
        **{field: ["LIKE"]},
        **extra,
    )
    manifest["entries"].append(
        dict(
            kind=kind,
            version="1",
            schema_version="v8",
            entries=[row],
            dependency_versions={"R-S": "test-v1"},
        )
    )
    manifest["dependency_versions"][kind] = "1"
    with pytest.raises(ResourceMissing, match="condition"):
        ResourceRelease(manifest, require_review=False)


def test_inventory_includes_all_released_rules_and_constructions(tmp_path):
    from ah.formalizer.resources.coverage import release_coverage

    manifest, entries = manifest_v8(tmp_path)
    entries["R-V"]["entries"][0]["construction_id"] = "new_frame"
    release = ResourceRelease(manifest, require_review=False)
    report = release_coverage(release, {}, None, grammar_classes={"nominal"})
    assert report == {
        key: ("MISSING_SAMPLE",) for key in ("nominal", "new_frame", "transitive")
    }


def test_feature_costs_for_rules_and_links(tmp_path):
    from ah.incremental.costs import Costs
    from ah.incremental.dependencies import compile_links
    from ah.incremental.morphology import occurrences

    state = state_for("автор пишет книгу", "acc")
    state.observation["syntax_budget_scope"] = "SOURCE_WINDOW_V1"
    meter = Costs()
    with meter.window(("s",)):
        enumerate_matches(state, [grammar()], "T2", {"max_source_tokens": 64}, None)
        checks = sum(
            len(row["checks"])
            for row in state.syntax_trace
            if row["event"] == "FEATURE_CHECK_BATCH"
        )
        assert checks and meter.used[("s",), "features"] == checks
        links = compile_links(occurrences("Автор пишет книгу"))
        assert links[-1] and meter.used[("s",), "features"] == checks + links[-1]


def test_rule_cannot_borrow_another_rules_read():
    import json
    from ah.formalizer.resources.rule_dsl import compile_rules, RuleDslError

    rule = grammar()

    def source(name, reads):
        return (
            f"rule {name}:1 {{ stage=T2, reads [{reads}], captures="
            + json.dumps(rule["input_feature_pattern"]["captures"])
            + ', when LOOKUP(R-S,{"lemma":{"field":"p.lemma"}}), emit Emit CANDIDATE_GRAPH '
            + json.dumps(rule["output"])
            + ', priority=0, min_evidence=3, coverage_tag="TEST_ONLY" }'
        )

    first = source("first", "R-S:entries@1")
    compile_rules(first, {"SUBJECT", "OBJECT"}, {"R-S": "1"})
    with pytest.raises(RuleDslError, match="undeclared"):
        compile_rules(first + source("second", ""), {"SUBJECT", "OBJECT"}, {"R-S": "1"})
