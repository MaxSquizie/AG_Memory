from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from ah.core import AHCore
from ah.diagnostics.hidden_valency_diagnostic import _choices_for, _semantic_label
from ah.formalizer.runtime_adapter import FormalizerAdapter
from ah.integration.template_resolver import TemplateResolver
from ah.model import ActantRole


class ArchitectureAlignment1235Tests(unittest.TestCase):
    def test_only_explicit_roles_reach_the_canonical_template_without_selection(self):
        selector = Mock()
        adapter = FormalizerAdapter(selector)
        frame = SimpleNamespace(semantic={}, predicate_token_ref=None, anchor_span="подарил")
        verb = SimpleNamespace(pos="VERB", lemma="подарить", origin="MORPH")
        evidence = SimpleNamespace(span=frame.anchor_span, token_id="v", variants=(verb,))
        state = SimpleNamespace(evidence=(evidence,))
        for roles in (
            (),
            (ActantRole.SUBJECT,),
            (ActantRole.OBJECT, ActantRole.SUBJECT),
            (ActantRole.OBJECT, ActantRole.RECIPIENT, ActantRole.SUBJECT),
        ):
            with self.subTest(roles=roles):
                predicate = adapter._build_predicate(frame, state, "verb", roles)
                if roles:
                    self.assertEqual(predicate.template_candidate.roles, roles)
                    result = TemplateResolver(AHCore()).resolve(predicate, roles)
                    self.assertEqual(result.template.roles, tuple(r for r in ActantRole if r in roles))
                else:
                    self.assertIsNone(predicate.template_candidate)
                self.assertEqual(selector.mock_calls, [])

    def test_diagnostic_choices_are_role_specific_and_closed(self):
        self.assertEqual(
            _choices_for(ActantRole.RECIPIENT),
            ("HAS_RECIPIENT_SLOT", "NO_RECIPIENT_SLOT"),
        )
        self.assertEqual(
            _choices_for(ActantRole.SOURCE),
            ("HAS_SOURCE_SLOT", "NO_SOURCE_SLOT"),
        )
        with self.assertRaises(ValueError):
            _choices_for(ActantRole.OBJECT)

    def test_diagnostic_semantic_label_is_exact_or_recovers_only_orphan_think_close(self):
        choices = ("HAS_RECIPIENT_SLOT", "NO_RECIPIENT_SLOT")
        self.assertEqual(_semantic_label("HAS_RECIPIENT_SLOT", choices), ("HAS_RECIPIENT_SLOT", "EXACT"))
        self.assertEqual(
            _semantic_label("NO_RECIPIENT_SLOT\n</think>", choices),
            ("NO_RECIPIENT_SLOT", "RECOVERED_ORPHAN_THINK_CLOSE"),
        )

    def test_diagnostic_semantic_label_rejects_explanations_and_unknowns(self):
        choices = ("HAS_SOURCE_SLOT", "NO_SOURCE_SLOT")
        self.assertEqual(_semantic_label("because it receives it", choices), (None, "MALFORMED"))
        self.assertEqual(_semantic_label("RECEIVER", choices), (None, "MALFORMED"))


if __name__ == "__main__":
    unittest.main()
