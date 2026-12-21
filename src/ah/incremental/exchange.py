import json
from time import monotonic
from contextvars import ContextVar

from ah.formalizer.canonical_ledger import digest
from .costs import charge
from .execution import active_run

position = ContextVar("probe_position", default=None)


class Exchange:
    def __init__(self, probe, candidate_ids=()):
        self.run = active_run.get()
        self.index = 0
        self.site = [
            probe.source,
            probe.span,
            probe.slot,
            probe.context,
            probe.version,
            probe.grounds,
            probe.options,
        ]
        if candidate_ids:
            self.site.append(tuple(candidate_ids))
        self.records = []
        if self.run:
            self.run.ordinal += 1
            self.ordinal = self.run.ordinal
            self.records = self.run.calls.attempts(self.run.run_id, self.ordinal)

    def send(self, body, model, parameters, invoke):
        if self.run and self.run.driver.costs.window_tokens:
            from bisect import bisect_right

            anchor = max(0, bisect_right(self.run.token_starts, self.site[1][0]) - 1)
            costs = self.run.driver.costs
            turn = self.run.turn
            with costs.window(
                (
                    turn.source,
                    turn.source_revision,
                    "tokens",
                    anchor // costs.window_tokens,
                )
            ):
                return self._send(body, model, parameters, invoke)
        return self._send(body, model, parameters, invoke)

    def _send(self, body, model, parameters, invoke):
        prompt = json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if self.run:
            costs = self.run.driver.costs
            parameters = {
                **parameters,
                "policy": costs.policy,
                "window_tokens": costs.window_tokens,
                "limits": costs.limits,
                "max_prompt_chars": costs.max_prompt_chars,
            }
        request = dict(body) if isinstance(body, dict) else body
        if isinstance(request, dict) and "messages" in request:
            request.pop("response_format", None)
            request["messages"] = request["messages"][1:]
        identity = digest([self.site, request, model, parameters])
        size = len(body) if isinstance(body, str) else len(prompt)
        estimate = (size + 3) // 4
        charge("prompt", size)
        log = self.run.calls if self.run else None
        while self.index < len(self.records):
            saved = self.records[self.index]
            self.index += 1
            if (
                saved["request_digest"] != identity
                or saved["prompt"] != prompt
                or saved["model_key"] != model
                or saved["params_hash"] != digest(parameters)
            ):
                raise ValueError("REPLAY_MISMATCH")
            if saved["state"] == "RECEIVED":
                response = saved["raw_response"]
                if digest(response) != saved["response_digest"]:
                    raise ValueError("INTEGRITY_ERROR: provider response")
                self.account(response, estimate)
                return response
            self.account(None, estimate)
            if saved["state"] == "FAILED" and saved["error"] in ("400", "422"):
                raise SchemaRejected()
        if self.run and self.run.driver.replay_only:
            raise ValueError("REPLAY_MISMATCH: missing response")
        charge("tokens", estimate, check=True, estimated=True)
        charge("calls")
        if log:
            key = log.begin(
                "probe",
                identity,
                run_id=self.run.run_id,
                ordinal=self.ordinal,
                model_key=model,
                params_hash=digest(parameters),
                prompt=prompt,
                selection_audit={"site": self.site, "parameters": parameters},
            )
        started = monotonic()
        try:
            result = invoke()
        except Exception as exc:
            code = getattr(exc.__cause__, "code", None)
            if log:
                log.failed(key, str(code or type(exc).__name__))
            charge("tokens", estimate, estimated=True, consumed=True)
            raise
        if log:
            log.received(
                key,
                digest(result),
                raw_response=result,
                response_time_ms=round((monotonic() - started) * 1000),
            )
        self.tokens(result, estimate)
        return result

    @staticmethod
    def tokens(result, estimate):
        usage = result.get("usage") if isinstance(result, dict) else None
        count = usage.get("total_tokens") if isinstance(usage, dict) else None
        measured = type(count) is int and count >= 0
        charge(
            "tokens",
            count if measured else estimate,
            estimated=not measured,
            consumed=True,
        )

    def account(self, result, estimate):
        charge("tokens", estimate, check=True, estimated=True)
        charge("calls")
        self.tokens(result, estimate)


class SchemaRejected(Exception):
    pass
