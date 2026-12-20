import re

from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import TOKEN

from .morphology import analyzer


def source_tokens(text):
    return tuple(Occurrence(m[0], m.start(), m.end()) for m in TOKEN.finditer(text))


def internal_period(tokens, i, text):
    if i == 0 or i + 1 == len(tokens) or tokens[i].surface != ".":
        return False
    prev, mark, nxt = tokens[i - 1 : i + 2]
    if prev.end != mark.start or len(prev.surface) != 1 or not prev.surface.isalpha():
        return False
    if re.search(r"\n\s*\n", text[mark.end : nxt.start]):
        return False
    if prev.surface.isupper() and nxt.surface[0].isupper():
        return True
    return (
        nxt.surface[0].islower() or nxt.surface in {"--", "—", "–", ",", ";"}
    ) and any("Abbr" in p.tag for p in analyzer().parse(prev.surface))


def syntax_tokens(tokens):
    result = []
    for token in tokens:
        word = token.surface
        if result and result[-1].end == token.start:
            prev = result[-1].surface
            code = (prev.isalpha() and word.isdecimal()) or (
                prev.isalnum() and any(c.isdigit() for c in prev) and word.isalpha()
            )
            dot = (
                word == "."
                and len(prev) == 1
                and prev.isalpha()
                and any("Abbr" in p.tag for p in analyzer().parse(prev))
            )
            if code or dot:
                result[-1] = Occurrence(prev + word, result[-1].start, token.end)
                continue
        chunks = re.split("([-‐‑])", word)
        if (
            len(chunks) > 1
            and sum(v[:1].isupper() for v in chunks[::2]) >= 2
            and not analyzer().word_is_known(word)
        ):
            start = token.start
            for chunk in chunks:
                result.append(Occurrence(chunk, start, start + len(chunk)))
                start += len(chunk)
        else:
            result.append(token)
    return tuple(result)


def stable_tokens(text, offset, final):
    tokens = tuple(
        Occurrence(m[0], m.start(), m.end()) for m in TOKEN.finditer(text, offset)
    )
    if final:
        return tokens, len(tokens)
    limit = max(
        (i for i in range(len(text) - 1, offset - 1, -1) if text[i].isspace()),
        default=offset,
    )
    count = 0
    for i, t in enumerate(tokens):
        if t.end > limit:
            break
        if t.surface[0].isdecimal() and re.fullmatch(
            r"[ \u00a0\u202f]\d{0,3}", text[t.end :]
        ):
            break
        if (
            t.surface == "."
            and i
            and len(tokens[i - 1].surface) == 1
            and tokens[i - 1].surface.isalpha()
            and i + 1 == len(tokens)
        ):
            count -= 1
            break
        count += 1
    return tokens, count


def source_offsets(text, start, end):
    if not 0 <= start <= end <= len(text):
        raise ValueError("Invalid source range")

    def position(i):
        prefix = text[:i]
        return len(prefix.encode("utf-8")), len(
            prefix.replace("\r\n", "\n").encode("utf-16-le")
        ) // 2

    left, right = position(start), position(end)
    return (left[0], right[0]), (left[1], right[1])
