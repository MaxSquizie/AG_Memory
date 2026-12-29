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


def relative_projection(prefix):
    """Keep local pronoun readings out of the parent clause's domains."""
    from dataclasses import replace
    from .groups import project

    tokens, domains = prefix.tokens, prefix.domains
    commas = [i for i, t in enumerate(tokens) if t.surface == ","]
    if len(commas) not in (1, 2):
        return
    start = commas[0] + 1
    end = commas[-1] if len(commas) == 2 else len(tokens)
    if start == 1 or start >= end:
        return
    pos = start + int(any(f.pos == "PREP" and not f.correction for f in domains[start]))
    if pos >= end:
        return
    # Third person is an agreement feature of the nominative subject here.
    # Oblique relatives are not personal pronouns with a prepositional н- form.
    relatives = {
        replace(f, pos="NPRO", person="3per" if f.case == "nomn" else f.person): f
        for f in domains[pos]
        if f.pos == "ADJF" and f.lemma == "который" and not f.correction
    }
    if not relatives:
        return
    # Reuse the unchanged pairs. Only pairs touching the pronoun need
    # a different grammatical check. A domain revision invalidates its row.
    cached = prefix.relative_projection
    previous = cached[-1] if cached and cached[:2] == (start, pos) else None
    child = project(
        prefix, range(start, end), previous=previous, overrides={pos: tuple(relatives)}
    )
    prefix.relative_projection = start, pos, child
    return commas, start, end, pos, relatives, child


def relative_candidates(prefix):
    from dataclasses import replace

    projection = relative_projection(prefix)
    if not projection:
        return ()
    _, start, _, pos, relatives, child = projection
    return tuple(
        replace(
            a,
            head=a.head + start,
            dependent=a.dependent + start,
            dependent_reading=relatives[a.dependent_reading],
            rule="relative_" + a.rule,
        )
        for a in child.arcs
        if a.dependent == pos - start and a.label in {"nsubj", "obj", "iobj", "obl"}
    )


def relative_clause(prefix, narrow, choose, regions):
    """Project the antecedent and relative separately, retaining the relative's case."""
    from dataclasses import replace
    from .compiler import Attachment, compile_prefix
    from .dependencies import concord
    from .grammar import ROLES
    from .groups import project, unit_members
    from .probes import restrict
    from .scopes import restore_clause

    tokens, domains = prefix.tokens, prefix.domains
    projection = relative_projection(prefix)
    if not projection:
        return
    commas, start, end, pos, relatives, child = projection
    main = (*range(start - 1), *range(end + 1, len(tokens)))
    sub = tuple(range(start, end))
    parent = project(prefix, main)
    pc, cc = (compile_prefix(p, closed=True) for p in (parent, child))
    ps, cs = pc.solve().supports(), cc.solve().supports()
    if not ps or not cs:
        return
    # Match the antecedent's agreement features to the form licensed by
    # the child predicate. The two cases have independent governors.
    relkey = ("morph", pos - start)
    choices = tuple(
        c
        for c in cs["head", pos - start]
        if isinstance(c, Attachment) and c.arc.label in {*ROLES, "obl"}
    )
    cc = restrict(cc, ("head", pos - start), choices)
    cs = cc.solve().supports()
    if not cs:
        return
    heads = {}
    for i in range(start - 1):
        choices = tuple(
            c
            for c in ps["head", i]
            if isinstance(c, Attachment)
            and c.arc.label in {*ROLES, "obl"}
            and c.arc.dependent_reading.pos == "NOUN"
            and all(
                any(
                    isinstance(e, Attachment)
                    and e.arc.label in {"nmod", "amod", "case", "flat", "appos"}
                    for e in ps["head", j]
                )
                for j in range(i + 1, start - 1)
            )
            and any(concord(c.arc.dependent_reading, f) for f in cs[relkey])
        )
        if choices:
            heads[i] = choices
    if not heads:
        return
    if len(heads) > 1:
        picked = choose(
            pos,
            pos,
            "attachment",
            Axis.ATTACHMENT,
            tuple(describe(tokens, i) for i in heads),
        )
        if picked is None:
            return
        host = tuple(heads)[picked]
    else:
        host = next(iter(heads))
    pc = restrict(pc, ("head", host), heads[host])
    solved = narrow(parent.tokens, pc, pc.solve(), indices=main)
    if solved.count != 1:
        return
    forms, edges, root = restore_clause(pc, solved, main)
    if not any(a.head == root and a.dependent == host for a in edges):
        return
    cc = restrict(cc, relkey, [f for f in cs[relkey] if concord(forms[host], f)])
    solved = narrow(child.tokens, cc, cc.solve(), indices=sub)
    if solved.count != 1:
        return
    nested, links, child_root = restore_clause(cc, solved, sub)
    if not any(a.head == child_root and a.dependent == pos for a in links):
        return
    nested[pos] = relatives[nested[pos]]
    # Accusative animacy can follow the referent of a collective rather
    # than the noun's lexical class. Require evidence before binding.
    if nested[pos].case == "accs":
        classes = {"anim", "inan"}
        noun_class = forms[host].grammemes & classes
        relative_class = nested[pos].grammemes & classes
        if noun_class and relative_class and noun_class.isdisjoint(relative_class):
            if (
                choose(pos, pos, "reference", Axis.REFERENCE, (describe(tokens, host),))
                is None
            ):
                return
    forms.update(nested)
    for i in commas:
        forms[i] = domains[i][0]
    links = tuple(
        replace(a, head_reading=forms[a.head], dependent_reading=forms[a.dependent])
        for a in links
    )
    reading = Reading(
        tuple(forms[i] for i in range(len(tokens))),
        (*edges, *links),
        (root, child_root),
        (),
    )
    if not set(range(host, start - 1)).issubset(unit_members(reading, host)):
        return
    regions.append(Region("relative_binding", sub, child_root, root, (host, pos)))
    return reading, Scope("ATOM", tuple(commas), (root,))
