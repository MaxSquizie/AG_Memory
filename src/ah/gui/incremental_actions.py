import json
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QInputDialog,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from ah.incremental.learning import feedback
from ah.incremental.pragmatics import FUNCTIONS, RELATIONS
from ah.incremental.speech import proposals


def select_edit(window):
    text = window.input.toPlainText()
    variants = proposals(text)
    if not variants:
        window.status.setText("Нет вариантов. Можно исправить ввод вручную.")
        return
    options = [f"{e.kind} · {value}" for value, e in variants.items()]
    value, ok = QInputDialog.getItem(
        window, "Варианты ввода", "Применить перед разбором", options, 0, False
    )
    if ok:
        window.original = window.original or text
        window.input.setPlainText(list(variants)[options.index(value)])


def export(window):
    target, _ = QFileDialog.getSaveFileName(
        window, "Сохранить разбор", "ag-trace.json", "JSON (*.json)"
    )
    if not target:
        return
    data = []
    for row in window.driver.memory.conversation.entries.values():
        for f in row["fragments"]:
            result = window.driver.memory.outcomes.get(tuple(f["source"]))
            data.append(
                dict(
                    text=row["text"],
                    source=f["source"],
                    tag=f["tag"],
                    act=f["act"],
                    issues=f["issues"],
                    probes=[
                        {k: p[k] for k in ("span", "slot", "options", "effect")}
                        for p in f["probes"]
                    ],
                    trace=result.trace if result else [],
                    active=result.active if result else [],
                )
            )
    Path(target).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def manage(window):
    log = window.driver.memory.conversation
    dialog = QDialog(window)
    dialog.setWindowTitle("Контекст и история")
    dialog.resize(640, 390)
    layout = QFormLayout(dialog)

    def combo(label, items):
        field = QComboBox()
        for k, v in items:
            field.addItem(v, k)
        layout.addRow(label, field)
        return field

    function = combo("Текущая реплика", FUNCTIONS.items())
    function.setCurrentIndex(function.findData(window.function))
    relation = combo("Связь с выбранной", RELATIONS.items())
    rows = [
        (tuple(f["source"]), row, f)
        for row in reversed(list(log.entries.values()))
        for f in row["fragments"]
    ]
    history = combo(
        "Источник",
        [
            (address, str(i) + " · " + row["text"][address[1] : address[2]][:52])
            for i, (address, row, f) in enumerate(rows, 1)
        ],
    )
    actions = combo(
        "Операция",
        enumerate(
            (
                "Настроить следующую реплику",
                "Продолжить фрагмент",
                "Заменить утверждение",
                "Отозвать утверждение",
                "Подтвердить разбор",
                "Опровергнуть разбор",
            )
        ),
    )
    info = QPlainTextEdit(readOnly=True)
    layout.addRow(info)

    def refresh():
        if not rows:
            return
        address, row, f = rows[history.currentIndex()]
        lines = [
            row["turn"].get("original") or row["text"],
            FUNCTIONS.get(f["act"]["function"], ""),
            "Запись активна" if log.live(f) else "Без активной записи",
            *f["issues"],
            *f["expectations"],
        ]
        for domain in f["domains"]:
            lines.extend(v["label"] for v in domain["alternatives"])
        info.setPlainText("\n".join(lines))

    history.currentIndexChanged.connect(refresh)
    refresh()
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)
    if not dialog.exec():
        return
    action = actions.currentData()
    try:
        if not rows and (action or relation.currentIndex()):
            raise ValueError("Нет источника")
        if rows:
            address, row, f = rows[history.currentIndex()]
        actor = (window.services.context.user_ref, window.services.context.self_ref)[
            window.speaker.currentIndex()
        ].uid
        if not action:
            window.function = function.currentData()
            window.relation = relation.currentData()
            window.previous = (
                address[0]
                if relation.currentIndex() or window.function == "INFER" and rows
                else None
            )
            window.previous_span = address[1:] if window.previous else None
            window.replacement = None
            window.status.setText(
                function.currentText() + " · " + relation.currentText()
            )
            return
        if action == 1:
            if (
                tuple(address) in log.withdrawn
                or f["tag"]
                or actor != row["turn"]["speaker"]
            ):
                raise ValueError("Выберите свой незаписанный фрагмент")
            window.previous = address[0]
            window.previous_span = address[1:]
            window.original = row["text"][address[1] : address[2]]
            window.input.setPlainText(
                window.original + " " + window.input.toPlainText()
            )
            window.input.setFocus()
            return
        if not f["tag"] and action != 3:
            raise ValueError("Для этой операции нужна активная запись")
        preview = log.preview(address, actor)
        if action in (2, 3):
            msg = f"Потеряют опору {len(preview['removed'])} узл.\nВернутся {len(preview['restored'])} узл."
            if (
                QMessageBox.question(window, actions.currentText(), msg)
                != QMessageBox.Yes
            ):
                return
            if action == 2:
                window.replacement = address
                window.function = "AUTO"
                window.previous = address[0]
                window.previous_span = address[1:]
                window.relation = "CORRECTION"
                window.status.setText("Замена · введите новое утверждение")
                if not window.input.toPlainText():
                    window.input.setPlainText(row["text"][address[1] : address[2]])
                window.input.setFocus()
                return
            log.withdraw(window.driver, address, actor, preview)
        elif not feedback(log, address, actor, action == 4):
            raise ValueError("Решение уже учтено")
        elif action == 4:
            event = log.feedback[-1]
            affected = log.affected(event)
            if (
                affected
                and QMessageBox.question(
                    window,
                    "Отложенные разборы",
                    f"Пересчитать связанные фрагменты ({len(affected)})?",
                )
                == QMessageBox.Yes
            ):
                for text, steps in log.reconsider(window.driver, event):
                    window.inspector.append(text, steps)
                    for step in steps:
                        if step.boundary:
                            status = window.apply_step(step, text)
                            window.outcomes[step.decision.source] = status
                            window.chat.appendPlainText(text + " · " + status)
        window.chat.appendPlainText(
            actions.currentText() + " · " + history.currentText()
        )
        window.status.setText("Готово")
        window.refresh()
    except (ValueError, RuntimeError, LookupError, OSError) as exc:
        window.status.setText(str(exc))


def reset(window):
    window.previous_span = None
    window.original = window.previous = window.replacement = None
    window.function = "AUTO"
    window.relation = "NONE"


def install(window, header, diagnostics):
    reset(window)
    for label, callback, layout in (
        ("Варианты ввода", select_edit, header),
        ("Контекст и история", manage, header),
        ("Экспорт разбора…", export, diagnostics),
    ):
        button = QPushButton(label)
        button.clicked.connect(
            lambda checked=False, fn=callback: fn(window) if not window.busy else None
        )
        layout.addWidget(button)
