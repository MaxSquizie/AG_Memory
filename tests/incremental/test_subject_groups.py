from itertools import product
import pytest
import test_session
from test_parallel import Pick

from ah.incremental.centres import prepositional_links
from ah.incremental.driver import Driver, Turn
from ah.incremental.morphology import occurrences
from ah.incremental.nominal_projection import open_groups
from ah.incremental.prefix_pairs import PrefixPairs

memory_session = test_session.session


class GroupChoice(Pick):
    def select_probe(self, text, p):
        if p.slot == "morphology":
            return next(
                (
                    str(i)
                    for i, v in enumerate(p.options, 1)
                    if "part_of_speech=ADJS" in v
                ),
                "?",
            )
        return super().select_probe(text, p)


@pytest.mark.parametrize(
    "text,head,subject,inner_case",
    [
        ("Олег и Пётр рады", 3, 0, "nomn"),
        ("Два брата — врачи", 3, 1, "gent"),
        ("Большинство студентов пришли", 2, 0, "nomn"),
        ("Пришли большинство студентов", 0, 1, "nomn"),
        ("Две сестры готовы", 2, 1, "gent"),
        ("Часть рабочих ушли", 2, 0, "nomn"),
    ],
)
def test_group_link_before_boundary(text, head, subject, inner_case):
    steps = Driver(GroupChoice({"group": "1"})).process(text + ".", Turn("s"))
    prefix = steps[-2]
    d = prefix.decision
    assert d.complete and not d.admissible and not d.probes
    assert any(
        e.rule == "group_predication" and e.blocks_frontier for e in d.expectations
    )
    assert any(
        (a.head, a.label, a.dependent) == (head, "nsubj", subject) for a in prefix.arcs
    )
    final = steps[-1].decision
    assert final.admissible
    assert final.reading.morphology[subject].case == inner_case
    assert final.reading.morphology[subject].number == "sing"
    assert final.reading.morphology[head].number == "plur"
    assert any(
        (a.head, a.label, a.dependent) == (head, "nsubj", subject)
        for a in final.reading.arcs
    )


@pytest.mark.parametrize(
    "text,choice,facts",
    [
        ("Олег и Пётр рады", "1", {("рады", "SUBJECT", "Олег и Пётр")}),
        (
            "Олег и Пётр рады",
            "2",
            {("рад", "SUBJECT", "Олег"), ("рад", "SUBJECT", "Пётр")},
        ),
        (
            "Олег и Мария готовы",
            "2",
            {("готов", "SUBJECT", "Олег"), ("готова", "SUBJECT", "Мария")},
        ),
        (
            "Олег и Мария приглашены",
            "2",
            {("приглашён", "OBJECT", "Олег"), ("приглашена", "OBJECT", "Мария")},
        ),
        ("Два брата — врачи", "1", {("врачи", "SUBJECT", "Два брата")}),
        (
            "Большинство студентов пришли",
            "1",
            {("пришли", "SUBJECT", "Большинство студентов")},
        ),
        (
            "Большинство студентов пришло",
            "1",
            {("пришло", "SUBJECT", "Большинство студентов")},
        ),
    ],
)
def test_group_memory(memory_session, text, choice, facts):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = GroupChoice({"group": choice})
    d = driver.process(text + ".", Turn("s", *actors, function="ASSERTION"))[
        -1
    ].decision
    assert d.admissible
    assert driver.memory.outcomes[d.source].report.applied
    store = reopen().memory.store
    nodes = [
        store.ledger.data["nodes"][k]
        for k in store.ledger.f_visible()
        if k.startswith("N:")
    ]
    assert len(nodes) == len(facts)
    assert {
        (
            n["lexical_surface"],
            r,
            store._store.get_element_any_domain(v).properties["name"].value,
        )
        for n in nodes
        for r, v in n["actants"].items()
    } == facts


def test_ambiguous_morphology_does_not_assert_group():
    d = Driver(Pick({})).process("Олег и Пётр рады.", Turn("s"))[-1].decision
    assert not d.admissible
    assert d.probes[0].slot == "morphology"
    assert len(d.probes[0].options) == 2


@pytest.mark.parametrize(
    "text",
    [
        "Книга студентов пришли",
        "Большинство студента пришли",
        "Два брата — врачами",
        "Олег и Пётр готова",
    ],
)
def test_group_does_not_license_bad_agreement(text):
    p = PrefixPairs()
    for w in occurrences(text):
        p.append(w)
    open_groups(p)
    assert not p.group_links


def test_extension_and_invalidation():
    p = PrefixPairs()
    tokens = occurrences("Большинство студентов пришли вчера")
    for w in tokens[:-1]:
        p.append(w)
    assert open_groups(p)
    previous = next(iter(p.group_prefixes.values()))[1]
    p.append(tokens[-1])
    assert not p.group_links
    open_groups(p)
    assert any(local is previous for _, local in p.group_prefixes.values())
    original = p.domains[1]
    p.replace_readings(1, tuple(f for f in original if f.case != "gent"))
    assert not p.group_prefixes and not p.group_links
    assert not open_groups(p)
    p.replace_readings(1, original)
    open_groups(p)
    fresh = PrefixPairs()
    for w in tokens:
        fresh.append(w)
    open_groups(fresh)
    assert fresh.group_links == p.group_links and p.group_links


def test_incremental_links_match_fresh_prefix_after_edits():
    def inspect(p):
        return open_groups(p), frozenset(p.group_links), tuple(prepositional_links(p))

    def fresh(p):
        q = PrefixPairs()
        for w, d in zip(p.tokens, p.domains):
            q.append(w, d)
        return inspect(q)

    for noun, pred in product(
        [
            "Два брата",
            "Три сестры",
            "Большинство студентов",
            "Часть рабочих",
            "Анна и Иван",
            "Рабочие и инженеры",
            "Крыша из жести",
            "Дом на холме",
        ],
        [
            "готовы",
            "уехали вчера",
            "в саду",
            "были приглашены",
            "— врачи",
            "вышли из дома",
        ],
    ):
        p = PrefixPairs()
        for w in occurrences(noun + " " + pred):
            p.append(w)
            a = inspect(p)
            assert a == fresh(p), (noun, pred, w)
        for i, domain in enumerate(p.domains):
            if len(domain) < 2:
                continue
            p.replace_readings(i, domain[1:])
            assert inspect(p) == fresh(p), (noun, pred, i)
            p.replace_readings(i, domain)
            assert inspect(p) == a, (noun, pred, i, "restore")
