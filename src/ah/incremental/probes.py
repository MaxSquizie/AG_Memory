from .probe_templates import Contrast
from dataclasses import dataclass, replace

from .compiler import Anchor, Attachment
from .constraints import TableFactor


@dataclass(frozen=True, slots=True)
class Probe:
    source: str
    span: tuple[int, int]
    question: str
    options: tuple[str, ...]
    responses: tuple[str, ...]
    slot: str
    context: tuple[int, int]
    grounds: tuple[str, ...]
    version: int = 1
    effect: str = ""
    reduction: tuple[int, int] | None = None

    @property
    def protocol_error(self):
        return self.effect == "invalid"


def ask(selector, source, span, text, question, options, *, slot, grounds, offset=0, candidate_ids=()):
    context = (offset, offset + len(text))
    if not (offset <= span[0] < span[1] <= context[1]) or not options or not grounds:
        raise ValueError("INVALID_PROBE_SITE")
    from .exchange import Exchange, position
    from .execution import active_run
    from .probe_templates import Templates
    run = active_run.get()
    templates = run.templates if run else Templates()
    target = text[span[0]-offset:span[1]-offset]
    if isinstance(question, Contrast):
        if question.rows:
            question, options = templates.contrast(slot, question.rows, target=question.target, compact=True)
        else:
            question = templates.render(slot, "", question.fields, target=question.target)
    elif isinstance(options[0], dict):
        question, options = templates.contrast(slot, options, target=target)
    elif not question:
        question = templates.render(slot, "", (slot,), target=target)
    else:
        question = templates.render(slot, question)
    probe = Probe(source, span, question, tuple(options), (), slot, context, tuple(grounds))
    if len(set(options)) != len(options):
        return replace(probe,responses=("?",),effect="uncertain"), "?"
    lines = [
        text,
        question,
        *(f"{i}. {item}" for i, item in enumerate(options, 1)),
        "0. None of these",
        "?. Unclear",
        "Reply with one option number or ?.",
    ]
    responses = []
    exchange = Exchange(probe, candidate_ids)
    choose = getattr(type(selector), "select_options", None)
    send = getattr(type(selector), "select_probe", None)

    def invoke():
        if send:
            return send(selector, text, probe)
        return choose(selector, text, question, options) if choose else selector.select("\n".join(lines))

    for _ in range(2):
        token = position.set(exchange)
        try:
            if getattr(type(selector), "managed_exchange", False):
                response = invoke()
            else:
                response = exchange.send("\n".join(lines), type(selector).__qualname__, {}, invoke)
        finally:
            position.reset(token)
        answer = response.strip() if isinstance(response, str) else ""
        responses.append(answer)
        if answer in {"?", "0", *map(str, range(1, len(options) + 1))}:
            break
    else:
        answer = None
    effect = {None: "invalid", "?": "uncertain", "0": "rejected"}.get(answer, f"selected={answer}")
    return replace(probe, responses=tuple(responses), effect=effect), answer


def restrict(compiled, key, values):
    return replace(compiled, factors=(*compiled.factors, TableFactor((key,), ((v,) for v in values))))


def describe(tokens, index):
    t = tokens[index]
    return f"{t.surface} [{t.start},{t.end})"


def sites(tokens, supports):
    for index, token in enumerate(tokens):
        address = describe(tokens, index)
        key = "morph", index
        forms = supports[key]
        for lemma in (True, False):
            grouped = {}
            for form in forms:
                tags = form.pos if lemma else ", ".join(sorted(form.grammemes))
                if not tags and form.open_nominal:
                    tags = "NOUN, unknown inflection"
                category = f"{form.lemma} ({tags or 'untagged'})"
                if form.correction:
                    category = f"{form.correction} → {category}"
                grouped.setdefault(category, []).append(form)
            if len(grouped) > 1:
                spelling = any(v.correction for v in forms)
                rows = []
                if not spelling:
                    representatives = [grouped[key][0] for key in sorted(grouped)]
                    common = frozenset.intersection(*(v.grammemes for v in representatives))
                    for v in representatives:
                        row = {"lemma": v.lemma, "part_of_speech": v.pos or "unknown"}
                        if not lemma:
                            row["grammatical_form"] = "unknown inflection" if v.open_nominal else (", ".join(sorted(v.grammemes - common)) or "unmarked")
                        rows.append(row)
                yield (
                    (0 if lemma else 3),
                    key,
                    token,
                    "spelling" if any(v.correction for v in forms) else "morphology",
                    Contrast(("spelling",), address, tuple(rows)),
                    dict(sorted(grouped.items())),
                )
                break
        key = "head", index
        values = supports.get(key, ())
        if len(values) < 2:
            continue
        if all(isinstance(v, Attachment) for v in values):
            heads = sorted({v.arc.head for v in values})
            if len(heads) > 1:
                yield (
                    1,
                    key,
                    token,
                    "group" if any(v.arc.label in {"flat","amod"} for v in values) else "attachment",
                    Contrast(("governing_word",), address),
                    {describe(tokens, h): [v for v in values if v.arc.head == h] for h in heads},
                )
                continue
            labels = sorted({v.arc.label for v in values})
            if len(labels) > 1:
                yield (
                    2,
                    key,
                    token,
                    "relation",
                    Contrast(("dependency",), address + " → " + describe(tokens, heads[0])),
                    {label: [v for v in values if v.arc.label == label] for label in labels},
                )
                continue
        groups = {}
        for value in values:
            if value is Anchor.ROOT:
                name = "Main predicate"
            elif isinstance(value, Attachment):
                name = f"{value.arc.label} of {describe(tokens, value.arc.head)}"
                if value.marker:
                    name += f" via {describe(tokens, value.marker.dependent)}"
            else:
                break
            groups.setdefault(name, []).append(value)
        else:
            if len(groups) > 1:
                yield (
                    4,
                    key,
                    token,
                    "structure",
                    Contrast(("structure",), address),
                    dict(sorted(groups.items())),
                )


def best_site(tokens, compiled, supports):
    candidates = list(sites(tokens, supports))
    if not candidates:
        return None
    cost = min((priority, len(groups)) for priority, *_, groups in candidates)
    tied = [x for x in candidates if (x[0], len(x[-1])) == cost]
    if len(tied) == 1:
        return tied[0]

    def worst(site):
        return max(restrict(compiled, site[1], values).solve().count for values in site[-1].values())

    return min(tied, key=worst)
