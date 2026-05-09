from __future__ import annotations

import re

import pandas as pd
from PySide6.QtCore import QObject, Signal, Slot

from services.csv_loader import SENSOR_COUNT


DEFAULT_BAUD_RATE = 115200
SERIAL_PORTS = [f"COM{index}" for index in range(1, 7)]


class SerialReadError(Exception):
    """Friendly exception raised for serial connection or parsing problems."""


def _reading_value(token: str) -> float | None:
    value = token.strip()
    for separator in ("=", ":"):
        if separator in value:
            value = value.split(separator, 1)[1].strip()
            break

    lowered = value.lower()
    if lowered in {"", "nil", "nill", "none", "null", "na", "n/a", "nan", "-"}:
        return 0.0

    match = re.search(r"[-+]?\d+(?:\.\d+)?", value)
    if not match:
        return None
    return float(match.group(0))


def _labeled_readings(tokens: list[str]) -> list[float] | None:
    channel_values: dict[int, float] = {}
    for token in tokens:
        match = re.match(r"^(?:ch(?:annel)?|sensor|s)\s*0?([1-6])\s*[:=]\s*(.+)$", token.strip(), flags=re.IGNORECASE)
        if not match:
            continue
        channel = int(match.group(1))
        value = _reading_value(match.group(2))
        if value is not None:
            channel_values[channel] = value

    if len(channel_values) != SENSOR_COUNT:
        return None
    return [channel_values[index] for index in range(1, SENSOR_COUNT + 1)]


def parse_serial_sample(line: str) -> dict[str, object] | None:
    tokens = [token for token in re.split(r"[,;\s]+", line.strip()) if token]
    if len(tokens) < SENSOR_COUNT:
        return None

    timestamp: pd.Timestamp | None = None
    reading_tokens = tokens
    if len(tokens) >= SENSOR_COUNT + 2:
        parsed_timestamp = pd.to_datetime(f"{tokens[0]} {tokens[1]}", errors="coerce", dayfirst=True)
        if pd.notna(parsed_timestamp):
            timestamp = pd.Timestamp(parsed_timestamp)
            reading_tokens = tokens[2:]

    readings = _labeled_readings(reading_tokens)
    if readings is None:
        readings = []
        for token in reading_tokens:
            value = _reading_value(token)
            if value is not None:
                readings.append(value)
            if len(readings) == SENSOR_COUNT:
                break

    if len(readings) != SENSOR_COUNT:
        return None

    sample: dict[str, object] = {"timestamp": timestamp or pd.Timestamp.now().floor("s")}
    for index, reading in enumerate(readings, start=1):
        sample[f"Sensor {index}"] = reading
    return sample


class SerialReaderWorker(QObject):
    sample_received = Signal(object)
    failed = Signal(str)
    stopped = Signal()

    def __init__(self, port: str, baud_rate: int = DEFAULT_BAUD_RATE) -> None:
        super().__init__()
        self._port = port
        self._baud_rate = baud_rate
        self._running = False
        self._serial = None

    @Slot()
    def run(self) -> None:
        try:
            try:
                import serial
            except ImportError as exc:
                raise SerialReadError("Serial support requires pyserial. Install it with: python -m pip install pyserial") from exc

            self._running = True
            with serial.Serial(self._port, self._baud_rate, timeout=1) as connection:
                self._serial = connection
                while self._running:
                    raw_line = connection.readline()
                    if not raw_line:
                        continue
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    sample = parse_serial_sample(line)
                    if sample is not None:
                        self.sample_received.emit(sample)
        except SerialReadError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Serial read failed: {exc}")
        finally:
            self._running = False
            self._serial = None
            self.stopped.emit()

    @Slot()
    def stop(self) -> None:
        self._running = False
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
