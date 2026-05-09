from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QObject, Signal, Slot


SENSOR_COUNT = 6


class CsvLoadError(Exception):
    """Friendly exception raised for user-correctable CSV problems."""


@dataclass(frozen=True)
class CsvLoadResult:
    path: str
    data: pd.DataFrame
    sensor_columns: list[str]
    row_count: int


def _header_token(value: object) -> str:
    token = str(value).strip().lower()
    token = re.sub(r"[^a-z0-9]+", "", token)
    return token


def _sensor_number(column_name: object) -> int | None:
    token = _header_token(column_name)
    patterns = (
        r"^sensor0?([1-6])$",
        r"^temp(?:erature)?0?([1-6])$",
        r"^t0?([1-6])$",
        r"^s0?([1-6])$",
        r"^ch(?:annel)?0?([1-6])$",
        r"^probe0?([1-6])$",
    )
    for pattern in patterns:
        match = re.match(pattern, token)
        if match:
            return int(match.group(1))
    return None


def _looks_like_timestamp(column_name: object) -> bool:
    token = _header_token(column_name)
    return token in {"timestamp", "time", "datetime", "date", "recordedat", "sampletime"}


def _nil_as_zero(series: pd.Series) -> pd.Series:
    cleaned = series.fillna(0)
    tokens = cleaned.astype(str).str.strip().str.lower()
    zero_tokens = {"", "nil", "nill", "none", "null", "na", "n/a", "nan", "-"}
    return cleaned.mask(tokens.isin(zero_tokens), 0)


def _timestamp_from_columns(frame: pd.DataFrame, columns: list[object]) -> pd.Series:
    date_column = next((col for col in columns if _header_token(col) == "date"), None)
    time_column = next((col for col in columns if _header_token(col) == "time"), None)

    if date_column is not None and time_column is not None:
        combined = frame[date_column].astype(str).str.strip() + " " + frame[time_column].astype(str).str.strip()
        return pd.to_datetime(combined, errors="coerce", dayfirst=True)

    timestamp_column = next((col for col in columns if _looks_like_timestamp(col)), columns[0])
    return pd.to_datetime(frame[timestamp_column], errors="coerce", dayfirst=True)


def _normalize_columns(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        raise CsvLoadError("The CSV file is empty.")

    columns = list(frame.columns)
    if len(columns) < SENSOR_COUNT + 1:
        raise CsvLoadError("The CSV must contain one timestamp column and six sensor columns.")

    date_column = next((col for col in columns if _header_token(col) == "date"), None)
    time_column = next((col for col in columns if _header_token(col) == "time"), None)
    timestamp_columns = {col for col in (date_column, time_column) if col is not None}
    if not timestamp_columns:
        timestamp_column = next((col for col in columns if _looks_like_timestamp(col)), columns[0])
        timestamp_columns.add(timestamp_column)

    sensor_map: dict[int, object] = {}

    for column in columns:
        if column in timestamp_columns:
            continue
        number = _sensor_number(column)
        if number is not None and number not in sensor_map:
            sensor_map[number] = column

    if len(sensor_map) < SENSOR_COUNT:
        candidates = [col for col in columns if col not in timestamp_columns]
        if len(candidates) < SENSOR_COUNT:
            raise CsvLoadError("Could not find six sensor temperature columns.")
        sensor_map = {index + 1: candidates[index] for index in range(SENSOR_COUNT)}

    missing = [f"Sensor {index}" for index in range(1, SENSOR_COUNT + 1) if index not in sensor_map]
    if missing:
        raise CsvLoadError(f"Missing columns: {', '.join(missing)}.")

    normalized = pd.DataFrame()
    normalized["timestamp"] = _timestamp_from_columns(frame, columns)
    if normalized["timestamp"].isna().all():
        raise CsvLoadError("The timestamp column could not be read as dates or times.")

    for index in range(1, SENSOR_COUNT + 1):
        normalized[f"Sensor {index}"] = pd.to_numeric(_nil_as_zero(frame[sensor_map[index]]), errors="coerce")

    normalized = normalized.dropna(subset=["timestamp"])
    if normalized.empty:
        raise CsvLoadError("No valid timestamp rows were found.")

    sensor_columns = [f"Sensor {index}" for index in range(1, SENSOR_COUNT + 1)]
    if normalized[sensor_columns].isna().all().any():
        bad_columns = normalized[sensor_columns].columns[normalized[sensor_columns].isna().all()].tolist()
        raise CsvLoadError(f"These sensor columns contain no numeric readings: {', '.join(bad_columns)}.")

    normalized = normalized.sort_values("timestamp").reset_index(drop=True)
    return normalized


def load_sensor_csv(file_path: str) -> CsvLoadResult:
    path = Path(file_path)
    if not path.exists():
        raise CsvLoadError("The selected CSV file no longer exists.")
    if path.suffix.lower() != ".csv":
        raise CsvLoadError("Please choose a .csv file.")

    try:
        frame = pd.read_csv(path)
    except pd.errors.EmptyDataError as exc:
        raise CsvLoadError("The CSV file is empty.") from exc
    except pd.errors.ParserError as exc:
        raise CsvLoadError("The CSV file appears to be corrupted or has an invalid format.") from exc
    except UnicodeDecodeError as exc:
        raise CsvLoadError("The CSV encoding could not be read. Please save it as UTF-8 or standard CSV.") from exc
    except OSError as exc:
        raise CsvLoadError(f"The file could not be opened: {exc}") from exc

    normalized = _normalize_columns(frame)
    sensor_columns = [f"Sensor {index}" for index in range(1, SENSOR_COUNT + 1)]
    return CsvLoadResult(str(path), normalized, sensor_columns, len(normalized))


class CsvLoaderWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, file_path: str) -> None:
        super().__init__()
        self._file_path = file_path

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(load_sensor_csv(self._file_path))
        except CsvLoadError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # pragma: no cover - final UI safety net
            self.failed.emit(f"Unexpected error while loading CSV: {exc}")
