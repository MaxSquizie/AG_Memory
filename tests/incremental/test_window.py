from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from ah.config import IgnitionSettings, WorkspaceSettings
from ah.core import AHCore
from ah.core.journal import JournalChannel
from ah.formalizer.run_binding import InterpretationRunBinding
from ah.gui.incremental_window import IncrementalWindow
from ah.ignition import IgnitionEngine
from ah.incremental.admission import IncrementalStore
from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, role, test_release as release_for


def test_window_follows_live_support_and_resolves_only_addressed_report(tmp_path, complete_clause, register_symbols):
    app = QApplication.instance() or QApplication([])
    core = AHCore()
    release = release_for(
        core,
        [
            (key, lemma, "VERB", [role("SUBJECT")], "STATE", meaning)
            for key, lemma, meaning in (("READ", "читать", "Read a text"), ("SLEEP", "спать", "Be asleep"))
        ],
    )
    register_symbols(core, release)
    journal = JournalChannel(tmp_path / "journal")
    store = IncrementalStore(core.store, journal, core)
    binding = InterpretationRunBinding(journal)
    selector = NativeSelector()
    adapter = SimpleNamespace(_store=store, _release=release, _binding=binding, _selector=selector)
    services = SimpleNamespace(
        perception=SimpleNamespace(_formalizer=adapter),
        core=core,
        ignition=IgnitionEngine(core, IgnitionSettings(), WorkspaceSettings(0.02)),
        formalizer_status="TEST_ONLY",
        stop=Mock(),
        context=SimpleNamespace(user_ref=SimpleNamespace(uid="a"), self_ref=SimpleNamespace(uid="b")),
    )
    window = IncrementalWindow(services)
    window.backend.setChecked(True)
    window.input.setPlainText("Иван спит.")
    window.submit()
    (anchor,) = store.ledger.f_visible()
    person = store.ledger.data["nodes"][anchor]["actants"]["SUBJECT"]
    base = tuple(store.ledger.paths())
    for i, text in enumerate(("Иван читает.", "Иван не читает.")):
        step = complete_clause().process(text, Turn(str(i)))[-1]
        _, report = commit_frontier(step, text, store, binding, release, selector, references=((0, person, base),))
        if i == 0:
            (claim,) = report.node_refs
    window.refresh()
    assert window.reports.count() == 1 and claim not in store.ledger.f_visible()
    window.accept.click()
    app.processEvents()
    assert window.reports.count() == 0 and claim in store.ledger.f_visible()
    window.mode.setCurrentIndex(1)
    item = next(
        window.graph.topLevelItem(i)
        for i in range(window.graph.topLevelItemCount())
        if window.graph.topLevelItem(i).toolTip(1) == anchor
    )
    window.graph.setCurrentItem(item.child(0))
    assert window.source.textCursor().selectedText() == "Иван"
    window.close()
