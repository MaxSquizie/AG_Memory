from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ah.incremental.morphology import analyzer

LABELS = {
    "morphology": "морфология",
    "spelling": "написание",
    "role": "роль",
    "dialogue": "адрес ответа",
    "completeness": "полнота",
    "ellipsis": "эллипсис",
    "reference": "референция",
    "frontier_evidence": "Основания разбора",
    "context_snapshot": "Участники диалога",
    "memory_templates": "Шаблоны памяти",
    "entity_bindings": "Связи упоминаний",
    "context_receipts": "Чтения памяти",
    "TERMINAL": "На границе",
    "PENDING": "В процессе",
    "DEFER": "Отложено",
    "APPLIED": "Записано",
    "attachment": "Управляющее слово",
    "NO_DATA": "Нет морфологических вариантов",
    "NO_ANTECEDENT": "Не найдено предыдущее упоминание",
    "FRAME_MISSING": "Нет фрейма",
    "DEICTIC_REFERENCE_UNKNOWN": "Не установлен участник диалога",
    "REJECTED_CONFLICT_ADMISSION": "Зарегистрирован конфликт",
    "INTERVAL_BOUNDARY_UNKNOWN": "Не установлены границы времени",
    "EXPERIENCER": "Носитель переживания",
    "SUBJECT": "Субъект",
    "OBJECT": "Объект",
    "RECIPIENT": "Получатель",
    "SOURCE": "Источник",
    "ABSENTEE": "Отсутствующий участник",
    "LOCATION": "Место",
    "STATE": "Состояние",
    "TIME": "Время",
    "DURATION": "Длительность",
    "CAUSE": "Причина",
    "PURPOSE": "Цель",
    "TOOL": "Инструмент",
    "MATERIAL": "Материал",
    "AMOUNT": "Количество",
    "HOW-TO": "Способ",
    "nsubj": "Подлежащее",
    "obj": "Дополнение",
    "iobj": "Косвенное дополнение",
    "case": "Предлог",
    "obl": "Оборот",
    "neg": "Отрицание",
    "advmod": "Обстоятельство",
    "nmod": "Зависимое имя",
    "cop": "Связка",
    "nummod": "Количество",
    "amod": "Определение",
    "Complete without an explicit object": "Высказывание полно без явного дополнения",
    "Missing required object": "Не хватает обязательного дополнения",
    "NO_PARSE_VERIFIED": "Нет согласованного разбора",
    "PENDING_CONTROL": "Ожидается зависимое слово",
    "SLOT_UNDECIDED": "Роль не определена",
    "RULE_GAP": "Не удалось связать части предложения",
    "SCOPE_NOT_COVERED": "Структура пока не поддерживается",
    "NO_RELATION": "Связь не установлена",
    "NO_ALTERNATIVE": "Нет подходящего варианта",
    "PROBE_NO_ANSWER": "Некорректный ответ модели",
    "END_OF_TEXT": "Фрагмент не завершён",
    "AMBIGUOUS": "Осталась неоднозначность",
    "END_OF_TEXT_BOUNDARY": "Конец текста",
    "PARAGRAPH": "Конец абзаца",
    "OPEN": "Открыт",
    "ANSWERED": "Есть ответ",
    "question": "Вопрос",
    "answer": "Ответ",
}


def label(item):
    return LABELS.get(item, item)


def reasons(decision):
    codes = dict.fromkeys(i.subcode or i.code for i in decision.issues)
    if "RULE_GAP" in codes or "SCOPE_NOT_COVERED" in codes:
        codes.pop("END_OF_TEXT", None)
    if "RULE_GAP" in codes:
        codes.pop("SCOPE_NOT_COVERED", None)
    return tuple(label(code) for code in codes)


def localize(question, options):
    translations = (
        ("Which spelling fits ", "Какое написание подходит для "),
        ("Which lemma fits ", "Какая начальная форма подходит для "),
        ("Which grammatical form fits ", "Какая грамматическая форма подходит для "),
        ("Which word governs ", "От какого слова зависит "),
        ("Which question does this reply answer?", "К какому вопросу относится ответ?"),
        ("Which predicate supplies the missing head?", "Какой предикат пропущен?"),
        ("Which mention is explicitly identified by ", "К какому упоминанию относится "),
        ("Which argument structure is expressed by ", "Достаточно ли дополнений у "),
        ("Which role does ", "Какую роль играет "),
    )
    result = question
    for original, translated in translations:
        if question.startswith(original):
            result = translated + question[len(original) :]
            break
    result = (
        result.replace(" play for ", " при ")
        .replace(" at ", " на позиции ")
        .replace("Reject invalid government or incompatible case with 0.", "При нарушении управления выберите 0.")
    )
    values = []
    for option in options:
        value = label(option)
        if question.startswith(("Which lemma", "Which grammatical")):
            lemma, _, tag = option.rpartition(" (")
            value = lemma + " · " + analyzer().lat2cyr(tag.rstrip(")").replace(", ", ",")).replace(",", ", ")
        if question.startswith("Which question"):
            value = " / ".join(
                label(v.partition(" ")[0]) + v[len(v.partition(" ")[0]) :] for v in value.split(" / ")
            )
        values.append(
            value.replace(" (animacy mismatch)", " (разная одушевлённость)").replace("; source excerpt: ", " · ")
        )
    return result, values


class Diagram(QGraphicsView):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setBackgroundBrush(QBrush(QColor("#101823")))
        self.setMinimumHeight(205)

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and item.data(0) is not None:
            self.owner.describe(item.data(0))
        super().mousePressEvent(event)

    def draw(self, step, index):
        scene = self.scene()
        scene.clear()
        reading = step.decision.reading
        roles = dict(step.decision.roles)

        def caption(x, y, text, color, token=None):
            item = scene.addSimpleText(text)
            item.setBrush(QColor(color))
            item.setPos(x - item.boundingRect().width() / 2, y)
            if token is not None:
                item.setData(0, token)
                item.setCursor(Qt.PointingHandCursor)

        centers = []
        left = 12
        for i, t in enumerate(step.tokens):
            f = reading.morphology[i] if reading else None
            note = analyzer().lat2cyr(f.pos) if f and f.pos else f"Форм · {len(step.domains[i])}"
            width = max(105, self.fontMetrics().horizontalAdvance(t.surface) + 36)
            x = left + width / 2
            centers.append(x)
            root = reading and i in reading.roots
            card = scene.addRect(
                left,
                0,
                width,
                62,
                QPen(QColor("#65bbff" if i == index else "#344760"), 2 if i == index else 1),
                QBrush(QColor("#164a62" if root else "#1c2a3c")),
            )
            card.setData(0, i)
            card.setCursor(Qt.PointingHandCursor)
            caption(x, 9, t.surface, "#f2f7ff", i)
            caption(x, 34, note, "#8acaff" if root else "#9cb3cc", i)
            left += width + 14
        candidates = reading.arcs if reading else (a for a in step.arcs if index in (a.head, a.dependent))
        arcs = sorted(
            {(a.head, a.dependent, a.label) for a in candidates},
            key=lambda a: (abs(a[0] - a[1]), a),
        )
        lanes = []
        for head, dep, kind in arcs:
            x, y = centers[head], centers[dep]
            x += 16 if x < y else -16
            low, high = sorted((x, y))
            level = next(
                (k for k, lane in enumerate(lanes) if all(high < a - 10 or low > b + 10 for a, b in lane)),
                len(lanes),
            )
            if level == len(lanes):
                lanes.append([])
            lanes[level].append((low, high))
            top = -34 - level * 35
            color = (
                "#70849e"
                if not reading
                else "#63dbbb"
                if kind == "nsubj"
                else "#efbc76"
                if kind == "obj"
                else "#a5baff"
            )
            pen = QPen(QColor(color), 1.6)
            path = QPainterPath()
            path.moveTo(x, -2)
            path.lineTo(x, top + 9)
            direction = 9 if x < y else -9
            path.quadTo(x, top, x + direction, top)
            path.lineTo(y - direction, top)
            path.quadTo(y, top, y, top + 9)
            path.lineTo(y, -3)
            scene.addPath(path, pen)
            for dx in (-5, 5):
                scene.addLine(y, -3, y + dx, -10, pen)
            caption((x + y) / 2, top - 21, label(roles.get(dep, kind)), color)
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-16, -18, 16, 18))
        self.ensureVisible(centers[index] - 45, -40, 90, 104, 10, 10)


class Inspector(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        self.fragments = QComboBox()
        self.fragments.setToolTip("Выберите фрагмент из истории диалога")
        self.fragments.setMinimumContentsLength(18)
        self.fragments.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fragments.setPlaceholderText("Разбор появится после отправки текста")
        self.fragments.currentIndexChanged.connect(self.choose)
        layout.addWidget(self.fragments)
        self.diagram = Diagram(self)
        layout.addWidget(self.diagram, 1)
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setToolTip("Передвигайте для пошагового разбора")
        self.slider.valueChanged.connect(self.render)
        self.progress = QLabel()
        for delta in (-1, 1):
            button = QPushButton("‹" if delta < 0 else "›")
            button.setFixedWidth(40)
            button.clicked.connect(lambda _, d=delta: self.slider.setValue(self.slider.value() + d))
            row.addWidget(button)
            if delta < 0:
                row.addWidget(self.slider, 1)
        row.addWidget(self.progress)
        layout.addLayout(row)
        self.summary = QLabel("Выберите слово на схеме, чтобы увидеть его формы и связи.")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        layout.addWidget(self.summary)
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setPlaceholderText("Здесь будут варианты pymorphy, выбранная форма и ответы на пробы.")
        layout.addWidget(self.details, 1)
        self.groups = []
        self.references = {}
        self.slider.setEnabled(False)

    def append(self, text, steps):
        group = []
        for step in steps:
            group.append(step)
            if step.boundary:
                _, i, j = step.decision.source
                self.groups.append(group)
                self.fragments.addItem(f"{len(self.groups)}   ·   " + text[i:j].replace("\n", " "))
                group = []
        self.fragments.setCurrentIndex(len(self.groups) - 1)

    def choose(self, i):
        if i < 0:
            return
        self.steps = self.groups[i]
        self.slider.setEnabled(True)
        self.slider.setRange(0, len(self.steps) - 1)
        self.slider.setValue(len(self.steps) - 1)
        self.render()

    def probes(self, step):
        decision = step.decision
        return (*decision.probes, *self.references.get(decision.source, ())) if step.boundary else decision.probes

    def render(self):
        n = self.slider.value()
        step = self.steps[n]
        self.progress.setText(f"{n + 1} / {len(self.steps)}")
        d = step.decision
        stage = "Конец фрагмента" if step.boundary else "Префикс"
        if not d.reading:
            stage += " · связи выбранного слова"
        self.summary.setToolTip(
            "Выберите слово, чтобы увидеть его возможные связи. Все пары доступны в диагностике."
            if not d.reading
            else ""
        )
        self.summary.setText(
            f"{stage}   ·   Разборов {d.readings}   ·   Проб {len(self.probes(step))}"
            + "".join("   ·   " + reason for reason in reasons(d))
        )
        self.describe(next(iter(d.reading.roots), 0) if d.reading else len(step.tokens) - 1)

    def describe(self, index):
        step = self.steps[self.slider.value()]
        self.diagram.draw(step, index)
        d = step.decision
        token = step.tokens[index]
        rows = [f"{token.surface}    ·    позиции {token.start}–{token.end}", ""]
        for f in step.domains[index]:
            mark = "✓" if d.reading and d.reading.morphology[index] == f else "•"
            tags = analyzer().lat2cyr(",".join(sorted(f.grammemes))).replace(",", ", ")
            form = (f.correction + " → " if f.correction else "") + f.lemma
            rows.append(f"{mark}  {form}   ·   {tags}" + ("   ·   прогноз" if f.source == "predicted" else ""))
        if not d.reading:
            related = dict.fromkeys(
                (a.head, a.dependent, a.label) for a in step.arcs if index in (a.head, a.dependent)
            )
            if related:
                rows.extend(["", "Кандидаты до проверки всего фрагмента"])
                rows.extend(
                    f"{step.tokens[h].surface} → {step.tokens[k].surface}   ·   {label(rel)}"
                    for h, k, rel in related
                )
            elif step.boundary:
                rows.extend(["", "Для слова не найдено допустимых пар."])
        if d.reading:
            rows.append("")
            for arc in d.reading.arcs:
                if index in (arc.head, arc.dependent):
                    rows.append(
                        f"{step.tokens[arc.head].surface} → {step.tokens[arc.dependent].surface}   ·   {label(arc.label)}"
                    )
        for probe in self.probes(step):
            q, opts = localize(probe.question, probe.options)
            reply = probe.responses[-1]
            choice = (
                opts[int(reply) - 1]
                if reply in map(str, range(1, len(opts) + 1))
                else {"?": "Неясно", "0": "Ни один"}.get(reply, "Нет ответа")
            )
            rows.extend(["", q, "Выбор · " + choice])
            if choice == "Нет ответа":
                rows.append("Получено · " + repr(reply[:160]))
        self.details.setPlainText("\n".join(rows))
