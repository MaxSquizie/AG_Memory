from .probe_templates import Axis, form_rows
from .grammar import CONTRAST, modality, controllers_for
from dataclasses import replace
from itertools import product
from math import prod

from ah.russian_grammar.rules import subject_agrees

from .compiler import Attachment, Reading, compile_prefix
from .constraints import TableFactor
from .groups import Region, project
from .nesting import Branch
from .prefix_pairs import GOVERNMENT, Arc, finite
from .probes import describe
from .scopes import Scope


def predicate_group(prefix, ids, narrow):
    local = project(prefix, ids)
    domains = local.domains
    extra = []
    for i, forms in enumerate(domains):
        for f in forms:
            if f.correction:
                continue
            if f.pos == "ADJF" and i and not any(g.pos == "NOUN" for g in forms):
                for prep in domains[i - 1]:
                    if prep.pos == "PREP" and f.case in GOVERNMENT.get(prep.lemma, ()):
                        extra.append(Arc(i, i - 1, "case", f, prep, "substantive"))
                        extra.extend(
                            Arc(j, i, "obl", g, f, "pp")
                            for j, d in enumerate(domains)
                            for g in d
                            if j != i and finite(g)
                        )
            if (
                f.pos == "NOUN"
                and f.case == "accs"
                and i + 1 < len(ids)
                and any(g.pos == "NOUN" and g.case == "gent" for g in domains[i + 1])
            ):
                extra.extend(
                    Arc(j, i, "obl", g, f, "measure")
                    for j, d in enumerate(domains)
                    for g in d
                    if j != i and finite(g)
                )
    if extra:
        from types import SimpleNamespace

        extended = SimpleNamespace(
            tokens=local.tokens,
            arcs=local.arcs + tuple(extra),
            domains=domains,
            versions=local.versions,
        )
    else:
        extended = local
    compiled = compile_prefix(extended, closed=True)
    factors = list(compiled.factors)
    for i in sorted({a.dependent for a in extra if a.rule == "measure"}):
        keys = ("head", i), ("head", i + 1)
        factors.append(
            TableFactor(
                keys,
                (
                    (a, b)
                    for a, b in product(*(compiled.domains[k] for k in keys))
                    if not isinstance(a, Attachment)
                    or a.arc.rule != "measure"
                    or isinstance(b, Attachment)
                    and b.arc.head == i
                    and b.arc.label == "nmod"
                    and b.arc.dependent_reading.case == "gent"
                ),
            )
        )
    compiled = replace(compiled, factors=tuple(factors))
    solved = compiled.solve()
    if not solved.exists:
        return
    solved = narrow(local.tokens, compiled, solved, indices=ids)
    if solved.count != 1:
        return
    reading = compiled.reading({k: next(iter(v)) for k, v in solved.supports().items()})
    return (
        dict(zip(ids, reading.morphology, strict=True)),
        [
            replace(a, head=ids[a.head], dependent=ids[a.dependent])
            for a in reading.arcs
        ],
        ids[reading.roots[0]],
    )


def controlled(prefix, ids, choose, regions, *, selected=None, verified=None):
    tokens = prefix.tokens
    domains = prefix.domains if selected is None else tuple((form,) for form in selected)
    heads = [i for i in ids if any(finite(f) and not f.correction for f in domains[i])]
    verbs = [
        i for i in ids if any(f.pos == "INFN" and not f.correction for f in domains[i])
    ]
    if len(heads) != 1 or len(verbs) != 1 or heads == verbs:
        return
    head, verb = heads[0], verbs[0]
    valid = {}
    for i in ids:

        def eligible(f, i=i):
            if f.correction:
                return False
            if i == head:
                return finite(f)
            if i == verb:
                return f.pos == "INFN"
            if f.pos == "PRCL":
                return f.lemma == "не" and i + 1 in (head, verb)
            return (
                f.pos == "ADVB"
                or f.pos in {"NPRO", "NOUN"}
                and (f.case in {"nomn", "accs", "datv"} or f.open_nominal)
            )

        valid[i] = tuple(f for f in domains[i] if eligible(f))
        if not valid[i]:
            return
    if prod(map(len, valid.values())) > 4096:
        return
    candidates = []
    for combo in product(*valid.values()):
        forms = dict(zip(ids, combo, strict=True))
        subjects = [i for i in ids if forms[i].case == "nomn"]
        objects = [i for i in ids if forms[i].case == "accs" or forms[i].open_nominal]
        datives = [i for i in ids if forms[i].case == "datv"]
        if len(objects) > 2 or max(len(subjects), len(datives)) > 1:
            continue
        if len(objects) == 2 and (
            datives
            or forms[head].transitivity != "tran"
            or forms[verb].transitivity != "tran"
        ):
            continue
        if subjects and (
            "Impe" in forms[head].grammemes
            or not subject_agrees(forms[subjects[0]], forms[head])
        ):
            continue
        if (
            objects
            and forms[verb].transitivity != "tran"
            and forms[head].transitivity != "tran"
        ):
            continue
        candidates.append((forms, subjects, objects, datives))
    if not candidates:
        return
    for i in ids:
        options = list(dict.fromkeys(c[0][i] for c in candidates))
        if len(options) > 1:
            answer = choose(
                i,
                i,
                "morphology",
                Axis.MORPHOLOGY,
                form_rows(options),
            )
            if answer is None:
                return
            candidates = [c for c in candidates if c[0][i] == options[answer]]
    ((forms, subjects, objects, datives),) = candidates
    mode = modality(forms, head, verb, choose, len(objects) == 2)
    if mode is None:
        return
    controllers = [*subjects, *datives]
    if (
        forms[head].transitivity == "tran"
        and objects
        and mode not in {"POSSIBLE", "NECESSARY", "INTENTION", "DESIRE", "PHASE"}
    ):
        controllers += objects
    if len(objects) == 2:
        controllers = objects
    controllers = controllers_for(forms,head,controllers,subjects)
    if verified is not None and len(objects) == 2:
        # The two-object construction assigns iobj only to the controller.
        # Reuse the selected attachment instead of asking the same question.
        recipients = {a.dependent for a in verified if a.head == head and a.label == "iobj"}
        controllers = [i for i in controllers if i in recipients]
    if mode == "OTHER_DEPENDENT_ACTION" and not controllers:
        return
    controller = None
    if len(controllers) > 1:
        ans = choose(
            verb,
            verb,
            "control",
            Axis.CONTROL,
            tuple(describe(tokens, i) for i in controllers),
        )
        if ans is None:
            return
        controller = controllers[ans]
    elif controllers:
        controller = controllers[0]
    arcs = []

    def attach(h, i, label):
        arcs.append(Arc(h, i, label, forms[h], forms[i], "controlled_infinitive"))

    outer = Branch("ATOM", (), root=head)
    inner = Branch("ATOM", (), root=verb)
    modal = mode in {"POSSIBLE", "NECESSARY"}
    if modal and datives:
        return
    for i in subjects:
        attach(verb if modal else head, i, "nsubj")
    for i in datives:
        attach(head, i, "iobj")
    for i in objects:
        if controller == i:
            if datives:
                return
            attach(head, i, "iobj")
        elif forms[verb].transitivity == "tran":
            attach(verb, i, "obj")
        else:
            return
    for i in ids:
        if forms[i].pos == "ADVB":
            answer = choose(
                i,
                i,
                "attachment",
                Axis.ATTACHMENT,
                (describe(tokens, head), describe(tokens, verb)),
            )
            if answer is None or modal and answer == 0:
                return
            attach((head, verb)[answer], i, "advmod")
        if forms[i].pos == "PRCL" and i + 1 == verb:
            inner = Branch("NOT", (i,), (inner,))
    if modal:
        tree = Branch(mode, (head,), (inner,))
        roots = (verb,)
    else:
        tree = Branch("EMBED", (), (outer, inner))
        roots = (head, verb)
        regions.append(Region("attitude", (head, verb), head, evidence=(mode, verb)))
    if head - 1 in ids and forms[head - 1].pos == "PRCL":
        tree = Branch("NOT", (head - 1,), (tree,))
    regions.append(
        Region(
            "control",
            tuple(i for i in (controller, verb) if i is not None),
            verb,
            head,
            (controller,),
        )
    )
    return forms, arcs, roots, tree


def composition(prefix, narrow, choose, regions):
    tokens = prefix.tokens
    domains = prefix.domains

    def particle(i):
        return next(
            (f for f in domains[i] if f.pos == "PRCL" and f.lemma in {"бы", "б"}), None
        )

    links = [
        (i, f)
        for i, d in enumerate(domains)
        for f in d
        if f.pos == "CONJ" and f.lemma in CONTRAST
    ]
    if len(links) > 1:
        return
    forms = {}
    ranges = [range(len(tokens))]
    anchors = ()
    if links:
        k, link = links[0]
        forms[k] = link
        j = k
        if k and tokens[k - 1].surface == ",":
            j -= 1
            forms[j] = domains[j][0]
        ranges = [range(j), range(k + 1, len(tokens))]
        anchors = (k,)
    if not links and not any(
        particle(i) or any(f.pos == "INFN" for f in d) for i, d in enumerate(domains)
    ):
        if not any(
            any(f.pos == "ADJF" for f in d)
            or any(f.case == "accs" for f in d)
            and i + 1 < len(domains)
            and any(f.case == "gent" for f in domains[i + 1])
            for i, d in enumerate(domains)
        ):
            return
    if any(
        not ids or any(tokens[i].surface in {",", ":", ";"} for i in ids)
        for ids in ranges
    ):
        return
    parts = []
    roots = []
    arcs = []
    for span in ranges:
        marks = [i for i in span if particle(i)]
        if len(marks) > 1:
            return
        ids = [i for i in span if i not in marks]
        if not ids:
            return
        if any(f.pos == "INFN" and not f.correction for i in ids for f in domains[i]):
            part = controlled(prefix, ids, choose, regions)
            if not part:
                return
            local, edges, heads, tree = part
        else:
            part = predicate_group(prefix, ids, narrow)
            if not part:
                return
            local, edges, head = part
            heads = (head,)
            tree = Branch("ATOM", (), root=head)
        root = heads[0]
        if marks:
            if local[root].tense != "past":
                return
            forms[marks[0]] = particle(marks[0])
            regions.append(
                Region("conditional_mood", tuple(marks), root, evidence=("NONFACTUAL",))
            )
        if parts and not any(a.head == root and a.label == "nsubj" for a in edges):
            subject = next(
                (a for a in arcs if a.head == roots[0] and a.label == "nsubj"), None
            )
            if (
                subject
                and "Impe" not in local[root].grammemes
                and subject_agrees(subject.dependent_reading, local[root])
            ):
                if local[root].person not in {"1per", "2per"}:
                    same = choose(
                        root,
                        root,
                        "shared",
                        Axis.SHARED_SUBJECT,
                        ("Shared subject", "Different or unknown subject"),
                    )
                    if same is None:
                        return
                else:
                    same = 0
                if same == 0:
                    for idx, r in enumerate(regions):
                        if (
                            r.kind == "control"
                            and r.parent == root
                            and r.evidence == (None,)
                        ):
                            regions[idx] = replace(
                                r,
                                members=(subject.dependent, r.head),
                                evidence=(subject.dependent,),
                            )
                    edges.append(
                        replace(
                            subject,
                            head=root,
                            head_reading=local[root],
                            rule="shared_subject",
                        )
                    )
        forms.update(local)
        arcs.extend(edges)
        roots.extend(heads)
        parts.append(tree)
    if links:
        regions.append(Region("contrast", anchors, roots[0], evidence=tuple(roots)))
        tree = Branch("AND", anchors, tuple(parts))
    else:
        tree = parts[0]
    return Reading(
        tuple(forms[i] for i in range(len(tokens))), tuple(arcs), tuple(roots), ()
    ), Scope(tree.operator, tree.anchors, tuple(roots), tree=tree)
