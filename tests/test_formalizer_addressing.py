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