from .probe_templates import Axis
from functools import cache
from importlib.resources import files
from ah.model import ActantRole
from ah.russian_grammar.determiners import SCOPES
from ah.russian_grammar.homogeneous import ADDITIVE, ALTERNATIVE
from ah.russian_grammar.adjuncts import _lexicon as adjuncts
from ah.russian_grammar.infinitives import FRAMES
from ah.russian_grammar.numerals import _lexicon as numerals
from ah.russian_grammar.valency import _required

CONTRAST = (ADDITIVE - {"и"}) | {"однако", "зато"}
JOINT = ADDITIVE - CONTRAST
LOGICAL = JOINT | ALTERNATIVE
COORDINATORS = ADDITIVE | ALTERNATIVE | CONTRAST | {"да", "ни"}
ROLES = {
    "nsubj:pass": "OBJECT",
    "nsubj": "SUBJECT",
    "obj": "OBJECT",
    "iobj": "RECIPIENT",
}
QUESTIONS = {
    "где": ActantRole.LOCATION,
    "когда": ActantRole.TIME,
    "почему": ActantRole.CAUSE,
    "зачем": ActantRole.PURPOSE,
    "как": ActantRole.HOW_TO,
    "откуда": ActantRole.SOURCE,
    "сколько": ActantRole.AMOUNT,
}


def universal(f):
    return (
        not f.correction
        and f.pos == "ADJF"
        and SCOPES.get(f.lemma) == "universal"
        and (f.lemma != "весь" or f.number == "plur")
    )


def required_object(f):
    frames = _required().get((f.lemma, f.pos), ())
    return bool(frames) and all("object" in r for r in frames)


def adjunct_role(f):
    if f.pos == "ADVB" and not f.correction:
        return QUESTIONS.get(adjuncts()[1].get(f.lemma))


def small_count(f):
    kind, n = numerals().get(f.lemma, (None, None))
    return kind in {"sesqui", "both"} or (kind == "cardinal" and 2 <= n <= 4)


def numeral_pair(first, second):
    (a, x), (b, y) = (numerals().get(f.lemma, (None, None)) for f in (first, second))
    return a == b == "cardinal" and (
        (20 <= x < 100 and x % 10 == 0 and 0 < y < 10)
        or (100 <= x < 1000 and x % 100 == 0 and 0 < y < 100)
    )


@cache
def governors(kind):
    name = "quotation_governors.txt" if kind == "QUOTE" else "content-governors.txt"
    return frozenset(
        files("ah.russian_grammar")
        .joinpath("lexicon", name)
        .read_text(encoding="utf8")
        .splitlines()
    )


def controllers_for(forms, head, candidates, subjects):
    frame = FRAMES.get(forms[head].lemma)
    if not frame or frame.control not in {"subject", "recipient"}:
        return candidates
    if frame.control == "subject":
        return [i for i in candidates if i in subjects]
    return [
        i
        for i in candidates
        if i not in subjects and forms[i].case in frame.recipient_cases
    ]


def modality(forms, head, verb, choose, embedded=False):
    from .analytic import auxiliary
    if auxiliary(forms[head]):
        return None
    frame = FRAMES.get(forms[head].lemma)
    if frame and frame.scope == "phase":
        return "PHASE"
    if embedded or (frame and frame.scope == "embedded" and frame.control != "open"):
        return "OTHER_DEPENDENT_ACTION"
    options = (
        "POSSIBLE",
        "NECESSARY",
        "INTENTION",
        "PHASE",
        "OTHER_DEPENDENT_ACTION",
        "DESIRE",
    )
    choice = choose(
        min(head, verb),
        max(head, verb),
        "modality",
        Axis.MODALITY,
        options,
    )
    return options[choice] if choice is not None else None
