from dataclasses import dataclass
from ah.formalizer.canonical_ledger import digest


@dataclass(frozen=True)
class Question:
    pattern: str
    arguments: tuple = ()

    def __str__(self):
        return self.pattern.format(*self.arguments)


@dataclass(frozen=True)
class Contrast:
    fields: tuple
    target: str
    rows: tuple = ()


class Templates:
    def __init__(self, journal=None):
        self.journal = journal
        self.patterns = {}
        self.created = self.reused = 0
        self.generated = self.generated_reused = 0
        if journal:
            for row in journal.scan_unprocessed(payload_kinds={"PROBE_TEMPLATE"}):
                p = row["payload"]
                key = digest(p["conditions"])
                if (
                    digest(p["pattern"]) != p["pattern_hash"]
                    or key != p["key"]
                    or self.patterns.setdefault(key, p["pattern"]) != p["pattern"]
                ):
                    raise ValueError("INTEGRITY_ERROR: invalid probe template")

    def render(self, slot, question, fields=(), *, target=None, input_types=()):
        if isinstance(question, Question):
            pattern, args = question.pattern, question.arguments
        else:
            pattern, args = question, ()
        if not pattern and not fields:
            raise ValueError("MISSING_TEMPLATE_FIELDS")
        if not pattern.replace("«", "").replace("»", "").isascii() or not all(
            isinstance(k, str) and k.isascii() and k.isidentifier() for k in fields
        ):
            raise ValueError("INVALID_TEMPLATE")
        automatic = not pattern
        if automatic and target is not None:
            args = (target,)
        kinds = [type(arg).__name__ for arg in args]
        conditions = [
            slot,
            list(fields),
            kinds,
            "number/0/?",
            digest(pattern) if pattern else ["contrast-v2", input_types],
        ]
        key = digest(conditions)
        if key in self.patterns:
            self.reused += 1
            self.generated_reused += int(automatic)
        else:
            if not pattern:
                names = " and ".join(f.replace("_", " ") for f in fields)
                pattern = (
                    "Which "
                    + names
                    + (" fits" if len(fields) == 1 else " fit")
                    + (" «{}»?" if target is not None else " the marked text?")
                )
            self.created += 1
            self.generated += int(automatic)
            if self.journal:
                self.journal.append(
                    "resolution_log",
                    dict(
                        kind="PROBE_TEMPLATE",
                        key=key,
                        conditions=conditions,
                        pattern=pattern,
                        pattern_hash=digest(pattern),
                    ),
                )
            self.patterns[key] = pattern
        return self.patterns[key].format(*args) if args else self.patterns[key]

    def contrast(self, slot, rows, *, target=None, compact=False):
        if (
            not rows
            or not all(isinstance(row, dict) for row in rows)
            or any(row.keys() != rows[0].keys() for row in rows)
        ):
            raise ValueError("INCOMPATIBLE_OPTIONS")
        fields = sorted(k for k in rows[0] if len({digest(row[k]) for row in rows}) > 1)
        if not fields:
            raise ValueError("INDISTINGUISHABLE_OPTIONS")
        types = [
            [key, sorted({type(row[key]).__name__ for row in rows})] for key in fields
        ]
        question = self.render(slot, "", fields, target=target, input_types=types)
        if compact and len(fields) == 1:
            return question, tuple(str(row[fields[0]]) for row in rows)
        return question, tuple(
            ", ".join(f"{k}={row[k]}" for k in fields) for row in rows
        )
