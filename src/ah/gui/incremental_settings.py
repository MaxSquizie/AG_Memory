import base64
import ctypes
import os

from PySide6.QtCore import QSettings

from ah.incremental.server import Endpoint


def settings(profile="dialog"):
    return QSettings(QSettings.IniFormat, QSettings.UserScope, "AGMemory", profile)


def protected(value, encrypt):
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    raw = value.encode() if encrypt else base64.b64decode(value)
    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.addressof(buffer))
    output = Blob()
    api = ctypes.windll.crypt32
    call = api.CryptProtectData if encrypt else api.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise OSError("Не удалось открыть хранилище ключей Windows")
    try:
        result = ctypes.string_at(output.data, output.size)
        return base64.b64encode(result).decode() if encrypt else result.decode()
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(output.data))


def save(endpoint, remember, profile="dialog"):
    cfg = settings(profile)
    key = endpoint.key if remember else ""
    if key and os.name == "nt":
        key = protected(key, True)
    cfg.setValue("url", endpoint.url)
    cfg.setValue("model", endpoint.model)
    cfg.setValue("timeout", int(endpoint.timeout))
    cfg.setValue("key", key)
    cfg.setValue("remember", remember)
    cfg.sync()
    if cfg.status() != QSettings.NoError:
        raise OSError("Не удалось сохранить " + cfg.fileName())


def load(default, profile="dialog"):
    cfg = settings(profile)
    if not cfg.contains("url"):
        return default
    key = cfg.value("key", "", str)
    if key and os.name == "nt":
        key = protected(key, False)
    endpoint = Endpoint(
        cfg.value("url", "", str),
        cfg.value("model", "", str),
        key,
        int(cfg.value("timeout", 120)),
    )
    endpoint.client()
    return endpoint
