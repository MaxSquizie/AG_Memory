from itertools import permutations, product

from ah.incremental import prefix_pairs
from ah.incremental.compiler import Anchor, compile_prefix
from ah.incremental.morphology import Morph, lexical_readings, occurrences
from ah.incremental.prefix_pairs import Arc, PrefixPairs


def build(text, domains=None):
    prefix = PrefixPairs()
    tokens = occurrences(text)
    if domains is None:
        domains = (None,) * len(tokens)
    for token, readings in zip(tokens, domains, strict=True):
        prefix.append(token, readings)
    return prefix


def test_lexical_recovery_keeps_corrections_and_predictions_at_one_address():
    token = occurrences("  пинимает.")[0]
    readings = lexical_readings(token)
    assert token.surface == "пинимает" and (token.start, token.end) == (2, 10)
    assert any(reading.source == "predicted" and reading.correction is None for reading in readings)
    assert {(reading.lemma, reading.correction) for reading in readings if reading.source == "dictionary"} >= {
        ("понимать", "понимает"), ("принимать", "принимает"),
    }
    assert all(type(reading.pos) is str for reading in readings if reading.pos)


def test_prefix_rechecks_only_incident_pairs_and_preserves_addresses(monkeypatch):
    real_evaluate = prefix_pairs.evaluate_pair
    evaluated = []

    def evaluate(left, right, *domains):
        evaluated.append((left, right))
        return real_evaluate(left, right, *domains)

    monkeypatch.setattr(prefix_pairs, "evaluate_pair", evaluate)
    prefix = build("Мать любит мать.")
    assert evaluated == [(0, 1), (0, 2), (1, 2)]
    original = prefix.arcs
    domain = prefix.domains[0]
    prefix.replace_readings(0, reversed(domain))
    assert len(evaluated) == 3

    prefix.replace_readings(0, [reading for reading in domain if reading.case == "nomn"])
    assert evaluated[3:] == [(0, 1), (0, 2)]
    assert prefix.versions == (1, 0, 0)
    unchanged_pair = [arc for arc in original if {arc.head, arc.dependent} == {1, 2}]
    assert all(any(value is arc for value in prefix.arcs) for arc in unchanged_pair)
    replay = build("Мать любит мать.", prefix.domains)
    assert set(prefix.arcs) == set(replay.arcs)
    result = compile_prefix(prefix, closed=True).solve()
    assert result.count == 1


def closed_tree_oracle(prefix):
    for morphology in product(*prefix.domains):
        for root, reading in enumerate(morphology):
            if reading.pos != "VERB" or reading.mood != "indc":
                continue
            incoming = [[] for _ in morphology]
            for arc in prefix.arcs:
                if (arc.rule != "pp" and arc.dependent != root and morphology[arc.head] == arc.head_reading
                        and morphology[arc.dependent] == arc.dependent_reading):
                    incoming[arc.dependent].append(arc)
            for arcs in product(*(choices for index, choices in enumerate(incoming) if index != root)):
                argument_slots = [(arc.head, arc.label) for arc in arcs if arc.label in {"nsubj", "obj", "iobj"}]
                if len(argument_slots) != len(set(argument_slots)):
                    continue
                reached = {root}
                for _ in morphology:
                    reached.update(arc.dependent for arc in arcs if arc.head in reached)
                if len(reached) == len(morphology):
                    yield morphology, frozenset(arcs), root


def test_closed_compiler_matches_tree_enumeration_across_readings_and_order():
    noun = Morph(lemma="роль", pos="NOUN", gender="femn", number="sing", person="3per", case="nomn")
    ambiguous = (noun, Morph(lemma="роль", pos="NOUN", gender="femn", number="sing", person="3per", case="accs"))
    verb = (Morph(lemma="распределять", pos="VERB", mood="indc", number="sing", person="3per", transitivity="tran"),)
    adjective = (Morph(lemma="новый", pos="ADJF", gender="femn", number="sing", case="accs"),)
    for order in dict.fromkeys(permutations((ambiguous, ambiguous, verb, adjective))):
        prefix = build("токен токен токен токен", order)
        compiled = compile_prefix(prefix, closed=True)
        solution = compiled.solve()
        expected = set(closed_tree_oracle(prefix))
        actual = set()
        for assignment in solution.enumerate():
            reading = compiled.reading(assignment)
            root, = reading.roots
            actual.add((reading.morphology, frozenset(reading.arcs), root))
        assert actual == expected
        assert solution.count == len(expected) == 2


def test_missing_interpredicate_rule_requires_multiple_forced_roots():
    verb = Morph(lemma="предикат", pos="VERB", mood="indc")
    modifier = Morph(lemma="наречие", pos="ADVB")
    prefix = build("токен токен", [(verb,), (verb,)])
    assert compile_prefix(prefix).solve().exists
    closed = compile_prefix(prefix, closed=True)
    assert not closed.solve().exists
    assert {(d.code, d.token) for d in closed.diagnostics} == {("RULE_GAP", 0), ("RULE_GAP", 1)}
    prefix.replace_readings(1, (verb, modifier))
    closed = compile_prefix(prefix, closed=True)
    assert closed.solve().count == 1 and not closed.diagnostics


def test_compiler_excludes_disconnected_cycles_even_with_local_support(monkeypatch):
    verb = Morph(lemma="предикат", pos="VERB", mood="indc")

    def evaluate(left, right, *_):
        if (left, right) == (1, 2):
            return (Arc(1, 2, "conj", verb, verb, "fixture"), Arc(2, 1, "conj", verb, verb, "fixture"))
        return ()

    monkeypatch.setattr(prefix_pairs, "evaluate_pair", evaluate)
    prefix = build("один два три", [(verb,)] * 3)
    closed = compile_prefix(prefix, closed=True)
    solution = closed.solve()
    assert not solution.exists and closed.diagnose(solution)[0].code == "NO_ALTERNATIVE"
    opened = compile_prefix(prefix)
    assert opened.solve().supports()["head", 0] == {Anchor.ROOT, Anchor.PENDING}


def test_prepositional_attachment_couples_case_and_group_edge():
    prefix = build("Иван увидел человека с дорогим биноклем.")
    compiled = compile_prefix(prefix, closed=True)
    solution = compiled.solve()
    trees = {frozenset((arc.head, arc.label, arc.dependent) for arc in compiled.reading(row).arcs)
             for row in solution.enumerate()}
    shared = {(1, "nsubj", 0), (1, "obj", 2), (5, "case", 3), (5, "amod", 4)}
    assert trees == {frozenset(shared | {host}) for host in ((1, "obl", 5), (2, "nmod", 5))}
    assert solution.count == 2

    for noun, expected in (("дом", False), ("дому", True)):
        prefix = build(f"Олег идёт к {noun}.")
        compiled = compile_prefix(prefix, closed=True)
        solution = compiled.solve()
        assert solution.exists == expected
        if solution.exists:
            assert {reading.case for reading in solution.supports()["morph", 3]} == {"datv"}
        else:
            assert compiled.diagnose(solution)[0].code == "NO_ALTERNATIVE"


def test_numeral_agreement_excludes_competing_number_and_case():
    from ah.incremental.morphology import Morph
    from ah.incremental.prefix_pairs import counted_form

    forms = {
        (case, number): Morph(pos="NOUN", lemma="n", case=case, number=number)
        for case in ("accs", "gent")
        for number in ("sing", "plur")
    }
    for hundreds in (0, 100, 1200):
        for suffix in range(100):
            numeral = Morph(lemma=str(hundreds + suffix), grammemes=frozenset({"NUMB"}))
            matches = {key for key, form in forms.items() if counted_form(form, numeral)}
            if suffix in range(11, 15) or suffix % 10 not in range(1, 5):
                assert matches == {("gent", "plur")}
            else:
                assert matches == {("accs" if suffix % 10 == 1 else "gent", "sing")}


def test_relation_probe_partitions_global_supports_without_tree_enumeration():
    from ah.incremental.compiler import Attachment, Compiled
    from ah.incremental.constraints import TableFactor
    from ah.incremental.probes import best_site, restrict

    noun = Morph(lemma="x", pos="NOUN")
    verb = Morph(lemma="y", pos="VERB")
    tokens = occurrences("x y")
    key = ("head", 0)
    choices = tuple(Attachment(Arc(1, 0, label, verb, noun, "syntactic")) for label in ("obj", "obl", "nsubj"))
    for order in permutations(choices):
        domains = {key: order, ("morph", 0): (noun,), ("morph", 1): (verb,)}
        compiled = Compiled(domains, (TableFactor((key,), [(v,) for v in choices[:2]]),), (0, 0), ())
        site = best_site(tokens, compiled, compiled.solve().supports())
        assert site[3] == "relation" and set(site[-1]) == {"obj", "obl"}
        for label, group in site[-1].items():
            result = restrict(compiled, key, group).solve()
            assert result.count == 1 and next(iter(result.supports()[key])).arc.label == label
            assert best_site(tokens, compiled, result.supports()) is None
