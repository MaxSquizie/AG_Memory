"""P32.3: separate slot coverage, live parsing and commit semantics."""

from itertools import combinations
from math import comb

import pytest
import test_session
from test_group_scope import read

from ah.incremental.driver import Turn
from ah.incremental.gap_alignment import Word, bounded, project
from ah.incremental.morphology import occurrences, original_readings
from ah.incremental.position_lattice import Alignment, derivations, projected
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.syntax import Forest
from tools.formalizer_v7_test_support import NativeSelector

memory_session = test_session.session


def test_every_subset_including_nested_omissions():
    # Compare the incremental automaton with the exhaustive mathematical oracle.
    n = 9
    a = Alignment(n, range(n))
    for j in range(n + 1):
        paths = list(a.paths())
        assert len(paths) == comb(n, j)
        assert {
            tuple(b.position for b in path if b.occurrence is not None)
            for path in paths
        } == set(combinations(range(n), j))
        a.append_column(set(range(n)))
    assert not list(a.paths())


def test_position_permissions():
    a = Alignment(3, {0, 2})
    a.append_column({0, 2})
    assert not list(a.paths())
    a.append_column({1})
    assert [[b.occurrence for b in path] for path in a.paths()] == [[0, 1, None]]


# One real complete grammatical witness per normalized dependency.
FOREST = [
    ("Иван купил красную ручку.", "root nsubj amod obj"),
    ("Пётр не читал книгу.", "neg"),
    ("Иван помог брату.", "obl"),
    ("Я хочу спать.", "xcomp"),
    ("Он знает, что брат спит.", "punct mark advcl ccomp"),
    ("Иван читал книгу и газету.", "cc conj"),
    ("Письмо написано автором.", "nsubj:pass"),
    ("Я купил две книги.", "nummod"),
    ("Иван Иванов купил машину.", "flat"),
    ("Дом был построен вчера.", "aux:pass advmod"),
    ("Иван купил обложку книги.", "nmod"),
    ("Я видел читающего книгу мальчика.", "acl"),
    ("Дети пришли из школы.", "case"),
    ("Двадцать два ученика пришли.", "compound"),
    ("Экспедиция была очень сложной.", "cop"),
    (
        "Сквозь гильзу продет стержень, который может легко двигаться вдоль гильзы.",
        "acl:relcl",
    ),
]
SPECIAL = [
    ("Иван разрешил брату читать книгу.", "iobj", {}),
    ("Олег, Иван пришёл.", "vocative", {"detached": 1}),
    ("Ну, Иван пришёл.", "discourse", {"detached": 1}),
    ("Мой брат, инженер, приехал.", "appos", {"group": "Apposition"}),
    ("Мой брат, инженер, приехал.", "parataxis", {"group": "Parenthetical"}),
    (
        "В городе, в центре, стоял дом.",
        "clarification",
        {"group": "Clarification", "role": "LOCATION"},
    ),
    ("Иван будет читать книгу.", "aux", {}),
]


# Each remnant changes an independent anchor, so copying the original
# sentence or replaying its selected reading cannot satisfy these checks.
CHANGES = {
    "iobj": (0, "Пётр"),
    "root": (0, "Олег"),
    "nsubj": (1, "взял"),
    "amod": (0, "Олег"),
    "obj": (0, "Олег"),
    "neg": (0, "Иван"),
    "obl": (0, "Олег"),
    "xcomp": (1, "люблю"),
    "punct": (0, "Иван"),
    "mark": (0, "Иван"),
    "advcl": (0, "Иван"),
    "ccomp": (0, "Иван"),
    "cc": (0, "Олег"),
    "conj": (0, "Олег"),
    "nsubj:pass": (1, "сделано"),
    "nummod": (0, "Он"),
    "flat": (0, "Олег"),
    "aux:pass": (0, "Храм"),
    "advmod": (0, "Храм"),
    "nmod": (0, "Олег"),
    "acl": (0, "Он"),
    "case": (0, "Друзья"),
    "compound": (1, "три"),
    "cop": (0, "Работа"),
    "acl:relcl": (1, "книгу"),
    "vocative": (2, "Пётр"),
    "discourse": (2, "Пётр"),
    "appos": (5, "ушёл"),
    "clarification": (6, "виднелся"),
    "parataxis": (5, "ушёл"),
    "aux": (0, "Пётр"),
}


def check_slot(tokens, r, j):
    label = next((a.label for a in r.arcs if a.dependent == j), "root")
    k, change = CHANGES[label]
    assert k != j and change != tokens[k].surface
    tokens = list(tokens)
    old = tuple(
        Word(t.surface, i, (f,))
        for i, (t, f) in enumerate(zip(tokens, r.morphology, strict=True))
    )
    # Only raw surface forms of surviving occurrences enter the remnant.
    tokens[k] = occurrences(change)[0]
    rest = tuple(
        Word(t.surface, len(old) + i, original_readings(t))
        for i, t in enumerate(tokens)
        if i != j
    )
    variants = projected(PrefixPairs(), old, r, rest, bounded)
    assert any(
        row[k].surface == change
        and r.morphology[j].lemma == q.morphology[j].lemma
        and {(a.head, a.label, a.dependent) for a in q.arcs}
        == {(a.head, a.label, a.dependent) for a in r.arcs}
        and [n for n, w in enumerate(row) if w.inherited and w.needs_confirmation]
        == [j]
        for row, q in variants
    )


@pytest.mark.parametrize(
    "text,label",
    [(s, l) for s, ls in FOREST for l in ls.split()],
    ids=[l for _, ls in FOREST for l in ls.split()],
)
def test_forest_position(text, label):
    tokens = occurrences(text)
    for r in derivations(Forest(tokens), bounded):
        sites = {"root": r.roots[0], **{a.label: a.dependent for a in r.arcs}}
        if label in sites:
            check_slot(tokens, r, sites[label])
            return
    pytest.fail(f"No grammatical witness for {label}")


@pytest.mark.parametrize("text,label,answers", SPECIAL, ids=[l for _, l, _ in SPECIAL])
def test_provider_position(text, label, answers):
    step = read(text, **answers)
    assert step.decision.admissible
    r = step.decision.reading
    check_slot(step.tokens, r, next(a.dependent for a in r.arcs if a.label == label))


def test_reuses_solved_prefix_and_invalidates_on_edit():
    p = PrefixPairs()
    for t in occurrences("Иван помог брату, а Мария — сестре."):
        p.append(t)
        project(p, ("s", 0, t.end))
    _, net = next(iter(p.position_networks.values()))
    assert net.propagate() is net.cached
    assert net.propagate()[1].exists
    prior = net.cached
    project(
        p, ("s", 0, p.tokens[-1].end), lambda *a: 0, lambda *a, **k: pytest.fail(str(a))
    )
    assert net.cached is prior
    p.replace_readings(0, ())
    assert not p.position_networks and not p.position_sources


class Select(NativeSelector):
    def __init__(self, transfer="?", role="OBJECT"):
        super().__init__()
        self.transfer = transfer
        self.role = role

    def select_probe(self, text, p):
        if p.slot == "ellipsis":
            return self.transfer
        if p.slot == "structure":
            return next((str(i) for i, v in enumerate(p.options, 1) if "obj" in v), "?")
        if p.slot == "morphology":
            return next(
                (str(i) for i, v in enumerate(p.options, 1) if "ADJF" in v), "?"
            )
        if p.slot == "role" and self.role in p.options:
            return str(1 + p.options.index(self.role))
        return "?"


@pytest.mark.parametrize(
    "text,expected,role",
    [
        (
            "Письмо написано Иваном, а книга — Марией.",
            "книга написана Марией",
            "SUBJECT",
        ),
        (
            "Иван будет читать книгу, а Мария — журнал.",
            "Мария будет читать журнал",
            "OBJECT",
        ),
        (
            "Иван помог старшему брату, а Мария увидела младшего.",
            "Мария увидела младшего брата",
            "RECIPIENT",
        ),
        (
            "Иван купил красную ручку, а Пётр — две синие.",
            "Пётр купил две синие ручки",
            "OBJECT",
        ),
        (
            "Иван подарил брату книгу. А Мария — ручку.",
            "Мария подарила брату ручку",
            "RECIPIENT",
        ),
        ("Иван купил две книги, а Мария — пять.", "Мария купила пять книг", "OBJECT"),
        ("Иван — хороший врач, а Пётр — плохой.", "Пётр плохой врач", "OBJECT"),
        (
            "Иван работает быстро, а Мария — медленно.",
            "Мария работает медленно",
            "HOW-TO",
        ),
        (
            "Иван подарил брату книгу, а Мария — ручку.",
            "Мария подарила брату ручку",
            "RECIPIENT",
        ),
        ("Иван помог брату. А сестре — Мария.", "сестре помогла Мария", "RECIPIENT"),
        (
            "Иван подарил брату книгу, а Мария — сестре —.",
            "Мария подарила сестре книгу",
            "RECIPIENT",
        ),
        (
            "Ну, Иван пришёл, а — Пётр пришёл.",
            "Ну , Пётр пришёл",
            "OBJECT",
        ),
    ],
)
def test_new_families_persist(memory_session, text, expected, role):
    reopen, actors = memory_session
    dr = reopen()
    dr.selector = Select("1", role)
    d = dr.process(text, Turn("s", *actors, function="ASSERTION"))[-1].decision
    assert d.admissible, (d.probes, d.issues)
    assert " ".join(t.surface for t in d.recovery.tokens).endswith(expected)
    out = dr.memory.outcomes[d.source]
    assert out.report and out.report.applied, out.error
    store = reopen().memory.store
    assert len([u for u in store.ledger.f_visible() if u.startswith("N:")]) == 2


@pytest.mark.parametrize("answer", ["0", "?", "2"])
def test_no_transfer_no_commit(memory_session, answer):
    reopen, actors = memory_session
    dr = reopen()
    dr.selector = Select(answer, "RECIPIENT")
    d = dr.process(
        "Иван подарил брату книгу, а Мария — ручку.",
        Turn("s", *actors, function="ASSERTION"),
    )[-1].decision
    assert any(p.slot == "ellipsis" for p in d.probes)
    assert not d.admissible
    assert not any(u.startswith("N:") for u in reopen().memory.store.ledger.f_visible())


def test_grammar_positions_are_accounted_for():
    import ast
    import inspect

    from ah.incremental import composition, dependencies, prefix_pairs
    from ah.incremental.syntax_selection import ALIASES

    def labels(expr):
        if isinstance(expr, ast.Constant):
            yield expr.value
        elif isinstance(expr, ast.IfExp):
            yield from labels(expr.body)
            yield from labels(expr.orelse)

    normalized = {**ALIASES, "obl:agent": "obl"}
    generated = {"root"}
    for module in (dependencies, prefix_pairs):
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            if isinstance(node, ast.Yield) and isinstance(node.value, ast.Tuple):
                for label in labels(node.value.elts[0]):
                    generated.add(normalized.get(label, label))
    assert generated == {l for _, ls in FOREST for l in ls.split()}
    for node in ast.walk(ast.parse(inspect.getsource(composition.controlled))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "attach":
            generated.update(labels(node.args[2]))
    assert set(CHANGES) == generated | {l for _, l, _ in SPECIAL}
    assert set(CHANGES) == {l for _, ls in FOREST for l in ls.split()} | {
        l for _, l, _ in SPECIAL
    }


def test_transfer_of_predicate_does_not_license_recipient(memory_session):
    class SelectOne(Select):
        def select_probe(self, text, p):
            if p.slot == "ellipsis":
                return "1" if "root" in p.options[0] else "2"
            return super().select_probe(text, p)

    reopen, actors = memory_session
    dr = reopen()
    dr.selector = SelectOne()
    d = dr.process(
        "Иван подарил брату книгу, а Мария — ручку.",
        Turn("s", *actors, function="ASSERTION"),
    )[-1].decision
    assert len([p for p in d.probes if p.slot == "ellipsis"]) == 2
    assert not d.admissible
    assert not any(u.startswith("N:") for u in reopen().memory.store.ledger.f_visible())


def test_unsupported_new_genitive_needs_its_own_confirmation(memory_session):
    class Genitive(Select):
        def select_probe(self, text, p):
            if p.slot == "morphology":
                return next(str(i) for i, v in enumerate(p.options, 1) if "gent" in v)
            return super().select_probe(text, p)

    reopen, actors = memory_session
    dr = reopen()
    dr.selector = Genitive()
    d = dr.process(
        "Оля купила сок, а Лена — чай.",
        Turn("s", *actors, function="ASSERTION"),
    )[-1].decision
    assert any(p.slot == "ellipsis" and "сок" in p.options[0] for p in d.probes)
    assert not d.admissible
    assert not any(u.startswith("N:") for u in reopen().memory.store.ledger.f_visible())


@pytest.mark.parametrize(
    "changed,shift",
    [
        ("Пётр продал синюю книгу.", False),
        ("Мария продала синий карандаш.", True),
    ],
)
def test_all_nonempty_remnants_of_real_tree(changed, shift):
    tokens = occurrences("Иван купил красную ручку.")
    source = next(
        r
        for r in derivations(Forest(tokens), bounded)
        if {a.label for a in r.arcs} == {"nsubj", "amod", "obj"}
    )
    changes = occurrences(changed)
    old = tuple(
        Word(t.surface, i, (f,))
        for i, (t, f) in enumerate(zip(tokens, source.morphology, strict=True))
    )
    prefix = PrefixPairs()
    for size in range(1, len(old)):
        for visible in combinations(range(len(old)), size):
            rest = tuple(
                Word(changes[i].surface, len(old) + k, original_readings(changes[i]))
                for k, i in enumerate(visible)
            )
            # A hidden predicate/adjective can agree with a new head.
            # Hidden Иван and ручку cannot change lexical gender.
            conflict = shift and (
                (1 in visible and 0 not in visible)
                or (2 in visible and 3 not in visible)
            )
            found = any(
                tuple(i for i, w in enumerate(row) if not w.inherited) == visible
                and all(row[i].surface == changes[i].surface for i in visible)
                for row, _ in projected(prefix, old, source, rest, bounded)
            )
            assert found == (not conflict), visible


@pytest.mark.parametrize("delimiter,position", [(", а", 9), (". А", 2)])
@pytest.mark.parametrize(
    "first,second,recipient",
    [
        ("Иван разрешил брату читать книгу", "Пётр разрешил — читать журнал.", "брату"),
        (
            "Антон попросил Ивана закрыть дверь",
            "Пётр попросил — закрыть окно.",
            "Ивана",
        ),
    ],
)
def test_controlled_recipient_survives_reopen(
    memory_session, delimiter, position, first, second, recipient
):
    class Control(Select):
        def select_probe(self, text, p):
            if p.slot == "attachment":
                return next(
                    (str(i) for i, v in enumerate(p.options, 1) if "попросил" in v), "1"
                )
            if p.slot == "control":
                return "1"
            if p.slot == "structure":
                return next(
                    (str(i) for i, v in enumerate(p.options, 1) if "iobj" in v), "?"
                )
            return super().select_probe(text, p)

    reopen, actors = memory_session
    dr = reopen()
    dr.selector = Control("1")
    d = dr.process(
        f"{first}{delimiter} {second}",
        Turn("s", *actors, function="ASSERTION"),
    )[-1].decision
    assert d.admissible, d.issues
    assert d.recovery.inherited == (position,)
    assert d.recovery.tokens[position].surface == recipient
    assert dr.memory.outcomes[d.source].report.applied
    ledger = reopen().memory.store.ledger
    nodes = ledger.data["nodes"]
    visible = ledger.f_visible()
    parents = [nodes[n]["actants"] for n in visible if n.startswith("N:")]
    assert len(parents) == 2
    for parent in parents:
        child = nodes[parent["OBJECT"]]["actants"]
        assert child["SUBJECT"] == parent["RECIPIENT"]
        assert parent["OBJECT"] not in visible
    assert len({nodes[p["OBJECT"]]["actants"]["OBJECT"] for p in parents}) == 2
