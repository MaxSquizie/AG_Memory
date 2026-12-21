import os

from PySide6.QtCore import QEventLoop, QThread
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
)

from ah.incremental.server import Endpoint, ModelSession
from ah.llm.lmstudio_client import LMStudioClientError

from . import incremental_settings


class Request(QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.error = None

    def run(self):
        try:
            self.result = self.fn()
        except (
            RuntimeError,
            ValueError,
            OSError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            self.error = exc

    def execute(self):
        loop = QEventLoop()
        self.finished.connect(loop.quit)
        self.start()
        loop.exec()
        self.wait()
        if isinstance(self.error, LMStudioClientError):
            self.error = RuntimeError(
                "Сервер не ответил корректно. Проверьте адрес, ключ, модель и время ожидания."
            )
        if self.error:
            raise self.error
        return self.result


class OnlineSelector:
    managed_exchange = True
    automatic = True

    def __init__(self, endpoint, status):
        self.session = ModelSession(endpoint)
        self.status = status
        self.calls = 0

    def select_probe(self, text, probe):
        from .incremental_view import localize

        question, _ = localize(probe.question, probe.options)
        self.calls += 1
        self.status.setText(f"Проба {self.calls} · {question}")
        from contextvars import copy_context
        context = copy_context()
        return Request(lambda: context.run(self.session.select_probe, text, probe)).execute()


class Connection(QDialog):
    def __init__(self, parent, endpoint, profile="dialog"):
        super().__init__(parent)
        self.profile = profile
        self.setWindowTitle(
            "Агент · ответы" if profile == "agent" else "Парсер · пробы"
        )
        self.setMinimumWidth(490)
        form = QFormLayout(self)
        self.url = QComboBox()
        self.url.setEditable(True)
        self.url.addItems(["http://127.0.0.1:1234", "http://127.0.0.1:8888"])
        self.url.setCurrentText(endpoint.url)
        form.addRow("Адрес сервера", self.url)
        form.addRow(
            QLabel("LM Studio · порт 1234     /     Unsloth Studio · порт 8888")
        )
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Если требуется")
        self.key.setText(endpoint.key)
        form.addRow("Ключ API", self.key)
        cfg = incremental_settings.settings(profile)
        self.remember = QCheckBox(
            "Сохранить ключ в профиле Windows (DPAPI)"
            if os.name == "nt"
            else "Сохранить ключ открытым текстом в личном конфиге"
        )
        self.remember.setChecked(cfg.value("remember", os.name == "nt", bool))
        form.addRow(self.remember)
        location = QLabel(cfg.fileName())
        location.setWordWrap(True)
        form.addRow("Конфигурация", location)
        self.model = QComboBox()
        self.model.addItem("Автоматически", "")
        if endpoint.model:
            self.model.addItem(endpoint.model, endpoint.model)
            self.model.setCurrentIndex(1)
        self.url.currentTextChanged.connect(self.reset_server)
        form.addRow("Модель", self.model)
        self.timeout = QSpinBox()
        self.timeout.setRange(1, 3600)
        self.timeout.setValue(int(endpoint.timeout))
        self.timeout.setSuffix(" с")
        form.addRow("Ожидание", self.timeout)
        self.info = QLabel("При одной активной модели выбор автоматический.")
        self.info.setWordWrap(True)
        form.addRow(self.info)
        refresh = QPushButton("Проверить подключение")
        refresh.clicked.connect(self.discover)
        save = QPushButton("Сохранить")
        save.clicked.connect(self.apply)
        form.addRow(refresh, save)

    def reset_server(self):
        self.key.clear()
        while self.model.count() > 1:
            self.model.removeItem(1)
        self.info.setText("Проверьте подключение к выбранному серверу.")

    def endpoint(self):
        return Endpoint(
            self.url.currentText().strip(),
            self.model.currentData(),
            self.key.text(),
            self.timeout.value(),
        )

    def apply(self):
        try:
            self.endpoint().client()
            incremental_settings.save(
                self.endpoint(), self.remember.isChecked(), self.profile
            )
        except (ValueError, OSError) as exc:
            self.info.setText(str(exc))
            return
        self.accept()

    def discover(self):
        self.setEnabled(False)
        self.info.setText("Проверяю…")
        endpoint = self.endpoint()
        try:
            models = Request(endpoint.models).execute()
            while self.model.count() > 1:
                self.model.removeItem(1)
            for item in models:
                self.model.addItem(item, item)
            if endpoint.model in models:
                self.model.setCurrentIndex(self.model.findData(endpoint.model))
            self.info.setText(
                "Доступных моделей · "
                + str(len(models))
                + ("   Выберите одну." if len(models) > 1 else "")
            )
        except (
            RuntimeError,
            ValueError,
            OSError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            self.info.setText(str(exc))
        finally:
            self.setEnabled(True)
