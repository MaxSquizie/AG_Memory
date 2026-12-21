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
    _, _, full = native_fixture(tmp_path / "ledger")
    empty = test_release(AHCore())
    rule = grammar()

    def evaluate(kind, text, mode):
        state = state_for(text, "ins" if text.endswith("книгой") else "acc")
        release = {"grammar": None, "full": full, "without_entry": empty}[mode]
        structures = []
        for match in enumerate_matches(
            state, [rule], "T2", {"max_source_tokens": 64}, release
        ):
            structures.append(match.rule["rule_id"])
            if release:
                lemma = "любить" if text.split()[1] == "любит" else "читать"
                entry = lexical_entry(release, text.split()[1], lemma, "VERB")
                structures.extend(entry.senses)
        return structures

    cases = {
        "transitive": (
            "студент любит книгу",
            "студент любит книгой",
            "учитель читает газету",
        )
    }
    text = cases["transitive"][0]
    assert evaluate("transitive", text, "full") == ["transitive", "LIKE"]
    assert evaluate("transitive", text, "without_entry") == ["transitive"]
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
        "genitive": ("дверь дома", "стол окну", "край поля"),
        "preposition_government": ("столе на", "столе без", "шкафу в"),
    }

    def evaluate(kind, text, mode):
        head, dependent = map(lexical_readings, occurrences(text))
        return [
            (h, d, label)
            for h in head
            for d in dependent
            for label, reason in relations(h, d)
            if reason == kind
        ]

    report = construction_coverage(cases, cases, evaluate)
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
