import pytest
import test_session
from test_parallel import Pick

from ah.incremental.centres import select_centre
from ah.incremental.compiler import Anchor, Compiled
from ah.incremental.constraints import TableFactor
from ah.incremental.driver import Turn
from ah.incremental.morphology import occurrences, original_readings
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.probes import restrict

memory_session = test_session.session


@pytest.mark.parametrize("target", [None, (0, 0), (0, 1), (1, 0), (1, 1)])
def test_correlated_models(target):
    prefix = PrefixPairs()
    tokens = occurrences("дома дома")
    for t in tokens:
        prefix.append(t)
    forms = original_readings(tokens[0])
    pair = tuple(next(f for f in forms if f.pos == pos) for pos in ("NOUN", "ADVB"))
    keys = (("morph", 0), ("morph", 1))
    domains = {k: pair for k in keys}
    domains.update({("head", i): (Anchor.ROOT,) for i in range(2)})
    rows = []
    for parity in (0, 1):
        table = TableFactor(keys, [(pair[i], pair[i ^ parity]) for i in (0, 1)])
        c = Compiled(domains, (table,), prefix.versions, ())
        rows.append((parity, c, c.solve()))
    asked = []

    def narrow(ts, c, r):
        if ("centre", 0) in c.domains:
            return r
        (k,) = c.domains
        asked.append(k)
        if target is None:
            return r
        return restrict(c, k, (pair[target[k[1]]],)).solve()

    selected = select_centre(prefix, rows, narrow)
    if target is None:
        assert selected is None and len(asked) == 1
        return
    parity, _, r = selected
    assert parity == target[0] ^ target[1]
    assert r.count == 1
    assert all(r.supports()[k] == {pair[target[i]]} for i, k in enumerate(keys))


def run(session, text, **choices):
    reopen, actors = session
    driver = reopen()
    driver.selector = Pick(choices)
    d = driver.process(text + ".", Turn("s", *actors, function="ASSERTION"))[
        -1
    ].decision
    report = driver.memory.outcomes[d.source].report
    ledger = reopen().memory.store.ledger
    facts = [ledger.data["nodes"][u] for u in ledger.f_visible() if u.startswith("N:")]
    return d, bool(report and report.applied), ledger, facts


@pytest.mark.parametrize(
    "text,verb,role",
    [
        ("Дом, который построил отец, стоит у реки", "построил", "OBJECT"),
        ("Пётр видел дом, в котором жил Иван", "жил", "LOCATION"),
        ("Иван увидел мальчика, который пришёл", "пришёл", "SUBJECT"),
        ("Книга, которую прочитал Иван, исчезла", "прочитал", "OBJECT"),
    ],
)
def test_relative_binding(memory_session, text, verb, role):
    d, applied, ledger, facts = run(
        memory_session, text, morphology="2", role="6", relation="1"
    )
    assert d.admissible and applied
    (parent,) = facts
    (link,) = [v for v in ledger.data["usage_links"].values() if v["kind"] == "NOMINAL"]
    assert link["node_ref"] in ledger.s_accessible() - set(ledger.f_visible())
    child = ledger.data["nodes"][link["node_ref"]]
    assert child["lexical_surface"] == verb
    assert link["host_role"] == role
    assert child["actants"][role] == link["host_ref"]
    assert link["host_ref"] in parent["actants"].values()


@pytest.mark.parametrize(
    "text,answers,admissible,applied,visible",
    [
        ("Дом, которую прочитал Иван, исчез", {}, False, False, []),
        (
            "Когда стемнело, дети вернулись",
            dict(temporal="2", subject="2"),
            True,
            True,
            [],
        ),
        ("Будет дождь — останемся дома", dict(clause="5"), True, False, []),
        ("Будет дождь — дети останутся дома", {}, False, False, []),
        ("Будет дождь — дети останутся дома", dict(clause="5"), True, True, []),
        ("Если дождь закончится, дети выйдут и птицы запоют", {}, False, False, []),
        (
            "Если дождь закончится, дети выйдут и птицы запоют",
            dict(scope="1"),
            True,
            True,
            [],
        ),
        (
            "Если дождь закончится, дети выйдут и птицы запоют",
            dict(scope="2"),
            True,
            True,
            ["запоют"],
        ),
        (
            "Если дождь закончится, дети выйдут и птицы запоют и тучи рассеются",
            dict(scope="2"),
            True,
            True,
            ["рассеются"],
        ),
    ],
)
def test_boundary_visibility(
    memory_session, text, answers, admissible, applied, visible
):
    d, written, _, facts = run(memory_session, text, **answers)
    assert (d.admissible, written) == (admissible, applied)
    assert [n["lexical_surface"] for n in facts] == visible


@pytest.mark.parametrize(
    "text",
    [
        "Дом, которого построил отец, исчез",
        "Мальчик, который встретил Иван, ушёл",
    ],
)
def test_accusative_animacy_conflict(memory_session, text):
    d, written, _, facts = run(memory_session, text)
    assert [p.slot for p in d.probes] == ["reference"]
    assert not d.admissible and not written and not facts


def test_collective_reference_confirmation(memory_session):
    d, written, _, facts = run(
        memory_session,
        "Народ, которого защищал солдат, победил",
        relation="1",
        reference="1",
    )
    assert d.probes[-1].slot == "reference"
    assert d.admissible and written and len(facts) == 1
