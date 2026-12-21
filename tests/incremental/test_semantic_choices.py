import pytest
from ah.incremental.semantic_choices import CONTRACTS, resolve
from ah.incremental.driver import Driver, Turn


@pytest.mark.parametrize("family", tuple(CONTRACTS))
def test_contract_invariance(family):
    class Select:
        def select_probe(self, text, probe):
            return str(probe.options.index("B") + 1)

    def run(text, items, selector):
        return resolve(family, selector, "s", (0, len(text)), text, items, ("test",))

    options = (("u", "A"), ("v", "B"))
    for text in ("Ветер стих", "Лаборатория открылась", "Ω"):
        for order in (options, options[::-1]):
            selected = run(text, order, Select())
            assert selected.candidate == "v" and selected.status in {
                "HYPOTHESIS",
                "CANDIDATE",
            }
            assert run(text, order, None).candidate is None
            assert run(text, (), Select()).candidate is None


@pytest.mark.parametrize(
    "text",
    [
        "Иван читает",
        "Врач работает",
        "Иван сказал, что Анна работает",
        "Все студенты читают книгу",
        "Поскольку дверь открылась, Иван вошёл",
        "Шёл дождь, так что я промок",
    ],
)
def test_no_probe(text):
    d = Driver().process(text, Turn("t"))[-1].decision
    assert d.admissible and not d.probes
    if text.startswith("Все"):
        assert d.scope.binder == 0


@pytest.mark.parametrize("family", tuple(CONTRACTS))
def test_no_guess_and_rejection(family):
    class Select:
        def select_probe(self, text, probe):
            return self.answer

    s = Select()
    for answer, status in [("0", "REJECTED"), ("?", "UNRESOLVED"), ("3", "PROTOCOL_ERROR"), ("1 extra", "PROTOCOL_ERROR")]:
        s.answer = answer
        choice = resolve(
            family, s, "s", (2, 4), "тест", (("x", "A"), ("y", "B")), ("frame",)
        )
        assert not choice.candidate and choice.status == status
    with pytest.raises(ValueError):
        resolve(family, s, "s", (0, 4), "тест", (("x", "A"), ("x", "B")), ("frame",))


@pytest.mark.parametrize(
    "text", ["Иван, Олег и Антон пришли", "Иван и Пётр и Антон пришли"]
)
def test_series_has_every_member(text):
    class Select:
        def select_probe(self, text, probe):
            assert probe.slot == "group"
            return "1"

    result = Driver(Select()).process(text, Turn("s"))[-1].decision
    assert result.admissible
    assert len([a for a in result.reading.arcs if a.label == "conj"]) == 2


def test_reimport_preserves_only_matching_annotations(tmp_path):
    from scripts.import_russian_clause_connectives import write_entries

    output = tmp_path / "grammar.tsv"
    output.write_text("x\tadvcl\t*\tcause\ny\tadvcl\t*\tresult\n", encoding="utf-8")
    rows = [("x", "advcl", "*"), ("x", "ccomp", "z")]
    for _ in range(2):
        write_entries(output, rows)
        assert output.read_text(encoding="utf-8") == "x\tadvcl\t*\tcause\nx\tccomp\tz\n"
