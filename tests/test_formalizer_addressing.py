from ah.formalizer.addressing import canonical_hash, observation_id


def test_canonical_length_prefix_disambiguates_concatenation():
    assert canonical_hash('ab', 'c') != canonical_hash('a', 'bc')


def test_canonical_preserves_argument_order():
    assert canonical_hash('a', 'b') != canonical_hash('b', 'a')


def test_canonical_distinguishes_types():
    assert canonical_hash(1) != canonical_hash('1')
    assert canonical_hash(True) != canonical_hash(1)


def test_canonical_sorts_only_unordered_collections():
    assert canonical_hash({'b': 1, 'a': 2}) == canonical_hash({'a': 2, 'b': 1})
    assert canonical_hash(['a', 'b']) != canonical_hash(['b', 'a'])


def test_observation_id_is_deterministic():
    assert observation_id('src', 0, 10) == observation_id('src', 0, 10)


def test_observation_id_changes_with_range():
    assert observation_id('src', 0, 10) != observation_id('src', 0, 11)


def test_observation_id_changes_with_source():
    assert observation_id('src1', 0, 10) != observation_id('src2', 0, 10)

def test_legacy_replay_revision_and_changed_span(tmp_path):
    from ah.core.journal import JournalChannel
    from ah.formalizer.canonical_ledger import digest
    from ah.formalizer.run_binding import InterpretationRunBinding
    from ah.formalizer.v7_pipeline import _observation

    journal = JournalChannel(tmp_path / "source")
    binding = InterpretationRunBinding(journal)
    old = "observation:" + digest(["src", [0, 4]])
    raw = {"source_id": "src", "range": [0, 4]}
    first = _observation("Иван", version=1, observation_id=old, raw_input=raw)
    assert binding.acquire("run", old, 1, snapshot_data=first)
    binding = InterpretationRunBinding(journal)
    assert _observation("Иван", version=1, raw_input=raw, binding=binding) == first
    same = _observation("Игор", version=2, raw_input=dict(raw, source_revision=2), binding=binding)
    assert same["observation_id"] == old
    moved = _observation("Игорь", version=1, raw_input=dict(raw, source_revision=2, range=[0,5]), binding=binding)
    assert moved["observation_id"] == observation_id("src", 0, 5)
    assert moved["supersedes_observation_id"] == old
