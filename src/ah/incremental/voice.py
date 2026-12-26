"""Voice alternatives over a complete dependency reading, before assigning roles."""

from dataclasses import replace
from functools import lru_cache

from ah.russian_grammar.rules import known_forms

from .probe_templates import Axis


@lru_cache(maxsize=4096)
def transitive_base(lemma):
    if not lemma.endswith(("ся", "сь")):
        return False
    base = lemma[:-2]
    return bool(base) and any(
        tag.POS == "INFN" and tag.transitivity == "tran" for _, tag in known_forms(base)
    )


def voice_options(reading, root):
    form = reading.morphology[root]
    if (
        form.pos != "VERB"
        or form.aspect == "perf"
        or "Impe" in form.grammemes
        or not transitive_base(form.lemma)
    ):
        return
    local = [a for a in reading.arcs if a.head == root]
    subjects = [a for a in local if a.label == "nsubj"]
    if len(subjects) != 1 or any(a.label in {"obj", "nsubj:pass"} for a in local):
        return
    subject = subjects[0]
    if subject.dependent_reading.case != "nomn":
        return
    passive = replace(
        reading,
        arcs=tuple(
            replace(a, label="nsubj:pass", rule="reflexive_passive")
            if a is subject
            else a
            for a in reading.arcs
        ),
    )
    return subject.dependent, (reading, passive)


def resolve_voice(reading, choose):
    for root in reading.roots:
        candidates = voice_options(reading, root)
        if not candidates:
            continue
        subject, readings = candidates
        selected = choose(
            min(subject, root),
            max(subject, root),
            "voice",
            Axis.VOICE,
            (
                "Non-passive: the subject acts, reciprocates or has a state",
                "Passive: the subject undergoes the action",
            ),
        )
        if selected is None:
            return
        reading = readings[selected]
    return reading
