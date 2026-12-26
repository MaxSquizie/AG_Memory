from ah.incremental.costs import Costs
from ah.incremental.driver import Driver, Turn


class Abstain:
    def select_probe(self, text, probe):
        return "?"


def run(text):
    return Driver(Abstain()).process(text, Turn("s"))


def test_reopen_earlier_verb_and_recheck_after_noun():
    steps = run("Он чтает новую книгу.")
    verb, adjective, noun, terminal = steps[1:]
    assert verb.decision.complete and not verb.review
    assert not adjective.review.alternatives
    assert noun.review.visited == (2, 1, 0)
    assert (3, "amod", 2) in noun.review.links
    ((index, forms),) = noun.review.alternatives
    assert index == 1 and {f.correction for f in forms} == {"читает", "чает"}
    assert noun.domains[1] == verb.domains[1]
    assert not noun.decision.probes and not noun.decision.admissible
    assert terminal.review is noun.review
    assert set(terminal.domains[1]) == set(verb.domains[1]) | set(forms)
    assert terminal.decision.probes[0].slot == "spelling"
    assert not terminal.decision.admissible


def test_retry_does_not_invent_a_relation_or_touch_the_original():
    steps = run("Она взяла краснуу книгу.")
    current = steps[-2]
    assert current.review.visited[0] == 2
    assert {
        f.correction for i, forms in current.review.alternatives for f in forms
    } == {"красную"}
    assert steps[-1].decision.probes[0].options == ("красную",)
    assert not any(
        f.correction for s in steps[:-1] for domain in s.domains for f in domain
    )
    assert not run("Комната был светлой.")[-1].decision.admissible


def test_open_reference_is_scoped_and_never_resolves_by_itself():
    driver = Driver()
    driver.process("Иван пришёл.", Turn("first"))
    matched = driver.process("Вчера он.", Turn("second"))[-2]
    assert matched.review.context and not matched.review.visited
    assert not matched.decision.admissible
    other = driver.process("Вчера он.", Turn("third", scope="another"))[-2]
    assert not other.review.context and other.review.visited == (0,)
    incompatible = driver.process("Вчера она.", Turn("fourth"))[-2]
    assert not incompatible.review.context and incompatible.review.visited == (0,)
    assert (
        run("Она взяла книгу. Он чтает книгу.")[-1].decision.probes[0].slot
        == "spelling"
    )


def test_suffix_reconsidered_without_spelling_or_global_commit():
    steps = run("Я увидел очень большую книгу.")
    partial = steps[-3]
    assert (3, "advmod", 2) in partial.review.links
    assert not partial.review.alternatives and not partial.decision.admissible
    assert steps[-2].review is None
    assert run("Он быстро читает книгу.")[-2].review is None


def test_budget_interruption_is_not_proof():
    driver = Driver(Abstain(), costs=Costs({"features": 1}))
    step = driver.process("Он чтает книгу.", Turn("limited"))[-1]
    assert not step.decision.admissible
    assert step.decision.issues[0].code == "COMPUTATION_LIMIT"


def test_known_form_is_reopened_before_any_spelling_probe():
    first, verb, preposition, noun, terminal = run("Пила лежала на столе.")
    assert verb.review.reopened == (0,)
    assert verb.review.links == ((1, "nsubj", 0),)
    assert noun.review.reopened == (2,)
    assert (3, "case", 2) in noun.review.links
    assert first.domains[0] == verb.domains[0]
    assert preposition.domains[2] == noun.domains[2]
    assert not any(s.decision.probes for s in (first, verb, preposition, noun))
    assert terminal.decision.reading.morphology[0].pos == "NOUN"


def test_joint_repair_retains_only_supported_candidates_and_rechecks():
    class Select:
        def select_probe(self, text, probe):
            assert probe.slot == "spelling"
            return str(
                next(
                    i
                    for i, value in enumerate(probe.options, 1)
                    if value.startswith(("читает", "красную"))
                )
            )

    text = "Он чтает краснуу книгу."
    steps = Driver(Select()).process(text, Turn("joint"))
    before, noun, final = steps[-3:]
    assert len(before.review.alternatives) == 2
    assert {
        i: {v.correction for v in forms} for i, forms in noun.review.alternatives
    } == {1: {"чает", "читает"}, 2: {"красную"}}
    assert all(not s.decision.probes for s in steps[:-1])
    assert final.decision.admissible
    assert [f.correction for f in final.decision.reading.morphology] == [
        None,
        "читает",
        "красную",
        None,
    ]
    assert not run(text)[-1].decision.admissible


def test_prefix_extension_does_not_rebuild_previous_edit_pairs():
    driver = Driver(
        Abstain(),
        costs=Costs(dict.fromkeys(("features", "solver", "structure"), 30000)),
    )
    text = "Лучшая нападающая: Манон Флир (``Скаволини&#39;&#39;)"
    steps = driver.process(text, Turn("names"))
    assert not driver.costs.stops
    assert not steps[-1].decision.admissible
