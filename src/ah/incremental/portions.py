from dataclasses import asdict, replace
from hashlib import sha256
from threading import RLock

from ah.formalizer.canonical_ledger import digest


class PortionStream:
    def __init__(self, driver, turn, *, revision=None, journal=None):
        self.turn = (
            turn if revision is None else replace(turn, source_revision=revision)
        )
        self.revision = self.turn.source_revision
        self.journal = (
            journal
            if journal is not None
            else (driver.memory.conversation.journal if driver.memory else None)
        )
        from .execution import InputRun
        self.run = InputRun(driver, self.turn, journal=self.journal)
        self.last_packet = 0
        self.expected = 0
        self.pending = {}
        self.received = {}
        self.result = None
        self.closed = False
        self.failed = False
        self.lock = RLock()
        self.turn_key = digest(asdict(self.turn))
        checkpoints = []
        if driver.memory:
            checkpoints = [
                r["payload"]
                for r in driver.memory.conversation.journal.scan_unprocessed(
                    payload_kinds={"INPUT_FRONTIER"}
                )
                if digest(r["payload"]["turn"]) == self.turn_key
            ]
        self.reader = self.run.wrap(driver._reader(self.turn, checkpoints))
        next(self.reader)
        if self.journal is not None:
            rows = self.journal.scan_unprocessed(
                payload_kinds={"INPUT_PORTION", "INPUT_END"}
            )
            for row in rows:
                packet = row["payload"]
                if (
                    packet["source"] != self.turn.source
                    or packet["revision"] != self.revision
                ):
                    continue
                self.last_packet = row["seq"]
                if packet["turn_key"] != self.turn_key:
                    raise ValueError("Source revision conflict")
                if packet["kind"] == "INPUT_END":
                    if packet.get("text_hash", self.run.hash.hexdigest()) != self.run.hash.hexdigest():
                        raise ValueError("Source revision conflict")
                    self._finish(packet["count"])
                else:
                    if packet.get("content_hash", sha256(packet["content"].encode()).hexdigest()) != sha256(packet["content"].encode()).hexdigest():
                        raise ValueError("Portion content mismatch")
                    self._accept(packet["ordinal"], packet["content"], persist=False)

    def _record(self, kind, **fields):
        if self.journal is None:
            return
        with self.journal.atomic():
            rows = self.journal.scan_unprocessed(
                self.last_packet, payload_kinds={"INPUT_PORTION", "INPUT_END"}
            )
            for row in rows:
                packet = row["payload"]
                if (
                    packet["source"] == self.turn.source
                    and packet["revision"] == self.revision
                ):
                    self.failed = True
                    raise ValueError("Stream advanced elsewhere. Reopen stream")
            self.last_packet = self.journal.append(
                "resolution_log",
                dict(
                    kind=kind,
                    source=self.turn.source,
                    revision=self.revision,
                    turn_key=self.turn_key,
                    **fields,
                ),
                run_id=self.turn.source,
            )

    def feed(self, ordinal, content, revision=None):
        with self.lock:
            if revision is not None and (
                type(revision) is not int or revision != self.revision
            ):
                raise ValueError("Revision mismatch")
            return self._accept(ordinal, content, persist=True)

    def _accept(self, ordinal, content, *, persist):
        if type(ordinal) is not int or ordinal < 0 or not isinstance(content, str):
            raise ValueError("Invalid portion")
        if self.failed:
            raise ValueError("Reopen stream")
        fingerprint = sha256(content.encode("utf-8")).digest()
        if ordinal in self.received:
            if self.received[ordinal] != fingerprint:
                raise ValueError("Portion content mismatch")
            return ()
        if self.closed:
            raise ValueError("Input closed")
        if persist:
            self._record("INPUT_PORTION", ordinal=ordinal, content=content, content_hash=fingerprint.hex())
        self.received[ordinal] = fingerprint
        self.pending[ordinal] = content
        steps = []
        while self.expected in self.pending:
            try:
                steps.extend(self.reader.send((self.pending[self.expected], False)))
            except BaseException:
                self.failed = True
                raise
            del self.pending[self.expected]
            self.expected += 1
        return tuple(steps)

    def _finish(self, count):
        if self.failed:
            raise ValueError("Reopen stream")
        if type(count) is not int or count != self.expected or self.pending:
            raise ValueError("Missing portions")
        if not self.closed:
            try:
                self.reader.send(("", True))
            except StopIteration as done:
                self.result = done.value
                self.closed = True
            except BaseException:
                self.failed = True
                raise
        return self.result

    def finish(self, count=None):
        with self.lock:
            count = self.expected if count is None else count
            if not self.closed and not self.failed and not self.pending and type(count) is int and count == self.expected:
                self._record("INPUT_END", count=count, text_hash=self.run.hash.hexdigest())
            return self._finish(count)
