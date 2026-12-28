from itertools import product

from ah.russian_grammar.rules import attribute_agrees, subject_agrees

from .compiler import Reading
from .grammar import controllers_for, modality
from .groups import Region
from .prefix_pairs import Arc, finite
from .probe_templates import Axis, form_rows
from .probes import describe
from .scopes import Scope


def indices(prefix, pos):
    return [i for i, d in enumerate(prefix.domains) if any(f.pos in pos and not f.correction for f in d)]


def infinitive(prefix, choose, regions):
    tokens = prefix.tokens
    ids = indices(prefix, {"INFN"})
    heads = [i for i, d in enumerate(prefix.domains) if any(finite(f) and not f.correction for f in d)]
    if len(ids) != 1 or len(heads) != 1:
        return
    root, head = ids[0], heads[0]
    if root == head:
        return
    choices = {}
    for i, domain in enumerate(prefix.domains):
        if i == root:
            valid = [f for f in domain if f.pos == "INFN"]
        elif i == head:
            valid = [f for f in domain if finite(f)]
        else:
            valid = [f for f in domain if f.pos in {"NOUN", "NPRO"} and f.case in {"nomn", "accs", "datv"}]
        choices[i] = tuple(f for f in valid if not f.correction)
    if not all(choices.values()):
        return
    dependents = [i for i in choices if i not in (root, head)]
    if not 1 <= len(dependents) <= 3:
        return
    alternatives = []
    for forms in product(*choices.values()):
        subjects = [i for i in dependents if forms[i].case == "nomn"]
        if len(subjects) != 1 or not subject_agrees(forms[subjects[0]], forms[head]):
            continue
        if (
            sum(forms[i].case == "accs" for i in dependents) > 1
            or sum(forms[i].case == "datv" for i in dependents) > 1
        ):
            continue
        alternatives.append((forms, subjects[0]))
    if not alternatives:
        return
    for i in choices:
        viable = list(dict.fromkeys(forms[i] for forms, _ in alternatives))
        if len(viable) > 1:
            selected = choose(
                i,
                i,
                "morphology",
                Axis.MORPHOLOGY,
                form_rows(viable),
            )
            if selected is None:
                return
            alternatives = [entry for entry in alternatives if entry[0][i] == viable[selected]]
    ((forms, subject),) = alternatives
    controllers = [
        subject,
        *(
            i
            for i in dependents
            if i != subject and (forms[i].case == "datv" or forms[head].transitivity == "tran")
        ),
    ]
    controllers = controllers_for(forms,head,controllers,(subject,))
    if not controllers:
        return
    controller = controllers[0]
    if len(controllers) > 1:
        selection = choose(
            root,
            root,
            "control",
            Axis.CONTROL,
            tuple(describe(tokens, i) for i in controllers),
        )
        if selection is None:
            return
        controller = controllers[selection]
    regions.append(Region("control", (controller, root), root, head, (controller,)))
    if controller != subject or any(forms[i].case == "datv" for i in dependents):
        return
    if len(dependents) > 1 and forms[root].transitivity != "tran":
        return
    mode = modality(forms,head,root,choose)
    if not mode:
        return
    regions.append(Region(mode, tuple(range(len(tokens))), head))
    if mode not in {"POSSIBLE", "NECESSARY"}:
        return
    arcs = tuple(
        Arc(root, i, "nsubj" if i == subject else "obj", forms[root], forms[i], "controlled_infinitive")
        for i in dependents
    )
    return Reading(forms, arcs, (root,), ()), Scope(mode, (head,), (root,))


def dependent_regions(prefix, choose):
    tokens = prefix.tokens
    finite_ids = [i for i, d in enumerate(prefix.domains) if any(finite(v) and not v.correction for v in d)]
    for i in indices(prefix, {"GRND", "PRTF", "COMP"}):
        for f in prefix.domains[i]:
            if f.correction:
                continue
            if f.pos == "GRND":
                controllers = sorted(
                    {a.dependent for a in prefix.arcs if a.label == "nsubj" and a.head in finite_ids and a.dependent != i}
                )
                if len(controllers) > 1:
                    answer = choose(
                        i,
                        i,
                        "control",
                        Axis.CONTROL,
                        tuple(describe(tokens, c) for c in controllers),
                    )
                    if answer is not None:
                        controllers = [controllers[answer]]
                yield Region("converb", (i, *controllers), i, evidence=tuple(controllers))
                break
            if f.pos == "PRTF":
                hosts = tuple(
                    n
                    for n, domain in enumerate(prefix.domains)
                    if n != i and any(v.pos == "NOUN" and attribute_agrees(f, v) for v in domain)
                )
                if hosts:
                    yield Region("participle", (i, *hosts), i, evidence=(f.voice, *hosts))
                    break
            if f.pos == "COMP":
                standards = tuple(
                    j
                    for j in range(i + 1, len(tokens))
                    if any(v.case == "gent" or (v.lemma == "чем" and v.pos == "CONJ") for v in prefix.domains[j])
                )
                subjects = tuple(sorted({a.dependent for a in prefix.arcs if a.label == "nsubj"}))
                yield Region("comparison", (*subjects, i, *standards), i, evidence=(subjects, standards))
                break


def nominal_children(reading, regions):
    """Project a verified nominal modifier into a dependent predicate."""
    from dataclasses import replace

    from .dependencies import concord
    from .grammar import ROLES

    roots = list(reading.roots)
    arcs = list(reading.arcs)
    pending = [a for a in arcs if a.label in {"acl", "acl:relcl"}]
    while pending:
        for link in pending:
            host, child = link.head, link.dependent
            parent = next(
                (
                    a
                    for a in arcs
                    if a.dependent == host and a.head in roots and a.label in ROLES
                ),
                None,
            )
            if parent:
                break
        else:
            return
        if child in roots:
            return
        noun, verb = link.head_reading, link.dependent_reading
        if link.label == "acl":
            if verb.pos != "PRTF" or not attribute_agrees(verb, noun):
                return
            role = {"actv": "nsubj", "pssv": "obj"}.get(verb.voice)
        else:
            pronouns = [
                i
                for i in range(host + 1, child)
                if reading.morphology[i].lemma == "который"
            ]
            if len(pronouns) != 1:
                return
            pronoun = pronouns[0]
            form = reading.morphology[pronoun]
            if not concord(noun, form):
                return
            role = {"nomn": "nsubj", "accs": "obj"}.get(form.case)
            if role == "nsubj" and not subject_agrees(form, verb):
                return
            # The relative pronoun and its boundary do not form a
            # discontinuous name with the antecedent.
            bound = [a for a in arcs if a.dependent == pronoun]
            if len(bound) != 1 or bound[0].head not in {host, child}:
                return
            arcs.remove(bound[0])
            arcs = [
                a
                for a in arcs
                if not (a.label == "punct" and host < a.dependent < pronoun)
            ]
        if role is None or any(a.head == child and a.label == role for a in arcs):
            return
        if role == "obj" and (
            verb.transitivity == "intr"
            or (
                link.label == "acl:relcl"
                and not any(a.head == child and a.label == "nsubj" for a in arcs)
            )
        ):
            return
        arcs.remove(link)
        arcs.append(Arc(child, host, role, verb, noun, "nominal_control"))
        pending.remove(link)
        roots.append(child)
        members = tuple(
            sorted({child, *(a.dependent for a in arcs if a.head == child)})
        )
        regions.append(
            Region("nominal_clause", members, child, parent.head, (host, ROLES[role]))
        )
    return replace(reading, roots=tuple(roots), arcs=tuple(arcs))
