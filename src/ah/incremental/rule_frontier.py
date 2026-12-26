from dataclasses import dataclass

from ah.formalizer.pipeline import MorphProvider
from ah.formalizer.state import FormalizationState, MorphVariant, TokenEvidence
from ah.formalizer.syntax_rules import enumerate_matches, SearchLimit
from .expectations import Expectation
from .prefix_pairs import PrefixPairs


@dataclass(frozen=True)
class RuleResult:
    matches: tuple = ()
    pending: tuple = ()


def variant(form):
    case = MorphProvider._CASE_MAP.get(form.case)
    return MorphVariant(
        form.lemma,
        form.pos,
        frozenset([case]) if case else frozenset(),
        form.number,
        form.gender,
        form.person,
        form.tense,
        form.mood,
        form.grammemes,
    )


class RulePrefix(PrefixPairs):
    def __init__(self, release):
        super().__init__()
        self.release = release
        self._checked = None
        self._selected_key = None
        self._rules = RuleResult()
        self.state = FormalizationState.new("")
        self.state.observation["syntax_budget_scope"] = "SOURCE_WINDOW_V1"

    @property
    def rules(self):
        if self.versions == self._checked:
            return self._rules
        self._rules = self.evaluate(self.domains)
        self._checked = self.versions
        return self._rules

    def selected_rules(self, selected):
        from .analytic import Future

        if not any(isinstance(f, Future) for f in selected) and all(
            len(domain) == 1 for domain in self.domains
        ):
            return self.rules
        if not all(
            (form.infinitive if isinstance(form, Future) else form) in domain
            for form, domain in zip(selected, self.domains, strict=True)
        ):
            return self.rules
        key = (self.versions, tuple(selected))
        if self._selected_key != key:
            self._selected_result = self.evaluate(tuple((form,) for form in selected))
            self._selected_key = key
        return self._selected_result

    def evaluate(self, domains):
        state = self.state
        state.syntax_trace.clear()
        state.evidence = []
        cursor = self.tokens[0].start if self.tokens else 0
        start = cursor
        parts = []
        for token, domain in zip(self.tokens, domains, strict=True):
            parts.extend((" " * (token.start - cursor), token.surface))
            cursor = token.end
            state.evidence.append(
                TokenEvidence(
                    token.surface,
                    f"tok:{token.start}:{token.end}",
                    token.start - start,
                    token.end - start,
                    variants=tuple(map(variant, domain)),
                )
            )
        state.text = "".join(parts)
        release = self.release
        policy = release.entries("ProposalPolicy")[0]
        indices = {token.token_id: n for n, token in enumerate(state.evidence)}
        found = []
        try:
            for stage in ("SRL", "T2"):
                for match in enumerate_matches(
                    state, release.entries("SyntaxRules"), stage, policy, release
                ):
                    found.append(
                        (
                            match.rule["rule_id"],
                            tuple(
                                sorted(
                                    (k, i, v) for k, (i, v) in match.assignment.items()
                                )
                            ),
                        )
                    )
        except SearchLimit:
            return RuleResult(
                (),
                (Expectation(0, "SyntaxRules", release.sha256, "COMPUTATION_LIMIT"),),
            )
        pending = set()
        for event in state.syntax_trace:
            if event["event"] != "RULE_PENDING":
                continue
            refs = event.get("tokens") or [event.get("token_ref")]
            for ref in refs:
                pending.add(
                    Expectation(
                        indices.get(ref, event["window"][0]),
                        event["rule_id"],
                        release.sha256,
                        event["retry_on"],
                        direction="LOCAL",
                        blocks_frontier=False,
                    )
                )
        return RuleResult(
            tuple(found),
            tuple(sorted(pending, key=lambda e: (e.token, e.rule, e.closes_on))),
        )
