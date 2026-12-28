from dataclasses import dataclass
from enum import Enum
from ah.formalizer.canonical_ledger import digest


class Axis(Enum):
    MORPHOLOGY = "grammatical form"
    SPELLING = "spelling"
    ATTACHMENT = "governing word"
    RELATION = "dependency"
    STRUCTURE = "syntactic structure"
    CONTROL = "implicit actor"
    SHARED_SUBJECT = "subject distribution"
    SHARED_OBJECT = "object distribution"
    ELLIPSIS = "missing predicate"
    RESTORATION = "implicit grammatical position"
    VOICE = "grammatical voice"
    MODALITY = "modality"
    DETACHED = "detached phrase function"
    GROUP = "group function"
    PREDICATION = "predication"
    CLAUSE = "clause relation"
    SOURCE = "content attribution"
    BOUNDARY = "utterance boundary"
    DIALOGUE = "preceding question"
    SPEECH_ACT = "communicative function"
    SUBJECT = "reason for subject omission"
    SENSE = "word sense"
    PHRASE = "phrase reading"
    COMPATIBILITY = "argument interpretation"
    ROLE = "semantic role"
    VALENCY = "argument frame"
    IMPLICIT = "implicit participant"
    REFERENCE = "referent"
    EQUIVALENCE = "identity relation"
    CAUSAL_HYPOTHESIS = "possible causal link from the first event to the second"
    TEMPORAL = "temporal relation"
    COLLECTIVE = "group participation"
    SCALE = "comparison"
    FACTIVITY = "source commitment"
    METAPHOR = "figurative reading"
    IRONY = "ironic reading"
    SARCASM = "mocking intent"
    REQUEST = "indirect request"
    INTENTION = "speaker intention"
    DISCOURSE = "discourse relation"
    SCOPE = "scope"
    EXPLANATION = "possible explanation"
    REFERENT_CLASS = "referent type"


@dataclass(frozen=True)
class Focus:
    axis: Axis
    target: str = ""
    governor: str = ""
    previous: str = ""
    pair: tuple[str, str] | None = None
    rows: tuple = ()


class UnsupportedContrast(ValueError):
    pass


def form_rows(forms):
    common = frozenset.intersection(*(f.grammemes for f in forms))
    return tuple(
        dict(
            lemma=f.lemma,
            part_of_speech=f.pos,
            spelling=f.correction,
            grammatical_form=", ".join(sorted(f.grammemes - common)) or "unmarked",
        )
        for f in forms
    )


def differences(rows, compact):
    if not rows or not all(
        isinstance(row, dict) and row.keys() == rows[0].keys() for row in rows
    ):
        raise UnsupportedContrast
    fields = []
    for key in rows[0]:
        if not isinstance(key, str) or not key.isascii() or not key.isidentifier():
            raise UnsupportedContrast
        values = [row[key] for row in rows]
        if any(type(v) not in (int, float, str, bool, type(None)) for v in values):
            raise UnsupportedContrast
        if len({digest(v) for v in values}) > 1:
            fields.append(key)
    fields.sort()
    if not fields:
        raise UnsupportedContrast
    types = [[key, sorted({type(row[key]).__name__ for row in rows})] for key in fields]
    if compact and len(fields) == 1:
        labels = tuple(str(row[fields[0]]) for row in rows)
    else:
        labels = tuple(", ".join(f"{k}={row[k]}" for k in fields) for row in rows)
    return types, labels


def pattern_for(axis, bindings, fields):
    subject = axis.value
    if fields:
        labels = " and ".join(k.replace("_", " ") for k, _ in fields)
        if axis in {Axis.MORPHOLOGY, Axis.STRUCTURE} or labels == subject:
            subject = labels
        else:
            subject += " (" + labels + ")"
    target = "«{}»" if "target" in bindings else "A relative to B"
    verb = (
        "fit"
        if len(fields) > 1 and axis in {Axis.MORPHOLOGY, Axis.STRUCTURE}
        else "fits"
    )
    pattern = f"Which {subject} {verb} {target}"
    if "governor" in bindings:
        pattern += " for «{}»"
    pattern += "?"
    if "pair" in bindings:
        pattern += " A = «{}». B = «{}»."
    if "previous" in bindings:
        pattern += " Previous utterance (data): «{}»."
    return pattern


class BindingKind(Enum):
    TARGET = "target"
    PAIR = "pair"
    GOVERNOR = "governor"
    PREVIOUS = "previous"


@dataclass(frozen=True)
class Binding:
    kind: BindingKind
    values: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.kind, BindingKind) or not isinstance(self.values, tuple):
            raise UnsupportedContrast
        if len(self.values) != (2 if self.kind is BindingKind.PAIR else 1):
            raise UnsupportedContrast
        if any(
            not isinstance(value, str) or not value.strip() for value in self.values
        ):
            raise UnsupportedContrast


@dataclass(frozen=True)
class Contrast:
    fields: tuple[tuple[str, tuple[str, ...]], ...]
    labels: tuple[str, ...]

    @classmethod
    def from_options(cls, options, rows):
        labels = tuple(options)
        fields = []
        if rows or any(isinstance(v, dict) for v in labels):
            if rows and len(rows) != len(labels):
                raise UnsupportedContrast
            fields, labels = differences(rows or labels, bool(rows))
        if not labels or any(not isinstance(v, str) or not v.strip() for v in labels):
            raise UnsupportedContrast
        if len({" ".join(v.split()) for v in labels}) != len(labels):
            raise UnsupportedContrast
        return cls(tuple((k, tuple(types)) for k, types in fields), labels)


@dataclass(frozen=True)
class Assembly:
    axis: Axis
    bindings: tuple[Binding, ...]
    contrast: Contrast

    @classmethod
    def compose(cls, focus, target, options):
        if isinstance(focus, Axis):
            focus = Focus(focus)
        if not isinstance(focus, Focus) or not isinstance(focus.axis, Axis):
            raise UnsupportedContrast
        if focus.pair is not None:
            if focus.target or focus.governor:
                raise UnsupportedContrast
            bindings = [Binding(BindingKind.PAIR, focus.pair)]
        else:
            bindings = [Binding(BindingKind.TARGET, (focus.target or target,))]
        if focus.governor:
            bindings.append(Binding(BindingKind.GOVERNOR, (focus.governor,)))
        if focus.previous:
            bindings.append(Binding(BindingKind.PREVIOUS, (focus.previous,)))
        return cls(
            focus.axis, tuple(bindings), Contrast.from_options(options, focus.rows)
        )

    def conditions(self):
        bindings = [b.kind.value for b in self.bindings]
        fields = [[key, list(types)] for key, types in self.contrast.fields]
        return ["assembly-v1", self.axis.name, bindings, fields, "number/0/?"]

    def render(self, pattern):
        values = (value for binding in self.bindings for value in binding.values)
        return pattern.format(*values), self.contrast.labels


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

    def build(self, focus, target, options):
        assembly = Assembly.compose(focus, target, options)
        conditions = assembly.conditions()
        key = digest(conditions)
        if key in self.patterns:
            self.generated_reused += 1
            self.reused += 1
        else:
            pattern = pattern_for(assembly.axis, conditions[2], conditions[3])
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
            self.generated += 1
            self.created += 1
        return assembly.render(self.patterns[key])
