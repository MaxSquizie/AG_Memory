from ah.incremental.driver import Driver, Turn
from ah.incremental.groups import ranges
from ah.incremental.morphology import occurrences


class Choices:
    def __init__(self, **rules):
        self.rules = rules

    def select_probe(self, text, probe):
        return self.rules.get(probe.slot, "?")


def test_enclosed_boundaries_and_discontinuous_addresses():
    for opening, closing in (("«", "»"), ("(", ")"), ('"', '"')):
        text = f"{opening}Студент работает. Врач спит.{closing} Иван читает."
        steps = Driver().process(text, Turn("s"))
        assert len([s for s in steps if s.boundary]) == 1
        assert not steps[-1].decision.admissible
    tokens = occurrences("a b c d")
    assert ranges(tokens, (0, 2, 3)) == ((0, 1), (4, 7))


def test_address_requires_confirmation_and_cannot_supply_subject():
    text = "Мама, я работаю."
    for answer in ("0", "?", "2", "1"):
        d = Driver(Choices(detached=answer)).process(text, Turn("s"))[-1].decision
        assert d.admissible == (answer == "1")
        if d.admissible:
            assert {a.label: a.dependent for a in d.reading.arcs} == {
                "vocative": 0,
                "punct": 1,
                "nsubj": 2,
            }


def test_passive_separates_agent_and_patient_and_rejects_mismatch(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    text = "Письмо отправлено Иваном."
    step = Driver(Choices(role="1")).process(text, Turn("p"))[-1]
    store, binding, release = native_fixture(tmp_path / "passive")
    _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
    node = store.ledger.data["nodes"][report.node_refs[0]]
    assert {
        k: store._store.get_element_any_domain(v).properties["name"].value for k, v in node["actants"].items()
    } == {"OBJECT": "Письмо", "SUBJECT": "Иваном"}
    assert not Driver().process(text.replace("отправлено", "отправлены"), Turn("n"))[-1].decision.admissible


def test_template_selection_is_invariant_to_alias_order_and_optional_slots(
    register_symbols,
):
    from ah.core.operations import AHCore
    from tools.formalizer_v7_native_binding import fixture
    from tools.formalizer_component_fixture import with_full_composition
    from ah.incremental.templates import candidates, snapshot

    core = AHCore()
    release = with_full_composition(fixture(core, "native_language")[0], core=core)
    register_symbols(core, release)
    for lemma, roles, mode in [
        ("спать", ["SUBJECT"], "STATE"),
        ("отправить", ["SUBJECT", "OBJECT"], "EVENT"),
    ]:
        mappings = snapshot(core.store, release, {"forms": [[lemma]]})
        for _ in range(2):
            mappings[lemma].reverse()
            [(mapping, actual, _)] = candidates(release, mappings, lemma, "VERB", roles)
            assert actual == mode and set(mapping["roles"]) == set(roles)


def test_modal_scope_cannot_publish_dependent_action(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    text = "Иван может читать книгу."
    for choice, op in [("1", "POSSIBLE"), ("2", "NECESSARY"), ("3", "INTENTION"), ("?", None)]:
        step = Driver(Choices(modality=choice)).process(text, Turn(choice))[-1]
        assert step.decision.admissible == bool(op)
        if op:
            store, binding, release = native_fixture(tmp_path / op)
            _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
            (uid,) = report.node_refs
            assert store.ledger.f_visible() == {uid}
            root = store.ledger.data["nodes"][uid]
            if op=="INTENTION":
                assert root["proposition"]["qualifications"][0]["values"][0]==op
                assert root["actants"]["OBJECT"] in store.ledger.data["nodes"]
            else:
                assert root["function_id"] == op and len(root["operands"]) == 1


def test_shared_object_requires_one_address_for_both_heads():
    text = "Иван читает и обсуждает книгу."
    for answer in ["1", "2", "?"]:
        d = Driver(Choices(shared=answer, completeness="1")).process(text, Turn(answer))[-1].decision
        assert d.admissible == (answer != "?")
        if d.admissible:
            edges = [a for a in d.reading.arcs if a.label == "obj"]
            assert len(edges) == (2 if answer == "1" else 1)
            assert len({a.dependent for a in edges}) == 1


def test_nested_scope_publishes_outer_operator_only(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    text = "Если Иван спит, если Мария работает, Пётр читает книгу."
    step = Driver().process(text, Turn("s"))[-1]
    store, b, r = native_fixture(tmp_path / "nested")
    _, report = commit_frontier(step, text, store, b, r, NativeSelector())
    nodes = store.ledger.data["nodes"]
    (root,) = report.node_refs
    assert store.ledger.f_visible() == {root}
    assert nodes[root]["function_id"] == "IMPLIES"
    _, consequent = nodes[root]["operands"]
    assert nodes[consequent]["function_id"] == "IMPLIES"
    assert all(n not in store.ledger.f_visible() for n in nodes[consequent]["operands"])


def test_reported_speech_keeps_quoted_speaker_and_nonasserted_content(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    for i, clause in enumerate(("Иван сказал: «Я работаю».", "Иван сказал, что Мария работает.")):
        store, b, r = native_fixture(tmp_path / str(i))
        step = Driver(Choices(source="1")).process(clause, Turn("s", "outer", "listener"))[-1]
        _, report = commit_frontier(step, clause, store, b, r, NativeSelector())
        (root,) = report.node_refs
        nodes = store.ledger.data["nodes"]
        content = nodes[root]["actants"]["OBJECT"]
        assert store.ledger.f_visible() == {root} and content in nodes
        assert (nodes[content]["actants"]["SUBJECT"] == nodes[root]["actants"]["SUBJECT"]) == (i == 0)
        store.recover_from_head()
        assert store.ledger.f_visible() == {root}
        independent = Driver().process(clause, Turn("x"))[-1].decision
        assert independent.admissible and not independent.probes


def test_questions_remain_open_without_role_fabrication():
    driver = Driver()
    for i, (query, gaps, variants) in enumerate(
        [
            ("Иван работает?", 0, 0),
            ("Иван работает или Мария спит?", 0, 2),
            ("Кто что читает?", 2, 0),
            ("Где Иван работает?", 1, 0),
        ]
    ):
        d = driver.process(query, Turn(str(i), "a", "b"))[-1].decision
        assert d.query and not d.admissible
        assert len(d.query.query.requested_roles) == gaps
        assert len(d.query.alternatives) == variants
    assert not driver.process("Книгу.", Turn("z", "b", "a"))[-1].decision.answer


def test_open_expectations_match_complete_projection_under_reordering():
    from itertools import permutations
    from ah.incremental.compiler import compile_prefix
    from ah.incremental.expectations import open_expectations, pending
    from ah.incremental.incremental_solver import IncrementalSolver
    from ah.incremental.prefix_pairs import PrefixPairs

    for parts in (
        ("дом", "друга", "у окна"),
        ("в новом доме", "он", "читает"),
        ("две книги", "она", "купила"),
    ):
        for order in permutations(parts):
            prefix = PrefixPairs()
            engine = IncrementalSolver()
            for token in occurrences(" ".join(order)):
                prefix.append(token)
                full = compile_prefix(prefix).solve()
                assert open_expectations(prefix, engine) == (
                    full.exists,
                    tuple(pending(prefix, full.supports())),
                )


def test_designation_requires_full_group_and_explicit_confirmation():
    from ah.incremental.ir_compiler import FrontierGrammar

    for name in ("Научный центр", "Новый центр"):
        for reply in ("1", "2", "?"):
            text = f"{name} (НЦ) работает."
            step = Driver(Choices(designation=reply)).process(text, Turn("s"))[-1]
            assert step.decision.admissible == (reply == "1")
            if reply == "1":
                evidence = FrontierGrammar(step).evidence()
                assert list(evidence["mention_ranges"].values()) == [[0, len(name)]]
                assert evidence["regions"][0]["members"] == (0, 1, 3)
        text = f"{name} (ЦН) работает."
        assert not Driver(Choices(designation="1")).process(text, Turn("s"))[-1].decision.admissible


def test_embedded_questions_cannot_be_promoted_to_conjunction():
    for clause in ("кто работает", "работает ли врач", "где работает врач", "что случилось"):
        step = Driver(Choices(clause="1", completeness="1", role="1")).process(
            "Он спросил, " + clause + ".", Turn("s")
        )[-1]
        assert not step.decision.admissible
        assert step.decision.regions[0].kind == "indirect_question"
        assert not step.decision.probes


def test_nested_quantifier_keeps_negation_inside_consequent(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    text = "Если Иван спит, не каждый студент работает."
    step = Driver().process(text, Turn("s"))[-1]
    store, b, r = native_fixture(tmp_path / "bound")
    _, report = commit_frontier(step, text, store, b, r, NativeSelector())
    (outer,) = report.node_refs
    assert store.ledger.f_visible() == {outer}
    nodes = store.ledger.data["nodes"]
    left, right = nodes[outer]["operands"]
    assert nodes[right]["function_id"] == "NOT"
    (bound,) = nodes[right]["operands"]
    assert nodes[bound]["function_id"] == "FORALL"
    assert left not in nodes[bound]["operands"]


def test_unknown_arguments_keep_surface_and_scope_across_inversion_and_recovery(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    class Unknown:
        def select_probe(self, text, probe):
            assert probe.slot == "morphology"
            return str(next(i for i, value in enumerate(probe.options, 1) if "unknown inflection" in value))

    for i, (a, b) in enumerate((("BlinQ", "ROVI"), ("xyz", "Novera"), ("Флюмекс", "Квиракс"))):
        text = (
            f"Если Иван создаст {a}, Пётр откроет {b}."
            if not i
            else f"Если {a} создаст Иван, {b} откроет Пётр."
        )
        step = Driver(Unknown()).process(text, Turn(str(i)))[-1]
        assert step.decision.admissible and (i == 2 or not step.decision.probes)
        store, binding, release = native_fixture(tmp_path / str(i))
        _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
        (root,) = report.node_refs
        store.recover_from_head()
        nodes = store.ledger.data["nodes"]
        assert store.ledger.f_visible() == {root} and nodes[root]["function_id"] == "IMPLIES"
        for uid, pair in zip(nodes[root]["operands"], (("Иван", a), ("Пётр", b)), strict=True):
            roles = nodes[uid]["actants"]
            assert {
                k: store._store.get_element_any_domain(v).properties["name"].value for k, v in roles.items()
            } == dict(zip(("SUBJECT", "OBJECT"), pair))
        saved = binding.input_snapshot(report.observation_id, 1)["frontier_evidence"]
        assert sum("futr" in f[2] for f in saved["forms"]) == 2
        ambiguous = Driver().process(f"{a} создаст {b}.", Turn("other"))[-1]
        assert not ambiguous.decision.admissible


def test_conditional_wraps_polarity_and_does_not_assert_complement(tmp_path):
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    for idx, text in enumerate(("Она бы не спала.", "Она не спала бы.", "Он бы работал.", "Он работал бы.")):
        store, binding, release = native_fixture(tmp_path / str(idx))
        step = Driver(Choices(morphology="2")).process(text, Turn(str(idx)))[-1]
        _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
        (root,) = report.node_refs
        assert store.ledger.f_visible() == {root}
        nodes = store.ledger.data["nodes"]
        assert nodes[root]["proposition"]["modality"] == "CONDITIONAL"
        child = nodes[nodes[root]["actants"]["OBJECT"]]
        assert (child.get("function_id") == "NOT") == (idx < 2)
