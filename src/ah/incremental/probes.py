from dataclasses import dataclass, replace

from .compiler import Attachment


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


def ask(selector, source, span, text, question, options, *, slot, grounds, offset=0):
    context = (offset, offset + len(text))
    if not (offset <= span[0] < span[1] <= context[1]) or not options or not grounds:
        raise ValueError("INVALID_PROBE_SITE")
    probe = Probe(source, span, question, tuple(options), (), slot, context, tuple(grounds))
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
    return replace(probe, responses=tuple(responses)), answer


def attachment_site(tokens, supports):
    for index, token in enumerate(tokens):
        key = "head", index
        values = supports.get(key, ())
        if len(values) < 2 or not all(isinstance(v, Attachment) for v in values):
            continue
        heads = sorted({v.arc.head for v in values})
        if len(heads) > 1:
            options = tuple(f"{tokens[i].surface} [{tokens[i].start},{tokens[i].end})" for i in heads)
            return key, token, heads, options
    return None


def morphology_site(tokens, supports, *, lemmas):
    for index, token in enumerate(tokens):
        key = "morph", index
        forms = supports[key]
        if len(forms) < 2:
            continue
        grouped = {}
        for form in forms:
            category = f"{form.lemma} ({form.pos})"
            if not lemmas:
                category = f"{form.lemma} ({', '.join(sorted(form.grammemes))})"
            if form.correction:
                category = f"{form.correction} → {category}"
            grouped.setdefault(category, []).append(form)
        if len(grouped) < 2:
            continue
        options = tuple(sorted(grouped))
        kind = "lemma" if lemmas else "grammatical form"
        question = f"Which {kind} fits «{token.surface}» [{token.start},{token.end})?"
        return key, token, [grouped[o] for o in options], question, options
    return None
