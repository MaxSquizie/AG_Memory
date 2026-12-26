"""Compound verb forms. Keep the source infinitive for independent binding."""

from dataclasses import dataclass, replace

from .morphology import Morph
from .prefix_pairs import Arc, finite


def auxiliary(form):
    return (
        finite(form)
        and form.lemma == "быть"
        and form.tense == "futr"
        and form.number is not None
        and form.person is not None
    )


@dataclass(frozen=True, kw_only=True)
class Future(Morph):
    auxiliary: int
    infinitive: Morph


def future_form(inf, aux, index):
    return Future(
        auxiliary=index,
        infinitive=inf,
        lemma=inf.lemma,
        aspect=inf.aspect,
        voice=inf.voice,
        transitivity=inf.transitivity,
        correction=inf.correction,
        source=inf.source,
        pos="VERB",
        tense=aux.tense,
        mood=aux.mood,
        person=aux.person,
        number=aux.number,
        grammemes=(inf.grammemes - {"INFN"})
        | {"VERB", aux.tense, aux.mood, aux.person, aux.number},
    )


def dependents(prefix, root, index, verb, forms):
    # Reuse only within this prefix. Domain replacements invalidate every
    # pair involving the changed word, including its use as an auxiliary.
    key = root, index, verb
    if key not in prefix.analytic_pairs:
        edges = prefix._check_pair(root, index, (verb,), forms)
        prefix.analytic_pairs[key] = tuple(a for a in edges if a.head == root)
    return prefix.analytic_pairs[key]


def analytic_domains(prefix):
    domains = prefix.domains
    auxiliaries = [
        (i, f) for i, forms in enumerate(domains) for f in forms if auxiliary(f)
    ]
    if not auxiliaries:
        return domains, prefix.arcs
    # Finite and lexical uses compete in the same constraint network.
    extended = list(domains)
    arcs = list(prefix.arcs)
    for root, forms in enumerate(domains):
        for inf in forms:
            if inf.pos != "INFN" or inf.aspect != "impf":
                continue
            for index, aux in auxiliaries:
                if index == root:
                    continue
                verb = future_form(inf, aux, index)
                arcs.append(Arc(root, index, "aux", verb, aux, "analytic_future"))
                if verb in extended[root]:
                    continue
                extended[root] += (verb,)
                if index and any(f.pos == "PRCL" for f in domains[index - 1]):
                    for edge in dependents(
                        prefix, index, index - 1, verb, domains[index - 1]
                    ):
                        if edge.label == "neg":
                            arcs.append(replace(edge, head=root))
                for j, others in enumerate(domains):
                    if j == root:
                        continue
                    arcs.extend(dependents(prefix, root, j, verb, others))
    return tuple(extended), tuple(arcs)
