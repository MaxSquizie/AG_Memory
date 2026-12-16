from dataclasses import asdict
from datetime import datetime
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import incremental_actions
from ah.incremental.admission import IncrementalStore
from ah.incremental.driver import Driver, Turn
from ah.incremental.runtime import MemorySession
from ah.incremental.reference import merged_into
from ah.incremental.server import Endpoint

from .incremental_connection import Connection, OnlineSelector
from .incremental_view import Inspector, localize, reasons
from .incremental_view import label as local_label


class ManualSelector:
    def __init__(self, window):
        self.window = window

    def choose(self, label, options):
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Проба")
        dialog.resize(700, 470)
        layout = QVBoxLayout(dialog)
        prompt = QPlainTextEdit(readOnly=True)
        prompt.setPlainText(label)
        layout.addWidget(prompt)
        choices = QListWidget()
        choices.setWordWrap(True)
        choices.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        choices.addItems(["? Неясно", "0 Ни один", *options])
        choices.setCurrentRow(0)
        choices.itemDoubleClicked.connect(dialog.accept)
        layout.addWidget(choices, 2)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        buttons.button(QDialogButtonBox.Cancel).setText("Неясно")
        buttons.button(QDialogButtonBox.Ok).setText("Выбрать")
        row = choices.currentRow() if dialog.exec() == QDialog.Accepted else 0
        self.window.chat.appendPlainText("Выбор · " + choices.item(row).text())
        dialog.deleteLater()
        return row

    def select_options(self, text, question, options):
        question, options = localize(question, options)
        row = self.choose(
            text + "\n" + question,
            [f"{i}. {item}" for i, item in enumerate(options, 1)],
        )
        return str(row - 1) if row else "?"


def page(tabs, name):
    widget = QWidget()
    tabs.addTab(widget, name)
    return QVBoxLayout(widget)


def tree(labels):
    widget = QTreeWidget()
    widget.setHeaderLabels(labels)
    widget.setAlternatingRowColors(True)
    widget.setColumnWidth(0, 225)
    widget.setColumnWidth(1, 270)
    return widget


class IncrementalWindow(QMainWindow):
    def __init__(self, services):
        super().__init__()
        self.services = services
        self.adapter = getattr(services.perception, "_formalizer", None)
        self.store = None
        if self.adapter:
            self.store = IncrementalStore(services.core.store, self.adapter._store._journal, services.core)
        self.manual = ManualSelector(self)
        memory = MemorySession(self.store, self.adapter._binding, self.adapter._release, services.ignition) if self.store and self.adapter._release else None
        self.driver = Driver(require_commit=True, memory=memory)
        self.busy = False
        cfg = getattr(getattr(services, "config", None), "llm", None)
        self.endpoint = Endpoint(
            getattr(cfg, "lmstudio_base_url", "http://127.0.0.1:1234"),
            getattr(cfg, "lmstudio_model", "") or "",
            getattr(cfg, "lmstudio_api_key", "") or "",
        )
        self.outcomes = {}
        self.reports_by_source = {}
        self.setWindowTitle("AG Memory · Инкрементальный разбор")
        self.resize(1220, 760)
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        main = page(self.tabs, "Разбор")
        header = QHBoxLayout()
        title = QLabel("AG   /   Память")
        title.setStyleSheet("font-weight:600; font-size:18px; color:#7ec9ff;")
        header.addWidget(title)
        header.addStretch()
        self.backend = QCheckBox("Отправлять пробы модели")
        self.backend.setChecked(True)
        self.backend.setToolTip("Снимите отметку, чтобы выбирать варианты вручную")
        self.settings = QPushButton("Сервер и модель…")
        self.settings.clicked.connect(self.configure)
        header.addWidget(self.backend)
        header.addWidget(self.settings)
        main.addLayout(header)
        panes = QSplitter()
        main.addWidget(panes)
        left = QWidget()
        chat = QVBoxLayout(left)
        chat.setContentsMargins(0, 0, 8, 0)
        panes.addWidget(left)
        self.inspector = Inspector()
        panes.addWidget(self.inspector)
        panes.setSizes([420, 740])
        badge = QLabel(
            "Диалог" + ("   ·   Тестовая память" if "TEST_ONLY" in services.formalizer_status else "")
        )
        badge.setToolTip(services.formalizer_status)
        chat.addWidget(badge)
        self.chat = QPlainTextEdit(readOnly=True)
        self.chat.setPlaceholderText("Здесь появятся сообщения и результаты записи.")
        chat.addWidget(self.chat, 3)
        self.status = QLabel("Готово к разбору")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        chat.addWidget(self.status)
        conflict = QHBoxLayout()
        self.reports = QComboBox()
        conflict.addWidget(self.reports, 1)
        self.accept = QPushButton("Сохранить принятую сторону конфликта")
        self.accept.clicked.connect(self.resolve)
        conflict.addWidget(self.accept)
        chat.addLayout(conflict)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Введите текст…   Ctrl + Enter для разбора")
        chat.addWidget(self.input, 1)
        row = QHBoxLayout()
        self.speaker = QComboBox()
        self.speaker.addItems(["Пользователь", "Собеседник"])
        self.reply = QComboBox()
        self.reply.currentIndexChanged.connect(self.address_reply)
        self.reply.setMinimumContentsLength(10)
        self.reply.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.reply.setToolTip("К какому вопросу относится ответ")
        self.shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.input)
        self.shortcut.activated.connect(self.submit)
        send = QPushButton("Разобрать")
        self.send = send
        send.setStyleSheet("background:#226abc;color:white;font-weight:600;padding:9px 16px;")
        send.clicked.connect(self.submit)
        for item in (self.speaker, self.reply, send):
            row.addWidget(item)
        chat.addLayout(row)
        graph = page(self.tabs, "Граф памяти")
        self.mode = QComboBox()
        self.mode.addItems(["Все структуры", "Только записанное", "Цепочка внимания"])
        self.mode.currentIndexChanged.connect(self.refresh)
        graph.addWidget(self.mode)
        self.graph = tree(["Состояние / роль", "Узел", "Основание"])
        self.source = QPlainTextEdit(readOnly=True)
        self.source.setPlaceholderText("Выберите узел или роль, чтобы подсветить источник.")
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.graph)
        split.addWidget(self.source)
        split.setStretchFactor(0, 3)
        graph.addWidget(split)
        self.graph.currentItemChanged.connect(self.locate)
        diagnostics = page(self.tabs, "Диагностика")
        diagnostics.addWidget(
            QLabel("Раскройте шаг для подробностей. Двойной щелчок покажет исходный фрагмент.")
        )
        self.trace = tree(["Этап", "Результат", "Основания и счётчики"])
        diagnostics.addWidget(self.trace, 3)
        self.raw = QPlainTextEdit(readOnly=True)
        self.raw.setPlaceholderText("Выберите этап для просмотра оснований")
        diagnostics.addWidget(self.raw, 1)
        self.trace.currentItemChanged.connect(
            lambda item, *_: self.raw.setPlainText(item.text(2) if item else "")
        )
        self.trace.itemDoubleClicked.connect(self.inspect)
        if self.driver.memory:
            incremental_actions.install(self,header,diagnostics)
        else:
            incremental_actions.reset(self)
        self.refresh()

    def configure(self):
        dialog = Connection(self, self.endpoint)
        if dialog.exec() == QDialog.Accepted:
            self.endpoint = dialog.endpoint()
            self.status.setText(
                "Сервер · " + self.endpoint.url + " · " + (self.endpoint.model or "автовыбор")
            )
        dialog.deleteLater()

    def inspect(self, item, column):
        self.tabs.setCurrentIndex(1)
        self.locate(item)

    def locate(self, item, *args):
        self.source.clear()
        if item is None:
            return
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        text, start, end = data
        self.source.setPlainText(text)
        cursor = self.source.textCursor()

        def units(i):
            return len(text[:i].replace("\r\n", "\n").encode("utf-16-le")) // 2

        cursor.setPosition(units(start))
        cursor.setPosition(units(end), QTextCursor.KeepAnchor)
        self.source.setTextCursor(cursor)
        self.source.ensureCursorVisible()

    def resolve(self):
        rid = self.reports.currentData()
        if rid:
            self.store.resolve(rid, trigger_ref="manual:" + uuid4().hex)
            self.chat.appendPlainText("Закрыт конфликт " + rid)
            self.status.setText("Конфликт закрыт · " + rid)
            self.refresh()

    def address_reply(self, index):
        data = self.reply.itemData(index)
        if data:
            speaker = self.driver.questions[tuple(data)].turn.addressee
            self.speaker.setCurrentIndex(int(speaker == self.services.context.self_ref.uid))

    def submit(self):
        text = self.input.toPlainText()
        if self.busy or not text.strip():
            return
        context = self.services.context
        actors = [context.user_ref.uid, context.self_ref.uid]
        if self.speaker.currentIndex():
            actors.reverse()
        address = self.reply.currentData()
        turn = Turn(
            uuid4().hex,
            *actors,
            original=self.original,previous_span=self.previous_span,previous_source=self.previous,replacement=self.replacement,function=self.function,relation=self.relation,
            reply_to=address[0] if address else None,
            reply_span=tuple(address[1:]) if address else None,
            time_anchor=datetime.now().astimezone().isoformat(),
        )
        if self.chat.toPlainText():
            self.chat.appendPlainText("")
        self.chat.appendPlainText(self.speaker.currentText() + " · " + text)
        self.busy = True
        self.driver.selector = (
            OnlineSelector(self.endpoint, self.status) if self.backend.isChecked() else self.manual
        )
        controls = (
            self.input,
            self.send,
            self.settings,
            self.backend,
            self.reply,
            self.speaker,
            self.mode,
            self.accept,
        )
        for widget in controls:
            widget.setEnabled(False)
        try:
            steps = self.driver.process(text, turn)
            self.inspector.append(text, steps)
            if not steps:
                self.status.setText("В тексте нет слов для разбора")
                return
            self.input.clear()
            incremental_actions.reset(self)
            for step in steps:
                if not step.boundary:
                    continue
                try:
                    status = self.apply_step(step, text)
                except (
                    ValueError,
                    RuntimeError,
                    OSError,
                    LookupError,
                    TypeError,
                ) as exc:
                    status = f"Ошибка · {local_label(str(exc))}"
                    _, first, last = step.decision.source
                    self.input.appendPlainText(
                        text[first:last] + (step.boundary if step.boundary in ".?!" else "")
                    )
                self.outcomes[step.decision.source] = status
                self.chat.appendPlainText(status)
                self.status.setText(status)
        except (ValueError, RuntimeError, OSError, LookupError, TypeError) as exc:
            self.status.setText(f"Без записи · {exc}")
            self.chat.appendPlainText(self.status.text())
        finally:
            self.busy = False
            for widget in controls:
                widget.setEnabled(True)
            self.refresh()
            self.input.setFocus()
        if self.backend.isChecked():
            online = self.driver.selector
            if online.session.model:
                self.chat.appendPlainText(f"Проб модели · {online.calls}   /   {online.session.model}")

    def apply_step(self, step, text):
        d = step.decision
        if self.driver.memory:
            from ah.incremental.pragmatics import FUNCTIONS
            item=self.driver.memory.outcomes[d.source]
            kind=item.act["function"]
            if kind not in {"ASSERTION","UNDECIDED","QUESTION"}:
                return "Реплика · "+FUNCTIONS[kind]+" · без утверждения факта"
            if kind=="QUESTION" and not d.query:
                return "Вопрос · без утверждения факта"
            if kind=="UNDECIDED" and d.admissible:
                return "Без записи · неясна функция реплики"
        if d.query:
            if self.driver.memory:
                hits = self.driver.memory.outcomes[d.source].matches
                if hits:
                    values = dict.fromkeys(", ".join(a[1] for a in hit.answer) or hit.evidence for hit in hits)
                    return "Найдено в памяти · " + " / ".join(values)
            return "Открыт вопрос · " + d.query.query.predicate.surface
        if not d.admissible:
            return "Без записи · " + ", ".join(reasons(d))
        if not self.store:
            return "Без записи · " + self.services.formalizer_status
        if not self.driver.memory:
            return "Без записи · " + self.services.formalizer_status
        outcome = self.driver.memory.outcomes[d.source]
        if outcome.probes:
            self.inspector.references[d.source] = tuple(outcome.probes)
            self.inspector.render()
        if outcome.error:
            raise ValueError(outcome.error)
        state, report = outcome.state, outcome.report
        self.reports_by_source[d.source] = (report, state.diagnostics)
        if report.applied:
            return f"Записано · узлов {len(report.node_refs)}"
        return "Без записи · " + " · ".join(
            local_label(v)
            for v in dict.fromkeys(
                [
                    report.terminal,
                    *report.diagnostics,
                    *(diag.code for diag in state.diagnostics),
                ]
            )
        )

    def refresh(self, *args):
        self.graph.clear()
        self.trace.clear()
        self.source.clear()
        previous = self.reply.currentData() if self.input.toPlainText().strip() else None
        self.reply.clear()
        self.reply.addItem("Новая реплика", None)
        self.reports.clear()
        for index, (address, question) in enumerate(self.driver.questions.items(), 1):
            self.reply.addItem(
                f"{index} · {local_label(question.state)} · {question.excerpt}",
                address,
            )
            if previous and tuple(previous) == address:
                self.reply.setCurrentIndex(index)
        for _, text, steps in self.driver.history.values():
            for step in steps:
                self.show_step(text, step)
        if self.store:
            self.show_memory()
        self.accept.setEnabled(bool(self.reports.count()))
        self.accept.setVisible(bool(self.reports.count()))
        self.reports.setVisible(bool(self.reports.count()))
        self.graph.expandAll()

    def show_step(self, text, step):
        d = step.decision
        _, start, end = d.source
        address = (text, start, end)
        row = QTreeWidgetItem(
            self.trace,
            [
                local_label("END_OF_TEXT_BOUNDARY" if step.boundary == "END_OF_TEXT" else step.boundary)
                if step.boundary
                else step.tokens[-1].surface,
                text[start:end],
                self.outcomes.get(d.source, "") if step.boundary else "",
            ],
        )
        row.setData(0, Qt.UserRole, address)

        def detail(title, result, data):
            child = QTreeWidgetItem(row, [title, str(result), str(data)])
            child.setToolTip(2, str(data))
            child.setData(0, Qt.UserRole, address)
            return child

        detail(
            "Морфология",
            len(step.domains[-1]),
            [(f.lemma, sorted(f.grammemes)) for f in step.domains[-1]],
        )
        detail(
            "Пары",
            step.pair_checks,
            [(a.head, a.label, a.dependent, a.rule) for a in step.arcs],
        )
        for title, metric in zip(("CSP · открытый", "CSP · закрытый"), step.metrics, strict=True):
            detail(title, metric.buckets_reused, asdict(metric))
        if d.exclusions:
            excluded = QTreeWidgetItem(
                row,
                [
                    "Исключённые варианты",
                    str(len(d.exclusions)),
                    "Выберите вариант для просмотра причины",
                ],
            )
            excluded.setData(0, Qt.UserRole, address)
        for (kind, index), value, reason in d.exclusions:
            token = step.tokens[index]
            cause = "Ответ на пробу" if reason == "PROBE" else "Нет полного разбора"
            child = QTreeWidgetItem(
                excluded,
                [
                    "Форма" if kind == "morph" else "Связь",
                    token.surface,
                    cause + " · " + str(value),
                ],
            )
            child.setData(0, Qt.UserRole, (text, token.start, token.end))
        if d.scope:
            detail("Структура", local_label(d.scope.operator), asdict(d.scope))
        for region in d.regions:
            child = detail("Область", local_label(region.kind), asdict(region))
            t = step.tokens[region.head]
            child.setData(0, Qt.UserRole, (text, t.start, t.end))
        if step.syntax:
            forest = step.syntax
            detail(
                "Синтаксис",
                forest.count,
                f"Состояний {forest.states} · повторно использовано интервалов {forest.reused}",
            )
            for j, token in enumerate(forest.tokens):
                if not forest.local[j]:
                    child = detail("Нет входящей связи", token.surface, "Не найдено допустимой вершины")
                    child.setData(0, Qt.UserRole, (text, token.start, token.end))
                    break
            else:
                if not forest.count:
                    detail(
                        "Совместимость", "Нет общего дерева", "Локальные связи не образуют единого разбора"
                    )
        for wait in d.expectations:
            detail("Ожидание", local_label(wait.closes_on), wait)
        for probe in d.probes:
            question, options = localize(probe.question, probe.options)
            child = detail(
                "Проба · " + local_label(probe.slot),
                ", ".join(probe.responses),
                question + "\n" + "\n".join(f"{i}. {v}" for i, v in enumerate(options, 1)),
            )
            child.setData(0, Qt.UserRole, (text, *probe.span))
            child.setText(2, child.text(2) + "\nОснования · " + ", ".join(probe.grounds))
        for problem in d.issues:
            problem_row = detail(
                local_label(problem.disposition or problem.phase),
                local_label(problem.subcode or problem.code),
                (problem.subcode or problem.code, problem.grounds),
            )
            problem_row.setData(0, Qt.UserRole, (text, *problem.source_ref[1:]))
        if step.boundary and self.driver.memory and d.source in self.driver.memory.outcomes:
            result = self.driver.memory.outcomes[d.source]
            detail("Функция",result.act["function"],result.act)
            if result.dependencies:detail("Подтверждённый разбор",len(result.dependencies),result.dependencies)
            for tick in result.trace:
                detail("Возбуждение", f'{tick["address"]} · связей {len(tick["links"])}',tick)
            for receipt in result.reads:
                detail("Кандидаты",str(len(receipt["rows"])),receipt["rows"])
            for hit in result.matches:
                detail("Найдено",hit.evidence,hit)
            if result.error:
                detail("Ошибка записи",result.error,d.source)
        if step.boundary and d.source in self.reports_by_source:
            report, diagnostics = self.reports_by_source[d.source]
            snapshot = self.adapter._binding.input_snapshot(report.observation_id, report.version) or {}
            for probe in snapshot.get("frontier_evidence", {}).get("probes", ()):
                if probe.get("slot") in {"sense", "phrase"}:
                    question, options = localize(probe["question"], probe["options"])
                    child = detail(
                        local_label(probe["slot"]),
                        ", ".join(probe["responses"]),
                        question + "\n" + "\n".join(options),
                    )
                    child.setData(0, Qt.UserRole, (text, *probe["span"]))
            for probe in snapshot.get("reference_probes", ()):
                question, options = localize(probe["question"], probe["options"])
                child = detail(
                    "Референция",
                    ", ".join(probe["responses"]),
                    question + "\n" + "\n".join(options),
                )
                child.setData(0, Qt.UserRole, (text, *probe["span"]))
            for diagnostic in diagnostics:
                detail("V7", diagnostic.code, diagnostic.detail)
            detail("Запись", local_label(report.terminal), report.batch_hash)
            for key in (
                "frontier_evidence",
                "context_snapshot",
                "memory_templates",
                "entity_bindings",
                "context_receipts",
            ):
                if snapshot.get(key):
                    detail("Снимок", local_label(key), snapshot[key])
        detail(
            "Допуск к записи",
            "Да" if d.admissible else "Нет",
            f"Вариантов {d.readings} · продолжение {d.continuable}",
        )
        if (
            step.boundary
            and self.mode.currentIndex() == 0
            and not self.outcomes.get(d.source, "").startswith("Записано")
        ):
            draft = QTreeWidgetItem(
                self.graph,
                ["Предварительно", text[start:end], self.outcomes.get(d.source, "")],
            )
            draft.setData(0, Qt.UserRole, address)
            for a in d.reading.arcs if d.reading else step.arcs:
                child = QTreeWidgetItem(
                    draft,
                    [
                        local_label(a.label),
                        step.tokens[a.dependent].surface,
                        step.tokens[a.head].surface,
                    ],
                )
                t = step.tokens[a.dependent]
                child.setData(0, Qt.UserRole, (text, t.start, t.end))

    def show_memory(self):
        ledger = self.store.ledger
        active = {r.uid for r in self.services.ignition.workspace_refs()}
        visible = ledger.f_visible()
        live = ledger.paths()
        blocked = set()
        for rid, report in ledger.data["reports"].items():
            if ledger.report_open(report):
                sides = []
                for ref in report["evidence_refs"]:
                    record = ref["record_id"]
                    if ref["kind"] == "CANDIDATE":
                        item = ledger.data["candidates"][record]
                    else:
                        sid = ledger.data["assertions"].get(record, {}).get("support_record_id", record)
                        blocked.add(sid)
                        item = ledger.data["supports"][sid]
                    snap = self.adapter._binding.input_snapshot(*item["source_tag"]) or {}
                    sides.append((ref["kind"], snap.get("text", record)))
                self.reports.addItem(" ↔ ".join(text for _, text in sides), rid)
                if self.mode.currentIndex() == 0:
                    row = QTreeWidgetItem(self.graph, ["Конфликт", rid, "Вывод приостановлен"])
                    for kind, text in sides:
                        child = QTreeWidgetItem(row, [kind, text, rid])
                        child.setData(0, Qt.UserRole, (text, 0, len(text)))
        for sid, support in ledger.data["supports"].items():
            uid = support["conclusion_ref"]
            node = ledger.data["nodes"][uid]
            args = node.get("actants", {})
            if self.mode.currentIndex() == 2 and not active.intersection([uid, *args.values()]):
                continue
            snapshot = self.adapter._binding.input_snapshot(*support["source_tag"]) or {}
            text = snapshot.get("text", "")
            start, end = snapshot.get("range", [0, len(text)])
            source = snapshot.get("source_id")
            origin = (text, 0, len(text))
            if (
                source in self.driver.history
                and not snapshot.get("dialogue_ground")
                and not snapshot.get("ellipsis_ground")
            ):
                origin = (self.driver.history[source][1], start, end)
            label = "Записано" if uid in visible and sid in live else "Вне вывода"
            if sid in blocked:
                label = "Конфликт"
            if support["status"] != "LIVE":
                label = support["status"]
            if uid in active:
                label += " · активно"
            parent = QTreeWidgetItem(
                self.graph,
                [
                    label,
                    node.get("lexical_surface") or node.get("function_id", uid),
                    sid,
                ],
            )
            parent.setData(0, Qt.UserRole, origin)
            parent.setToolTip(1, uid)
            parent.setToolTip(2, sid)
            parent.setText(2, origin[0][origin[1] : origin[2]])
            for role, target in [
                *args.items(),
                *(("Операнд", u) for u in node.get("operands", ())),
            ]:
                element = self.store._store.get_element_any_domain(target)
                name = target
                if element and getattr(element, "meta", {}).get("referential_placeholder"):
                    name = "X · участник не установлен"
                    replacement = merged_into(self.store, target)
                    if replacement:
                        name += " → " + replacement
                    trace = QTreeWidgetItem(
                        self.trace,
                        ["X", target, str(element.meta["referential_placeholder"])],
                    )
                    trace.setData(0, Qt.UserRole, origin)
                child = QTreeWidgetItem(
                    parent,
                    [local_label(role), name, "Активно" if target in active else ""],
                )
                address = origin
                mentions = [ledger.data["bindings"][bid] for bid in support.get("binding_refs", ())]
                refs = [
                    b["mention_ref"]
                    for b in mentions
                    if b["target_ref"] == target and b["source_tag"] == support["source_tag"]
                ]
                spans = snapshot.get("frontier_evidence", {}).get("mention_ranges", {})
                if len(refs) == 1 and (refs[0].startswith("tok:") or refs[0] in spans):
                    i, j = spans[refs[0]] if refs[0] in spans else map(int, refs[0].split(":")[1:])
                    address = origin[0], origin[1] + i, origin[1] + j
                    if not name.startswith("X · "):
                        child.setText(1, address[0][address[1] : address[2]])
                child.setToolTip(1, target)
                child.setData(0, Qt.UserRole, address)
            dialogue = snapshot.get("dialogue_ground", {})
            fragments = [(key, dialogue[key]) for key in ("question", "answer") if key in dialogue]
            fragments.extend(
                ("Эллипсис", piece) for piece in snapshot.get("ellipsis_ground", {}).get("fragments", ())
            )
            for kind, (ref, i, j) in fragments:
                if ref in self.driver.history:
                    raw = self.driver.history[ref][1]
                    link = QTreeWidgetItem(parent, [local_label(kind), raw[i:j], f"{ref} [{i},{j})"])
                    link.setData(0, Qt.UserRole, (raw, i, j))
            for receipt in snapshot.get("context_receipts", ()):
                branch = QTreeWidgetItem(
                    parent,
                    ["Чтение внимания", receipt["scope"], receipt["result_hash"]],
                )
                branch.setData(0, Qt.UserRole, origin)
                for row in receipt["rows"]:
                    edge = QTreeWidgetItem(
                        branch,
                        [
                            "Кандидат",
                            row.get("label", ""),
                            str(row.get("premise_support_refs", ())),
                        ],
                    )
                    context = self.adapter._binding.input_snapshot(*row["source_tag"]) or {}
                    fragment = context.get("text", "")
                    edge.setData(0, Qt.UserRole, (fragment, 0, len(fragment)))

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            return
        self.services.stop(save=True)
        super().closeEvent(event)
