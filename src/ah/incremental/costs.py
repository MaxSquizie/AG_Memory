from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass, asdict

current = ContextVar("work_window", default=None)
KINDS = frozenset({"proof", "structure", "features", "solver", "calls", "tokens"})


@dataclass(frozen=True)
class Charge:
    source: tuple
    kind: str
    before: int
    debit: int
    remaining: int | None
    requested: int
    estimated: bool
    stopped: bool


class Exhausted(RuntimeError):
    def __init__(self, receipt):
        self.receipt = receipt
        super().__init__("COMPUTATION_LIMIT: " + receipt.kind)


class Costs:
    def __init__(self, limits=None, max_prompt_chars=8192):
        self.policy = "SOURCE_WINDOW_V2"
        self.window_tokens = None
        self.limits = dict(limits or {})
        if self.limits.keys() - KINDS or any(
            type(n) is not int or n < 0 for n in self.limits.values()
        ):
            raise ValueError("Invalid budget")
        if type(max_prompt_chars) is not int or max_prompt_chars <= 0:
            raise ValueError("Invalid prompt limit")
        self.max_prompt_chars = max_prompt_chars
        self.used = {}
        self.stops = []
        self.last = {}
        self.estimated = set()

    @classmethod
    def from_release(cls, release):
        policy = release.entries("ProposalPolicy")[0].get("probe_budget")
        if not policy:
            return cls()
        costs = cls(
            {"calls": policy["calls_per_window"], "tokens": policy["tokens_per_window"]}
        )
        costs.policy = policy["version"]
        costs.window_tokens = policy["window_tokens"]
        return costs

    def checkpoint(self, turn, anchor=None):
        def included(source):
            return source[:2] == (turn.source, turn.source_revision) and (
                anchor is None or source[2] == anchor or source[2] == "tokens"
            )

        return {
            "used": [
                [source, kind, value, (source, kind) in self.estimated]
                for (source, kind), value in self.used.items()
                if included(source)
            ],
            "stops": [asdict(stop) for stop in self.stops if included(stop.source)],
        }

    def restore(self, record):
        for source, kind, value, estimated in record.get("used", ()):
            key = tuple(source), kind
            self.used[key] = value
            if estimated:
                self.estimated.add(key)
        for data in record.get("stops", ()):
            stop = Charge(**{**data, "source": tuple(data["source"])})
            if stop not in self.stops:
                self.stops.append(stop)
            self.last[stop.source, stop.kind] = stop

    @contextmanager
    def window(self, source):
        token = current.set((self, tuple(source)))
        try:
            yield
        finally:
            current.reset(token)

    def spend(
        self, source, kind, amount=1, *, estimated=False, consumed=False, check=False
    ):
        if type(amount) is not int or amount < 0 or kind not in KINDS | {"prompt"}:
            raise ValueError("Invalid debit")
        key = source, kind
        before = 0 if kind == "prompt" else self.used.get(key, 0)
        limit = self.max_prompt_chars if kind == "prompt" else self.limits.get(kind, 0)
        stop = bool(limit and before + amount > limit)
        debit = 0 if check or stop and not consumed else amount
        if not check:
            self.used[key] = before + debit
            if estimated:
                self.estimated.add(key)
        if stop or kind in {"calls", "tokens", "prompt"}:
            receipt = Charge(
                source,
                kind,
                before,
                debit,
                max(0, limit - before - debit) if limit else None,
                amount,
                estimated,
                stop,
            )
            self.last[key] = receipt
            if stop:
                self.stops.append(receipt)
                raise Exhausted(receipt)


def charge(kind, amount=1, **options):
    active = current.get()
    if active:
        meter, source = active
        meter.spend(source, kind, amount, **options)
