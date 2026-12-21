from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import asdict
from hashlib import sha256

from ah.core.journal import JournalChannel
from ah.formalizer.canonical_ledger import digest
from ah.formalizer.provider_call_log import ProviderCallLog

active_run = ContextVar("input_run", default=None)


class InputRun:
    def __init__(self, driver, turn, text=None, journal=None):
        self.driver = driver
        self.turn = turn
        self.journal = journal or (
            driver.memory.conversation.journal if driver.memory else None
        )
        self.source_key = digest([turn.source, turn.source_revision])
        self.run_id = "input:" + self.source_key
        self.initial_context = None
        self.ordinal = 0
        self.token_starts = []
        self.hash = sha256()
        self.expected = None
        self.templates = driver.templates
        self.calls = ProviderCallLog(self.journal)
        self.lock = None
        if not self.journal:
            return
        if self.templates.journal is not self.journal:
            from .probe_templates import Templates

            self.templates = Templates(self.journal)
        path = self.journal.path
        self.lock = JournalChannel(path.with_name(path.name + ".execution"))
        release = driver.memory.release if driver.memory else None
        if release:
            release.assert_integrity()
        record = dict(
            kind="INPUT_RUN",
            turn=asdict(turn),
            release=release.sha256 if release else None,
            policy=driver.costs.policy,
            window_tokens=driver.costs.window_tokens,
            limits=driver.costs.limits,
            prompt_limit=driver.costs.max_prompt_chars,
        )
        self.expected = sha256(text.encode()).hexdigest() if text is not None else None
        with self.journal.atomic():
            previous = [
                r["payload"]
                for r in self.journal.scan_unprocessed(payload_kinds={"INPUT_RUN"})
                if r["payload"]["source_key"] == self.source_key
            ]
            if previous:
                saved = previous[0]
                self.initial_context = saved["initial_context"]
                self.run_id = saved["run_id"]
                if self.run_id != "input:" + digest(
                    [
                        saved["binding"],
                        saved["text_hash"] or self.source_key,
                        self.initial_context,
                        saved["initial_head"],
                    ]
                ):
                    raise ValueError("INTEGRITY_ERROR: changed run marker")
                if digest(saved["turn"]) != digest(record["turn"]):
                    raise ValueError("Source revision conflict")
                if saved["text_hash"] and saved["text_hash"] != self.expected:
                    raise ValueError("Source revision conflict")
                if saved["binding"] != digest(record):
                    raise ValueError("REPLAY_MISMATCH: input resources or limits")
                if not saved["text_hash"] and self.expected:
                    packets = [
                        row["payload"]
                        for row in self.journal.scan_unprocessed(
                            payload_kinds={"INPUT_END"}
                        )
                        if row["payload"]["source"] == turn.source
                        and row["payload"]["revision"] == turn.source_revision
                    ]
                    if not packets or packets[-1]["text_hash"] != self.expected:
                        raise ValueError("Source revision conflict")
                self.expected = saved["text_hash"] or self.expected
            else:
                if driver.replay_only:
                    raise ValueError("REPLAY_MISMATCH: missing run marker")
                if driver.memory:
                    from ah.formalizer.attention_context import freeze_attention_base

                    self.initial_context = freeze_attention_base(
                        driver.memory.store, driver.memory.ignition
                    )
                head = self.journal.read_global_head()
                binding = digest(record)
                self.run_id = "input:" + digest(
                    [
                        binding,
                        self.expected or self.source_key,
                        self.initial_context,
                        head,
                    ]
                )
                record.update(
                    binding=binding,
                    text_hash=self.expected,
                    source_key=self.source_key,
                    initial_context=self.initial_context,
                    initial_head=head,
                    run_id=self.run_id,
                )
                self.journal.append("resolution_log", record, run_id=self.run_id)

    def record_tokens(self, tokens, base):
        self.token_starts[base:] = [t.start for t in tokens]

    def fragment_context(self, source):
        if not self.journal or not self.driver.memory:
            return None
        from ah.formalizer.attention_context import freeze_attention_base

        with self.journal.atomic():
            contexts = [
                r["payload"]
                for r in self.journal.scan_unprocessed(payload_kinds={"INPUT_CONTEXT"})
                if r["run_id"] == self.run_id
            ]
            for entry in contexts:
                if tuple(entry["source"]) == source:
                    return entry["base"]
            memory = self.driver.memory
            base = (
                freeze_attention_base(memory.store, memory.ignition)
                if contexts
                else self.initial_context
            )
            self.journal.append(
                "resolution_log",
                dict(kind="INPUT_CONTEXT", source=source, base=base),
                run_id=self.run_id,
            )
            return base

    @contextmanager
    def executing(self):
        with self.lock.atomic() if self.lock else nullcontext():
            token = active_run.set(self)
            try:
                yield
            finally:
                active_run.reset(token)

    def wrap(self, reader):
        with self.executing():
            result = next(reader)
        while True:
            chunk, final = yield result
            with self.executing():
                self.hash.update(chunk.encode())
                if final and self.expected and self.hash.hexdigest() != self.expected:
                    raise ValueError("Source revision conflict")
                try:
                    result = reader.send((chunk, final))
                except StopIteration as done:
                    return done.value
