import pytest
import test_session

from ah.incremental.driver import Driver, Turn
from tools.formalizer_v7_test_support import NativeSelector

memory_session = test_session.session


class Select(NativeSelector):
    def __init__(self, voice="Passive:", role="SUBJECT"):
        super().__init__()
        self.voice, self.role = voice, role
        self.calls = []

    def select_probe(self, text, probe):
        self.calls.append((probe.slot, probe.options))
        target = {"voice": self.voice, "role": self.role}.get(probe.slot)
        return next(
            (
                str(i)
                for i, o in enumerate(probe.options, 1)
                if target and o.startswith(target)
            ),
            "?",
        )


def run(driver, actors, source, text):
    step = driver.process(text, Turn(source, *actors))[-1]
    return step.decision, driver.memory.outcomes[step.decision.source]


@pytest.mark.parametrize(
    "statement,question,wrong,answer",
    [
        (
            "Иван будет читать книгу.",
            "Кто будет читать книгу?",
            "Кто читает книгу?",
            "Иван",
        ),
        (
            "Дом строится рабочими.",
            "Кем строится дом?",
            "Кем будет строиться дом?",
            "рабочими",
        ),
        (
            "Мост будет строиться бригадой.",
            "Кем будет строиться мост?",
            "Кем строится мост?",
            "бригадой",
        ),
    ],
)
def test_read_back(memory_session, statement, question, wrong, answer):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Select()
    d, out = run(driver, actors, "s", statement)
    assert out.report and out.report.applied, (d.issues, out.error)
    driver = reopen()
    driver.selector = Select()
    d, out = run(driver, actors, "q", question)
    assert d.query
    assert [m.answer[0][1] for m in out.matches] == [answer], out.error
    d, out = run(driver, actors, "w", wrong)
    assert d.query and not out.matches


@pytest.mark.parametrize(
    "text",
    [
        "Дети будут играть.",
        "Студентка будет читать.",
        "Садовник будет работать.",
        "Иван будет читать книгу.",
        "Книгу будет читать Иван.",
        "Читать книгу будет Иван.",
        "Иван не будет читать книгу.",
        "Иван будет быстро читать книгу.",
        "Буду читать книгу.",
        "Мы будем читать книгу.",
    ],
)
def test_future(text):
    selector = Select()
    steps = Driver(selector).process(text, Turn("s"))
    d = steps[-1].decision
    assert d.admissible and not selector.calls
    (root,) = d.reading.roots
    verb = d.reading.morphology[root]
    (aux,) = [a for a in d.reading.arcs if a.label == "aux"]
    assert verb.tense == "futr" and verb.aspect == "impf"
    assert (verb.person, verb.number) == (
        aux.dependent_reading.person,
        aux.dependent_reading.number,
    )
    assert verb.infinitive in steps[-1].domains[root]
    assert all(a.head == root for a in d.reading.arcs)
    assert any(a.label == "neg" for a in d.reading.arcs) == (" не " in text)
    assert any(a.label == "obj" for a in d.reading.arcs) == ("книгу" in text.lower())


@pytest.mark.parametrize(
    "text",
    [
        "Иван будут читать книгу.",
        "Дети будет играть.",
        "Иван будет прочитать книгу.",
        "Дети будут играли.",
    ],
)
def test_invalid_future(text):
    selector = Select()
    d = Driver(selector).process(text, Turn("s"))[-1].decision
    assert not d.admissible
    assert "modality" not in [slot for slot, _ in selector.calls]


@pytest.mark.parametrize("text", ["Будет дождь.", "Книга будет прочитана."])
def test_other_be(text):
    d = Driver().process(text, Turn("s"))[-1].decision
    assert d.admissible and not any(a.label == "aux" for a in d.reading.arcs)


def test_separate_auxiliaries(memory_session):
    reopen, actors = memory_session
    d, out = run(
        reopen(), actors, "s", "Иван будет читать книгу, а Пётр будет слушать музыку."
    )
    assert out.report and out.report.applied
    assert [(a.head, a.dependent) for a in d.reading.arcs if a.label == "aux"] == [
        (2, 1),
        (8, 7),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Рабочими строится дом.",
        "Завод строится компанией.",
        "Книга читается учениками.",
        "Книга будет читаться учениками.",
    ],
)
def test_passive_choice(text):
    select = Select()
    d = Driver(select).process(text, Turn("p"))[-1].decision
    assert d.admissible
    assert [s for s, _ in select.calls] == ["voice", "role"]
    assert "OBJECT" not in select.calls[1][1]
    assert {"TOOL", "SUBJECT", "MATERIAL"} <= set(select.calls[1][1])
    assert [role for _, role in d.roles] == ["SUBJECT"]
    assert any(a.label == "nsubj:pass" for a in d.reading.arcs)


@pytest.mark.parametrize("text", ["Друзья встречаются.", "Ребёнок моется."])
def test_nonpassive(text):
    select = Select(voice="Non-passive:")
    d = Driver(select).process(text, Turn("s"))[-1].decision
    assert d.admissible and [s for s, _ in select.calls] == ["voice"]
    assert [a.label for a in d.reading.arcs] == ["nsubj"]


def test_no_automatic_inversion():
    assert not Driver().process("Пётр смеётся.", Turn("s"))[-1].decision.probes
    for selection in (Select(voice=None), Select(role=None), None):
        d = Driver(selection).process("Дом строится рабочими.", Turn("s"))[-1].decision
        assert not d.admissible and not d.roles
    d = (
        Driver(Select(role="TOOL"))
        .process("Мост строится краном.", Turn("s"))[-1]
        .decision
    )
    assert d.admissible and d.roles == ((2, "TOOL"),)
    assert not any(a.label == "nsubj" for a in d.reading.arcs)


def test_no_double_agent():
    select = Select()
    d = Driver(select).process("Мост строится бригадой краном.", Turn("s"))[-1].decision
    assert not d.admissible
    assert d.roles == ((2, "SUBJECT"),)
    assert "SUBJECT" not in select.calls[-1][1]
    assert "TOOL" in select.calls[-1][1]


def test_no_agent_for_prepositional_instrumental():
    select = Select()
    d = Driver(select).process("Мост строится над рекой.", Turn("s"))[-1].decision
    assert not d.admissible
    assert select.calls[-1][0] == "role" and "SUBJECT" not in select.calls[-1][1]


def test_short_passive_question(memory_session):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Select()
    _, out = run(driver, actors, "s", "Письмо отправлено Иваном.")
    assert out.report and out.report.applied
    d, out = run(reopen(), actors, "q", "Кем отправлено письмо?")
    assert d.query and [m.answer[0][1] for m in out.matches] == ["Иваном"]
    assert not Driver().process("Кем отправлены письмо?", Turn("x"))[-1].decision.query


def test_tense_and_polarity(memory_session):
    reopen, actors = memory_session
    driver = reopen()
    for i, t in enumerate(
        (
            "Иван читает книгу.",
            "Пётр будет читать книгу.",
            "Брат не будет читать книгу.",
        )
    ):
        _, out = run(driver, actors, str(i), t)
        assert out.report and out.report.applied
    for i, (q, name) in enumerate(
        (("Кто читает книгу?", "Иван"), ("Кто будет читать книгу?", "Пётр"))
    ):
        d, out = run(reopen(), actors, "q" + str(i), q)
        assert d.query and [m.answer[0][1] for m in out.matches] == [name]


def test_lexical_and_passive_answers_are_separate(memory_session):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Select()
    _, out = run(driver, actors, "s", "Дом строится рабочими.")
    assert out.report and out.report.applied
    driver = reopen()
    driver.selector = Select(voice="Non-passive:")
    d, out = run(driver, actors, "q", "Кто строится?")
    assert d.query and not out.matches


def test_incremental_future_supports_equal_cold_rebuild():
    from ah.incremental.compiler import compile_prefix
    from ah.incremental.incremental_solver import IncrementalSolver
    from ah.incremental.morphology import occurrences
    from ah.incremental.prefix_pairs import PrefixPairs

    for text in (
        "Иван будет быстро читать книгу.",
        "Читать книгу будет Иван.",
        "Иван не будет читать книгу.",
    ):
        warm = IncrementalSolver()
        prefix = PrefixPairs()
        tokens = occurrences(text)
        for i, token in enumerate(tokens):
            prefix.append(token)
            cold = PrefixPairs()
            for item in tokens[: i + 1]:
                cold.append(item)
            reused = compile_prefix(prefix, closed=True).solve(warm)
            fresh = compile_prefix(cold, closed=True).solve()
            assert reused.count == fresh.count
            assert reused.supports() == fresh.supports()


def test_voice_rejects_answer_outside_candidates():
    class Bad(Select):
        def select_probe(self, text, probe):
            return "9"

    d = Driver(Bad()).process("Дом строится рабочими.", Turn("bad"))[-1].decision
    assert not d.admissible and not d.roles


def test_analytic_pair_cost_and_invalidation():
    from ah.incremental.compiler import compile_prefix
    from ah.incremental.costs import Costs, Exhausted
    from ah.incremental.morphology import occurrences
    from ah.incremental.prefix_pairs import PrefixPairs

    prefix = PrefixPairs()
    for token in occurrences("Иван будет читать книгу."):
        prefix.append(token)
    with pytest.raises(Exhausted), Costs({"structure": 1}).window(("s", 1, 0)):
        compile_prefix(prefix, closed=True)
    assert compile_prefix(prefix, closed=True).solve().count == 1
    with Costs({"structure": 1}).window(("s", 1, 0)):
        assert compile_prefix(prefix, closed=True).solve().count == 1
    aux = prefix.domains[1]
    prefix.replace_readings(1, ())
    assert not prefix.analytic_pairs
    assert not compile_prefix(prefix, closed=True).solve().exists
    prefix.replace_readings(1, aux)
    assert compile_prefix(prefix, closed=True).solve().count == 1
