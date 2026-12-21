from .probe_templates import Question
from dataclasses import asdict

from .probes import ask

FUNCTIONS = {
    "AUTO": "По грамматике",
    "INFER": "Уточнить смысл реплики",
    "ASSERTION": "Сообщение",
    "QUESTION": "Вопрос",
    "REQUEST": "Просьба",
    "OFFER": "Предложение",
    "PROMISE": "Обещание",
    "REFUSAL": "Отказ",
    "AGREEMENT": "Согласие",
    "OBJECTION": "Возражение",
    "FEEDBACK": "Обратная связь",
    "REPORT": "Пересказ",
    "HEARSAY": "Слух",
    "HYPOTHESIS": "Предположение",
    "DOUBT": "Сомнение",
    "CONCESSION": "Условное согласие",
    "INDIRECT_REQUEST": "Косвенная просьба",
    "RHETORICAL": "Риторический вопрос",
    "EVASION": "Уклонение",
    "IRONY": "Ирония",
    "SARCASM": "Сарказм",
    "FIGURATIVE": "Переносное значение",
    "UNDECIDED": "Недостаточно оснований",
}
RELATIONS = {
    "NONE": "Без связи",
    "CONTINUATION": "Продолжение",
    "EXPLANATION": "Пояснение",
    "EXAMPLE": "Пример",
    "CONTRAST": "Противопоставление",
    "CAUSE": "Причина предыдущего",
    "RESULT": "Следствие предыдущего",
    "CONDITION": "Условие предыдущего",
    "COMPARISON": "Сравнение",
    "PARAPHRASE": "Перефразировка",
    "CORRECTION": "Исправление",
}


def interpret(turn, step, text, selector, conversation):
    d = step.decision
    source, start, end = d.source
    previous = conversation.entries.get(turn.previous_source)
    if turn.previous_source and (
        not previous or previous["turn"]["scope"] != turn.scope
    ):
        raise ValueError("Недоступная область реплики")
    if turn.previous_span and (
        not previous
        or (turn.previous_source, *turn.previous_span) in conversation.withdrawn
        or not any(
            tuple(f["source"][1:]) == turn.previous_span for f in previous["fragments"]
        )
    ):
        raise ValueError("Недоступный адрес реплики")
    kind = turn.function
    if kind not in FUNCTIONS or turn.relation not in RELATIONS:
        raise ValueError("Неизвестный тип реплики")
    probes = []
    if kind == "INFER":
        context = ""
        if previous:
            for fragment in reversed(previous["fragments"]):
                address = tuple(fragment["source"])
                if address in conversation.withdrawn or turn.previous_span and address[1:] != turn.previous_span:
                    continue
                if fragment.get("tag") and not conversation.live(fragment):
                    continue
                context = "Prior utterance: " + previous["text"][address[1]:address[2]] + "\n"
                break
        options = tuple(k for k in FUNCTIONS if k not in {"AUTO", "INFER", "UNDECIDED"})
        kind = "UNDECIDED"
        if selector:
            probe, answer = ask(
                selector,
                source,
                (start, end),
                text[start:end],
                Question("{}Which communicative function is supported by this utterance? Use ? if cues are insufficient. Do not infer tone from silence.", (context,)),
                options,
                slot="speech_act",
                grounds=("speaker", "scope", "turn"),
                offset=start,
            )
            probes.append(asdict(probe))
            if answer not in {None, "0", "?"}:
                kind = options[int(answer) - 1]
    if kind == "AUTO":
        if d.query or step.boundary == "?":
            kind = "QUESTION"
        elif not d.admissible and any(
            any("impr" in f.grammemes and not f.correction for f in domain)
            and all("impr" in f.grammemes for f in domain if not f.correction)
            for domain in step.domains
        ):
            kind = "REQUEST"
        elif d.admissible:
            kind = "ASSERTION"
        else:
            kind = "UNDECIDED"
    if turn.relation == "CONDITION" and kind == "ASSERTION":
        kind = "HYPOTHESIS"
    if kind == "ASSERTION" and (step.boundary == "?" or d.query):
        kind = "QUESTION"
    edge = None
    if previous and turn.relation != "NONE":
        edge = dict(
            relation=turn.relation,
            source=source,
            target=turn.previous_source,
            target_span=turn.previous_span,
            scope=turn.scope,
            author=turn.speaker,
        )
    return dict(
        function=kind,
        speaker=turn.speaker,
        addressee=turn.addressee,
        scope=turn.scope,
        span=[start, end],
        time=turn.time_anchor,
        edge=edge,
        probes=probes,
        version=1,
        expected_response=kind in {"QUESTION", "REQUEST", "OFFER", "INDIRECT_REQUEST"},
        confidence=turn.confidence,
    )
