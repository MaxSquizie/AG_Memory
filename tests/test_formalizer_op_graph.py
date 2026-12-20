# -*- coding: utf-8 -*-
"""P2 slice — op→graph materialization (WP0.5 seam / §12/§17).

Proves the new formalizer's commit writes REAL elements into a live AHStore graph, not just journal
rows: admitted lexical units become AbstractSymbols (S), verified by reading them back from the store
after a full vertical commit on a real file; an idempotent re-commit does NOT duplicate them; and a
non-head (rejected) run materializes no version-specific content.
"""

import tempfile
import unittest
from pathlib import Path

from ah.core.journal import JournalChannel
from ah.core.operations import AHCore
from ah.core.store import AHStore

from ah.formalizer.ah_adapter import AHStoreAdapter
from ah.formalizer.commit_stage import commit
from ah.formalizer.state import FormalizationState, TokenEvidence
from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from ah.formalizer.run_binding import InterpretationRunBinding


def _state() -> FormalizationState:
    st = FormalizationState.new("Ворона имеет перья")
    for span in ("Ворона", "имеет", "перья"):
        st.evidence.append(TokenEvidence(span=span))
    return st


class TestOpGraphMaterialization(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.log_path = Path(self._tmp.name) / "journal.jsonl"
        self.core = AHCore(AHStore())
        self.adapter = AHStoreAdapter(self.core.store, JournalChannel(self.log_path), core=self.core)
        self.state = _state()
        self.ops = tuple(StoreOp("ENSURE_LEXICAL_FORMS", {"surface": token.span}, ("F1",))
                         for token in self.state.evidence)

    def publish(self, run_id):
        binding = InterpretationRunBinding(self.adapter._journal)
        assert binding.acquire(run_id, self.state.source_uid, self.state.interpretation_version)
        return commit(self.state, self.adapter, run_id=run_id, plan_ops=self.ops, committed_fragments=("F1",))

    def tearDown(self):
        self._tmp.cleanup()

    def _symbol_count(self, form: str) -> int:
        return len(self.core.store.find_symbols_by_form(form))

    def test_commit_materializes_symbols_into_live_graph(self):
        rep = self.publish("r1")
        self.assertTrue(rep.admitted_at_head)
        self.assertIs(rep.terminal, TerminalOutcome.APPLIED)
        # The admitted lexical units are now REAL symbols in the live store (not just journal rows).
        for form in ("Ворона", "имеет", "перья"):
            self.assertGreaterEqual(self._symbol_count(form), 1, f"expected a live symbol for {form!r}")

    def test_recommit_is_idempotent_and_does_not_duplicate_symbols(self):
        self.publish("r1")
        before = {f: self._symbol_count(f) for f in ("Ворона", "имеет", "перья")}
        second = self.publish("r1")  # same IR + run -> same batch_hash
        self.assertIs(second.terminal, TerminalOutcome.APPLIED)  # run fate unchanged by a no-op re-commit
        after = {f: self._symbol_count(f) for f in ("Ворона", "имеет", "перья")}
        self.assertEqual(before, after, "idempotent re-commit must not duplicate live symbols")

    def test_non_head_run_writes_no_symbols(self):
        from tools.formalizer_v7_test_support import journal_plan
        journal_plan(self.adapter, self.ops, run_id="aaa")
        rep = self.publish("zzz")
        self.assertIs(rep.terminal, TerminalOutcome.PENDING_ADMISSION_ORDER)
        self.assertFalse(rep.admitted_at_head)
        for form in ("Ворона", "имеет", "перья"):
            self.assertEqual(self._symbol_count(form), 0, f"a rejected run must materialize no {form!r}")


if __name__ == "__main__":
    unittest.main()
