from ah.incremental.segmentation import source_tokens, syntax_tokens


def test_surface_coordinates_survive_split_join_and_unchanged_compounds():
    for text in ("Альфа-Бета Q743", "Ярко-красный X12", "Альфа-Бета — Тест"):
        raw = source_tokens(text)
        parts = syntax_tokens(raw)
        assert "".join(t.surface for t in raw) == "".join(t.surface for t in parts)
        assert all(text[t.start : t.end] == t.surface for t in parts)
        assert all(x.end <= y.start for x, y in zip(parts, parts[1:]))
        assert all(t.surface not in {"Q", "X", "Альфа-Бета"} for t in parts)
        if text.startswith("Ярко"):
            assert parts[0] == raw[0]


def test_supported_edges_do_not_imply_joint_support():
    from ah.incremental.syntax import Forest

    forest = Forest(source_tokens("Письмо прочитает дитя"))
    assert all((2, "nsubj") in forest.options[i] for i in (0, 2))
    assert not forest.contains([(2, "nsubj"), (0, "root"), (2, "nsubj")])
    for i in (0, 2):
        narrowed = forest.restrict(i, (2, "nsubj"))
        assert narrowed.options[2 - i] == [(2, "obj")]
        assert narrowed.count < forest.count
        assert narrowed.contains(narrowed.selected)


def test_narrowed_passive_preserves_one_group_and_one_agent(tmp_path):
    from ah.incremental.driver import Driver, Turn
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import NativeSelector, native_fixture

    class Agent:
        def select_probe(self, text, probe):
            assert probe.slot == "structure"
            return str(
                next(i for i, option in enumerate(probe.options, 1) if option.startswith("obl:agent "))
            )

    text = "Большое письмо отправлено Иваном."
    step = Driver(Agent()).process(text, Turn("source"))[-1]
    assert step.decision.admissible and len(step.decision.probes) == 1
    store, b, r = native_fixture(tmp_path / "passive")
    _, report = commit_frontier(step, text, store, b, r, NativeSelector())
    (uid,) = report.node_refs
    acts = store.ledger.data["nodes"][uid]["actants"]
    assert {k: store._store.get_element_any_domain(v).properties["name"].value for k, v in acts.items()} == {
        "OBJECT": "Большое письмо",
        "SUBJECT": "Иваном",
    }
    assert not Driver().process(text, Turn("unknown"))[-1].decision.admissible
    assert not Driver().process("Большое письмо отправлены.", Turn("bad"))[-1].decision.admissible


def test_genitive_object_needs_negation_in_its_own_clause():
    from ah.incremental.syntax import Forest

    for before in (False, True):
        for negative in (False, True):
            words = ["Он", "не", "нашёл"] if negative else ["Он", "нашёл"]
            words.insert(0 if before else len(words), "ответа")
            forest = Forest(source_tokens(" ".join(words)))
            head = words.index("нашёл") + 1
            assert ((head, "obj") in forest.options[words.index("ответа")]) == negative
