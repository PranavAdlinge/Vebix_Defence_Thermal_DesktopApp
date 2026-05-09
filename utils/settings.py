from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, QSize


class AppSettings:
    def __init__(self) -> None:
        self._settings = QSettings("Vebix Automation", "Vebix Automation")

    def window_size(self) -> QSize:
        value = self._settings.value("window/size")
        if isinstance(value, QSize):
            return value
        return QSize(1360, 820)

    def set_window_size(self, size: QSize) -> None:
        self._settings.setValue("window/size", size)

    def window_state(self) -> QByteArray:
        value = self._settings.value("window/state")
        if isinstance(value, QByteArray):
            return value
        return QByteArray()

    def set_window_state(self, state: QByteArray) -> None:
        self._settings.setValue("window/state", state)

    def last_folder(self) -> str:
        value = self._settings.value("files/last_folder", str(Path.home()))
        return str(value)

    def set_last_folder(self, folder: str) -> None:
        self._settings.setValue("files/last_folder", folder)

    def last_file(self) -> str:
        return str(self._settings.value("files/last_file", ""))

    def set_last_file(self, file_path: str) -> None:
        self._settings.setValue("files/last_file", file_path)

    def value(self, key: str, default: object) -> object:
        return self._settings.value(key, default)

    def set_value(self, key: str, value: object) -> None:
        self._settings.setValue(key, value)
