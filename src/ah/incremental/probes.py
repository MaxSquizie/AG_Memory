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


def ask(selector, source, span, text, question, options, *, slot, grounds, offset=0):
    context = (offset, offset + len(text))
    if not (offset <= span[0] < span[1] <= context[1]) or not options or not grounds:
        raise ValueError("INVALID_PROBE_SITE")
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
    for _ in range(2):
        choose = getattr(type(selector), "select_options", None)
        send = getattr(type(selector), "select_probe", None)
        if send:
            response = send(selector, text, probe)
        else:
            response = choose(selector, text, question, options) if choose else selector.select("\n".join(lines))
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
                kind = "lemma" if lemma else "grammatical form"
                yield (
                    (0 if lemma else 3),
                    key,
                    token,
                    "spelling" if any(v.correction for v in forms) else "morphology",
                    f"Which {kind} fits «{token.surface}» [{token.start},{token.end})?",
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
                    f"Which word governs {address}?",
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
                    f"Which dependency links {address} to {describe(tokens, heads[0])}?",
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
                    f"Which structure includes {address}?",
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
