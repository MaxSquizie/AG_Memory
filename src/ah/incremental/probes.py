from dataclasses import dataclass

from .compiler import Attachment


@dataclass(frozen=True, slots=True)
class Probe:
    source: str
    span: tuple[int, int]
    question: str
    options: tuple[str, ...]
    responses: tuple[str, ...]


def ask(selector, source, span, text, question, options):
    lines = [text, question, *(f"{i}. {item}" for i, item in enumerate(options, 1)),
             "0. None of these", "?. Unclear", "Reply with one option number or ?."]
    responses = []
    for _ in range(2):
        choose = getattr(type(selector), "select_options", None)
        response = choose(selector, text, question, options) if choose else selector.select("\n".join(lines))
        answer = response.strip() if isinstance(response, str) else ""
        responses.append(answer)
        if answer in {"?", "0", *map(str, range(1, len(options) + 1))}:
            break
    else:
        answer = None
    return Probe(source, span, question, options, tuple(responses)), answer


def attachment_site(tokens, supports):
    for index, token in enumerate(tokens):
        key = "head", index
        values = supports[key]
        if len(values) < 2 or not all(isinstance(v, Attachment) for v in values):
            continue
        heads = sorted({v.arc.head for v in values})
        if len(heads) > 1:
            options = tuple(f"{tokens[i].surface} [{tokens[i].start},{tokens[i].end})" for i in heads)
            return key, token, heads, options
    return None
