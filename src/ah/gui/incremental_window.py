import json
from dataclasses import asdict
from datetime import datetime
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QDialog,
    QDialogButtonBox,
    QListWidget,
    QLabel,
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

from ah.incremental.admission import IncrementalStore
from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import FrontierGrammar, commit_answer, commit_ellipsis, commit_frontier
from ah.incremental.reference import WorkingSet, merged_into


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
        self.window.chat.appendPlainText(label)
        row = choices.currentRow() if dialog.exec() == QDialog.Accepted else 0
        self.window.chat.appendPlainText("Выбор · " + choices.item(row).text())
        dialog.deleteLater()
        return row

    def select_options(self, text, question, options):
        row = self.choose(text + "\n" + question, [f"{i}. {item}" for i, item in enumerate(options, 1)])
        return str(row - 1) if row else "?"

    def select(self, prompt):
        question, sep, tail = prompt.rpartition("closed set):\n")
        if not sep:
            return json.dumps({"outcome": "INSUFFICIENT_CONTEXT", "selected": []})
        options = [line for line in tail.split("\nTask:", 1)[0].splitlines() if ". " in line]
        row = self.choose(question.split("Candidates (schema")[0], options)
        outcome = "INSUFFICIENT_CONTEXT" if row == 0 else "NONE_FIT" if row == 1 else "ONE_SELECTED"
        return json.dumps({"outcome": outcome, "selected": [options[row - 2].split(". ")[0]] if row >= 2 else []})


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
        self.driver = Driver(self.manual)
        self.outcomes = {}
        self.reports_by_source = {}
        self.setWindowTitle("AG Memory · Инкрементальный разбор")
        self.resize(1060, 730)
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        chat = page(self.tabs, "Чат")
        chat.addWidget(QLabel(services.formalizer_status))
        self.chat = QPlainTextEdit(readOnly=True)
        chat.addWidget(self.chat, 3)
        self.status = QLabel("Нет завершённых фрагментов")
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
        self.input.setPlaceholderText("Сообщение или документ")
        chat.addWidget(self.input, 1)
        row = QHBoxLayout()
        self.speaker = QComboBox()
        self.speaker.addItems(["Пользователь", "Собеседник"])
        self.reply = QComboBox()
        self.backend = QCheckBox("Модель V7")
        send = QPushButton("Разобрать")
        send.clicked.connect(self.submit)
        for item in (self.speaker, self.reply, self.backend, send):
            row.addWidget(item)
        chat.addLayout(row)
        graph = page(self.tabs, "Граф")
        self.mode = QComboBox()
        self.mode.addItems(["Все структуры", "Только записанное", "Цепочка внимания"])
        self.mode.currentIndexChanged.connect(self.refresh)
        graph.addWidget(self.mode)
        self.graph = tree(["Состояние / роль", "Узел", "Основание"])
        self.source = QPlainTextEdit(readOnly=True)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.graph)
        split.addWidget(self.source)
        split.setStretchFactor(0, 3)
        graph.addWidget(split)
        self.graph.currentItemChanged.connect(self.locate)
        diagnostics = page(self.tabs, "Диагностика")
        diagnostics.addWidget(QLabel("Морфология → Пары → CSP → Ожидания → Пробы → Frontier → Запись"))
        self.trace = tree(["Этап", "Результат", "Основания и счётчики"])
        diagnostics.addWidget(self.trace)
        self.trace.itemDoubleClicked.connect(self.inspect)
        self.refresh()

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

    def submit(self):
        text = self.input.toPlainText()
        if not text.strip():
            return
        context = self.services.context
        actors = [context.user_ref.uid, context.self_ref.uid]
        if self.speaker.currentIndex():
            actors.reverse()
        turn = Turn(
            uuid4().hex,
            *actors,
            reply_to=self.reply.currentData(),
            time_anchor=datetime.now().astimezone().isoformat(),
        )
        self.chat.appendPlainText(self.speaker.currentText() + " · " + text)
        self.input.clear()
        try:
            steps = self.driver.process(text, turn)
            for step in steps:
                if not step.boundary:
                    continue
                try:
                    status = self.apply_step(step, text)
                except Exception as exc:
                    status = f"Ошибка · {type(exc).__name__} · {exc}"
                self.outcomes[step.decision.source] = status
                self.chat.appendPlainText(status)
                self.status.setText(status)
        except Exception as exc:
            self.status.setText(f"{type(exc).__name__} · {exc}")
        self.refresh()

    def apply_step(self, step, text):
        d = step.decision
        if d.query:
            return "Открыт вопрос · " + d.query.query.predicate.surface
        if not d.admissible:
            return "Без записи · " + ", ".join(dict.fromkeys(i.subcode or i.code for i in d.issues))
        if not self.store:
            return "Без записи · " + self.services.formalizer_status
        selector = self.adapter._selector if self.backend.isChecked() else self.manual
        args = self.store, self.adapter._binding, self.adapter._release, selector
        if d.answer:
            state, report = commit_answer(self.driver, step, *args)
        elif d.recovery:
            state, report = commit_ellipsis(self.driver, step, *args)
        else:
            try:
                FrontierGrammar(step).evidence()
            except ValueError as exc:
                return "Без записи · DEFER · " + str(exc)
            refs, reads, probes = [], [], []
            sources = [
                self.store.ledger.data["supports"][s]["source_tag"] for s in sorted(self.store.ledger.paths())
            ]
            for i, form in enumerate(d.reading.morphology):
                if (
                    not sources
                    or form.pos not in {"NPRO", "NOUN"}
                    or not any(a.dependent == i and a.label in {"nsubj", "obj", "iobj"} for a in d.reading.arcs)
                ):
                    continue
                if form.pos == "NOUN" and "Name" not in form.grammemes:
                    continue
                ws = WorkingSet(self.store, self.adapter._release, self.services.ignition, uuid4().hex, sources)
                selected, receipts, probe = ws.resolve(step, text, i, self.manual)
                refs.extend(selected)
                reads.extend(receipts)
                if probe:
                    probes.append(asdict(probe))
            state, report = commit_frontier(
                step, text, *args, references=refs, reads=reads, reference_probes=probes
            )
        self.reports_by_source[d.source] = (report, state.diagnostics)
        if report.applied:
            for uid in report.node_refs:
                self.services.ignition.seed(self.services.core.ref(uid), 1.0)
            self.services.ignition.tick(include_pacemaker=False)
        return (
            ("Записано" if report.applied else "Без записи")
            + " · "
            + report.terminal
            + " "
            + " ".join(dict.fromkeys([*report.diagnostics, *(diag.code for diag in state.diagnostics)]))
        )

    def refresh(self, *args):
        self.graph.clear()
        self.trace.clear()
        self.source.clear()
        self.reply.clear()
        self.reply.addItem("Без адреса ответа", None)
        self.reports.clear()
        for question in self.driver.questions.values():
            self.reply.addItem(
                question.state + " · " + self.driver.history[question.turn.source][1], question.turn.source
            )
        for turn, text, steps in self.driver.history.values():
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
                step.boundary or step.tokens[-1].surface,
                text[start:end],
                self.outcomes.get(d.source, "") if step.boundary else "",
            ],
        )
        row.setData(0, Qt.UserRole, address)

        def detail(title, result, data):
            child = QTreeWidgetItem(row, [title, str(result), str(data)])
            child.setToolTip(2, str(data))
            child.setData(0, Qt.UserRole, address)

        detail("Морфология", len(step.domains[-1]), [(f.lemma, sorted(f.grammemes)) for f in step.domains[-1]])
        detail("Пары", step.pair_checks, [(a.head, a.label, a.dependent, a.rule) for a in step.arcs])
        for title, metric in zip(("CSP · открытый", "CSP · закрытый"), step.metrics):
            detail(title, metric.buckets_reused, asdict(metric))
        for (kind, index), value, reason in d.exclusions:
            token = step.tokens[index]
            detail("Исключено · " + kind, token.surface, (reason, value))
            row.child(row.childCount() - 1).setData(0, Qt.UserRole, (text, token.start, token.end))
        for wait in d.expectations:
            detail("Ожидание", wait.closes_on, wait)
        for probe in d.probes:
            detail("Проба", probe.responses, probe)
        for problem in d.issues:
            detail(problem.disposition or problem.phase, problem.subcode or problem.code, problem.grounds)
        if step.boundary and d.source in self.reports_by_source:
            report, diagnostics = self.reports_by_source[d.source]
            snapshot = self.adapter._binding.input_snapshot(report.observation_id, report.version) or {}
            for probe in snapshot.get("reference_probes", ()):
                detail("Референция", probe["responses"], probe["options"])
            for diagnostic in diagnostics:
                detail("V7", diagnostic.code, diagnostic.detail)
            detail("Запись", report.terminal, report.batch_hash)
        detail("Frontier", d.admissible, f"Вариантов {d.readings} · продолжение {d.continuable}")
        if (
            step.boundary
            and self.mode.currentIndex() == 0
            and not self.outcomes.get(d.source, "").startswith("Записано")
        ):
            draft = QTreeWidgetItem(
                self.graph, ["Предварительно", text[start:end], self.outcomes.get(d.source, "")]
            )
            draft.setData(0, Qt.UserRole, address)
            for a in step.arcs:
                child = QTreeWidgetItem(
                    draft, [a.label, step.tokens[a.dependent].surface, step.tokens[a.head].surface]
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
                self.graph, [label, node.get("lexical_surface") or node.get("function_id", uid), sid]
            )
            parent.setData(0, Qt.UserRole, origin)
            parent.setToolTip(1, uid)
            for role, target in [*args.items(), *(("Операнд", u) for u in node.get("operands", ()))]:
                element = self.store._store.get_element_any_domain(target)
                name = target
                if element and getattr(element, "meta", {}).get("referential_placeholder"):
                    name = "X · " + target
                    replacement = merged_into(self.store, target)
                    if replacement:
                        name += " → " + replacement
                    trace = QTreeWidgetItem(
                        self.trace, ["X", target, str(element.meta["referential_placeholder"])]
                    )
                    trace.setData(0, Qt.UserRole, origin)
                child = QTreeWidgetItem(parent, [role, name, "Активно" if target in active else ""])
                address = origin
                mentions = [ledger.data["bindings"][bid] for bid in support.get("binding_refs", ())]
                refs = [
                    b["mention_ref"]
                    for b in mentions
                    if b["target_ref"] == target and b["source_tag"] == support["source_tag"]
                ]
                if len(refs) == 1 and refs[0].startswith("tok:"):
                    i, j = map(int, refs[0].split(":")[1:])
                    address = origin[0], origin[1] + i, origin[1] + j
                child.setData(0, Qt.UserRole, address)
            dialogue = snapshot.get("dialogue_ground", {})
            fragments = [(key, dialogue[key]) for key in ("question", "answer") if key in dialogue]
            fragments.extend(
                ("Эллипсис", piece) for piece in snapshot.get("ellipsis_ground", {}).get("fragments", ())
            )
            for kind, (ref, i, j) in fragments:
                if ref in self.driver.history:
                    raw = self.driver.history[ref][1]
                    link = QTreeWidgetItem(parent, [kind, raw[i:j], f"{ref} [{i},{j})"])
                    link.setData(0, Qt.UserRole, (raw, i, j))
            for receipt in snapshot.get("context_receipts", ()):
                branch = QTreeWidgetItem(parent, ["Чтение внимания", receipt["scope"], receipt["result_hash"]])
                branch.setData(0, Qt.UserRole, origin)
                for row in receipt["rows"]:
                    edge = QTreeWidgetItem(
                        branch, ["Кандидат", row.get("label", ""), str(row.get("premise_support_refs", ()))]
                    )
                    context = self.adapter._binding.input_snapshot(*row["source_tag"]) or {}
                    fragment = context.get("text", "")
                    edge.setData(0, Qt.UserRole, (fragment, 0, len(fragment)))

    def closeEvent(self, event):
        self.services.stop(save=True)
        super().closeEvent(event)
