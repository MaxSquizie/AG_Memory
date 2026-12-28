import ast
from dataclasses import dataclass
from pathlib import Path

from ah.incremental.probe_templates import Axis, BindingKind
from ah.incremental.semantic_choices import CONTRACTS

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/ah/incremental"
REPORT = ROOT / "docs/AG_Memory_V8_Probe_Coverage.md"


def axes(node):
    return sorted(
        {
            Axis[n.attr].name
            for n in ast.walk(node)
            if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name)
            and n.value.id == "Axis"
        }
    )


@dataclass(frozen=True)
class Recipe:
    file: str
    line: int
    axis: Axis
    bindings: tuple[BindingKind, ...]
    fields: tuple[str, ...]
    compact: bool


def _scan():

    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text())
        functions = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)]
        for node in sorted(
            (n for n in ast.walk(tree) if isinstance(n, ast.Call)),
            key=lambda n: n.lineno,
        ):
            name = ast.unparse(node.func)
            if name not in {"ask", "choose", "select", "resolve", "Focus"}:
                continue
            caller = max(
                (f for f in functions if f.lineno <= node.lineno <= f.end_lineno),
                key=lambda f: f.lineno,
            )
            if name == "resolve" and path.stem == "nesting":
                continue
            if name == "Focus" and path.stem != "probes":
                continue
            if name == "choose" and path.stem == "probes":
                continue
            if name == "resolve":
                family = ast.literal_eval(node.args[0])
                tags = [CONTRACTS[family].axis.name]
            else:
                tags = axes(node)
            if not tags and path.stem == "nesting":
                tags = axes(
                    next(
                        n
                        for n in ast.walk(caller)
                        if isinstance(n, ast.Call) and ast.unparse(n.func) == "Focus"
                    )
                )
            if not tags:
                route = {
                    ("frontier", "narrow"): "probes.sites",
                    ("gap_alignment", "remap"): "nesting.nested",
                    ("ellipsis", "ask_restored"): "composition.controlled",
                    ("frontier", "choose"): "структурные вызовы choose",
                    ("slots", "choose"): "slots.validate_slots",
                    ("semantic_choices", "resolve"): "S01–S22",
                    ("contextual", "select"): "contextual.decide",
                    ("degrees", "select"): "degrees.compare",
                }[path.stem, caller.name]
                yield (
                    (),
                    (
                        path.name,
                        caller.name,
                        node.lineno,
                        route,
                        "передача исходной схемы",
                        "без изменений",
                    ),
                )
                continue
            focus_node = next(
                (
                    n
                    for n in ast.walk(node)
                    if isinstance(n, ast.Call) and ast.unparse(n.func) == "Focus"
                ),
                None,
            )
            if name == "choose" and path.stem == "nesting" and "CLAUSE" in tags:
                focus_node = next(
                    n
                    for n in ast.walk(caller)
                    if isinstance(n, ast.Call) and ast.unparse(n.func) == "Focus"
                )
            params = (
                {kw.arg: ast.unparse(kw.value) for kw in focus_node.keywords}
                if focus_node
                else {}
            )
            if focus_node and len(focus_node.args) > 1:
                params["target"] = ast.unparse(focus_node.args[1])
            if "pair" in params:
                focus = "PAIR ← " + params["pair"]
            else:
                target = params.get("target")
                if not target:
                    if name == "select":
                        target = "text[a:b]"
                    elif name == "choose" and "ROLE" in tags:
                        target = "text[left:right] (границы группы)"
                    elif name == "ask":
                        target = ast.unparse(node.args[2])
                    elif name == "resolve":
                        target = ast.unparse(node.args[3])
                    else:
                        target = ", ".join(
                            ast.unparse(v)
                            for v in node.args[: 1 if path.stem == "slots" else 2]
                        )
                focus = "TARGET ← " + target
            for key in ("governor", "previous"):
                if key in params:
                    focus += f" + {key.upper()} ← {params[key]}"
            if path.stem == "probes":
                display = {
                    "ATTACHMENT": "головы из supports[head]",
                    "RELATION": "метки дуг из supports[head]",
                    "STRUCTURE": "связь и маркер из supports[head]",
                }.get(tags[0], "формы из supports[morph]")
            else:
                value = node.args[5] if name in {"ask", "resolve"} else node.args[-1]
                display = ast.unparse(value)
                if isinstance(value, ast.Tuple) and all(
                    isinstance(e, ast.Constant) for e in value.elts
                ):
                    display = "фиксированные подписи (" + str(len(value.elts)) + ")"
            if name == "resolve":
                display = "подписи из alternatives"
            if "MORPHOLOGY" in tags:
                display = "поля формы ← " + display
            if path.stem == "syntax_selection" and "STRUCTURE" in tags:
                display = "поля dependency, governing_word ← forest.options"
            if path.stem == "templates":
                display = "поля meaning, mode либо подписи ← choices"
            if path.stem == "slots" and "SPELLING" in tags:
                display = "предложенное исправление ← form.correction"
            if "ROLE" in tags:
                display = "роли ← Solution.supports()[slot]"
            if path.stem == "reference":
                display = "подписи ← живые референты после согласования"
            if path.stem == "frontier":
                display = "подписи ← match_answer"
            if path.stem == "ellipsis":
                display = "подписи ← кандидаты восстановления"
            if path.stem == "nesting" and "CLAUSE" in tags:
                display = "подписи ← варианты связи частей"
            if path.stem == "grammar":
                display = "подписи ← варианты модальности"
            if path.stem == "pragmatics":
                display = "подписи ← FUNCTIONS"
            if path.stem == "degrees" and "SCALE" in tags:
                display = "подписи ← варианты сравнения"
            kinds = [BindingKind.PAIR if "pair" in params else BindingKind.TARGET]
            kinds.extend(
                kind
                for kind in (BindingKind.GOVERNOR, BindingKind.PREVIOUS)
                if kind.value in params
            )
            if set(params) - {"target", "governor", "pair", "previous", "rows"}:
                raise ValueError(f"Unknown primitive at {path}:{node.lineno}")
            site = []
            for tag in tags:
                fields = ()
                if tag == "MORPHOLOGY":
                    fields = (
                        ("lemma", "part_of_speech", "case")
                        if path.stem == "degrees"
                        else ("lemma", "part_of_speech", "grammatical_form")
                    )
                    if path.stem not in {"probes", "degrees"}:
                        fields = (*fields, "spelling")
                if path.stem == "syntax_selection" and tag == "STRUCTURE":
                    fields = ("dependency", "governing_word")
                if tag == "SENSE":
                    fields = ("meaning", "mode")
                site.append(
                    Recipe(
                        path.name,
                        node.lineno,
                        Axis[tag],
                        tuple(kinds),
                        fields,
                        "rows" in params and bool(fields),
                    )
                )
            yield (
                tuple(site),
                (path.name, caller.name, node.lineno, ", ".join(tags), focus, display),
            )


def inventory():
    for _, row in _scan():
        yield row


def recipes():
    for site, _ in _scan():
        yield from site


def report():
    rows = list(inventory())
    lines = [
        "# АГ-память V8. Сборка проб",
        "",
        "Пути указаны относительно `src/ah/incremental/`. Строки с передачей схемы не создают дополнительного вопроса. Таблица показывает места в коде, а не частоту их исполнения.",
        "",
        "## Примитивы",
        "",
        "1. `Axis` определяет, что выбирается. Одинаковые поля на разных осях создают разные схемы.",
        "2. `Binding` подставляет один адресованный фрагмент (TARGET) либо две части (PAIR). Вершина (GOVERNOR) допустима только для одного фрагмента. Контекст (PREVIOUS) добавляется при наличии предыдущей реплики.",
        "3. `Contrast` принимает подписи либо строки с одинаковыми полями. Убирает общие поля, сохраняет порядок и типы различий. При совпадении видимых подписей проба не отправляется.",
        "4. `Assembly` соединяет ось, привязки и различия. `Templates` сохраняет схему без слов и ответов. Номер выбирает только исходный вариант. «0» отклоняет набор, «?» оставляет вопрос открытым.",
        "",
        "## Места вызова и передачи",
        "",
        "| Файл и строка | Функция | Ось или источник | Фокус | Различия |",
        "|---|---|---|---|---|",
    ]
    for file, fn, n, axis, focus, display in rows:
        focus = focus.replace("|", "&#124;")
        display = display.replace("|", "&#124;")
        lines.append(f"| `{file}:{n}` | `{fn}` | {axis} | {focus} | {display} |")
    lines.extend(
        [
            "",
            "## Семантические пробы",
            "",
            "Общий вход `semantic_choices.resolve` получает фрагмент и варианты с идентификаторами. Для структурированных вариантов остаются только различающиеся поля. Регистрация оси не означает, что каждый источник данных уже подключён к обычному разбору.",
            "",
            "| План | Семейство | Ось | Места применения | Статус результата |",
            "|---|---|---|---|---|",
        ]
    )
    for i, (family, spec) in enumerate(CONTRACTS.items(), 1):
        lines.append(
            f"| S{i:02} | {family} | {spec.axis.name} | {', '.join(spec.sites)} | {spec.status} |"
        )
    lines.extend(
        [
            "",
            "## Границы проверки",
            "",
            "Проверка схем подставляет тестовые значения в примитивы каждого места и проверяет сборку без модели. Это не измерение достижимости ветвей на естественных текстах. В структурном разборе варианты получены из совместимых решений, путей леса или локально построенных альтернатив. Ответ выбирает подмножество. Смена вершины не назначает семантическую роль.",
            "",
            "`with_valency()` добавляет рамки к ограничениям разбора. Совместимость с падежом и предлогом проверяет `role_choices()`. Решатель исключает связь с вершиной, если все применимые рамки исключают все её роли. При неполных сведениях о применимости рамок исходные варианты сохраняются.",
            "",
            "«Турист рассматривал горы биноклем» без рамки. Из 15 исходных ролей исключена `OBJECT` по связи «рассматривал → горы» (`OCCUPIED:obj:1:2`). Остались те же 14 вариантов, что и до доработки. Выбор глагола не доказывает `TOOL`. В тесте с искусственной рамкой, допускающей только занятую позицию объекта, снимается и соответствующий вариант вершины.",
            "",
            "Перечень строится командой `python -m tools.v8_probe_inventory` с `PYTHONPATH=src`. Проверки используют локальные ответы без модели.",
        ]
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    marker = "\n## Измерения без модели\n"
    _, separator, results = (
        REPORT.read_text().partition(marker) if REPORT.exists() else ("", "", "")
    )
    REPORT.write_text(report() + separator + results)
