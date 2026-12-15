import pytest

from ah.incremental.driver import Driver


class CompleteArgument:
    def select_options(self, text, question, options):
        assert options == ("Complete without an explicit object", "Missing required object")
        return "1"


@pytest.fixture
def complete_clause():
    return lambda: Driver(CompleteArgument())


@pytest.fixture
def register_symbols():
    def register(core, release):
        for sense in release.entries("R-S"):
            template = next(m for m in release.entries("TemplateMap") if m["sense_id"] == sense["sense_id"])
            core.add_symbol_form(core.store.get_template(template["template_ref"]).predicate.uid, sense["lemma"])

    return register
