import ast
from pathlib import Path

from ah.incremental.probe_templates import Axis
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


def inventory():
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
                    ("frontier", "choose"): "структурные вызовы choose",
                    ("slots", "choose"): "slots.validate_slots",
                    ("semantic_choices", "resolve"): "S01–S22",
                    ("contextual", "select"): "contextual.decide",
                    ("degrees", "select"): "degrees.compare",
                }[path.stem, caller.name]
                yield (
                    path.name,
                    caller.name,
                    node.lineno,
                    route,
                    "передача исходной схемы",
                    "без изменений",
                )
                continue
            focus = "фрагмент"
            if "ROLE" in tags or "RELATION" in tags:
                focus += " + вершина"
            if path.stem == "nesting" and "CLAUSE" in tags:
                focus = "части A и B"
            if path.stem in {"contextual", "pragmatics"}:
                focus += " + предыдущая реплика"
            display = "подписи вариантов"
            if "MORPHOLOGY" in tags:
                display = "различающиеся признаки формы или исправления"
            if path.stem == "syntax_selection":
                display = "отношение и/или вершина"
            if path.stem == "templates":
                display = "значение и режим либо чтение выражения"
            if "ROLE" in tags:
                display = "роли после проверки рамок"
            if path.stem == "probes" and "ATTACHMENT" in tags:
                display = "слова с адресами"
            yield path.name, caller.name, node.lineno, ", ".join(tags), focus, display


def report():
    rows = list(inventory())
    lines = [
        "# АГ-память V8. Сборка проб",
        "",
        "Пути указаны относительно `src/ah/incremental/`. Строки с передачей схемы не создают дополнительного вопроса. Таблица показывает места в коде, а не частоту их исполнения.",
        "",
        "## Места вызова и передачи",
        "",
        "| Файл и строка | Функция | Ось или источник | Фокус | Различия |",
        "|---|---|---|---|---|",
    ]
    for file, fn, n, axis, focus, display in rows:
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
            "В структурном разборе варианты получены из совместимых решений, путей леса или локально построенных альтернатив. Ответ выбирает подмножество. Смена вершины не назначает семантическую роль.",
            "",
            "`with_valency()` добавляет рамки к ограничениям разбора. Совместимость с падежом и предлогом проверяет `role_choices()`. Решатель исключает связь с вершиной, если все применимые рамки исключают все её роли. При неполных сведениях о применимости рамок исходные варианты сохраняются.",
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
