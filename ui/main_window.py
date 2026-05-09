from __future__ import annotations

from pathlib import Path

import pandas as pd
from PySide6.QtCore import QDateTime, QThread, Qt
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from services.csv_loader import CsvLoaderWorker, CsvLoadResult, SENSOR_COUNT
from services.serial_reader import DEFAULT_BAUD_RATE, SERIAL_PORTS, SerialReaderWorker
from utils.resources import resource_path
from utils.settings import AppSettings
from widgets.chart_widget import ChartWidget, SENSOR_COLORS


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Vebix Automation")
        self.setWindowIcon(QIcon(resource_path("assets/vebix_logo.ico")))
        self.setAcceptDrops(True)

        self._settings = AppSettings()
        self._raw_data: pd.DataFrame | None = None
        self._data: pd.DataFrame | None = None
        self._file_path = ""
        self._thread: QThread | None = None
        self._worker: CsvLoaderWorker | None = None
        self._serial_thread: QThread | None = None
        self._serial_worker: SerialReaderWorker | None = None
        self._serial_source = ""
        self._mode = "combined"
        self._syncing_time_controls = False
        self._time_range_enabled = False

        self._sensor_checks: dict[str, QCheckBox] = {}
        self._stat_labels: dict[str, QLabel] = {}

        self._build_ui()
        self._apply_style()
        self.resize(self._settings.window_size())
        state = self._settings.window_state()
        if not state.isEmpty():
            self.restoreState(state)

        last_file = self._settings.last_file()
        self._reload_button.setEnabled(bool(last_file))
        self._update_action_state(False)

    def _build_ui(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = self._build_sidebar()
        root.addWidget(sidebar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(18, 14, 18, 14)
        content_layout.setSpacing(12)

        self._toolbar = self._build_toolbar()
        content_layout.addWidget(self._toolbar)

        self._chart = ChartWidget()
        self._chart.hoverChanged.connect(self._set_hover_text)
        content_layout.addWidget(self._chart, stretch=1)

        self._range_toolbar = self._build_range_toolbar()
        self._range_toolbar.setVisible(False)
        content_layout.addWidget(self._range_toolbar)

        self._stats_panel = self._build_stats_panel()
        content_layout.addWidget(self._stats_panel)

        root.addWidget(content, stretch=1)
        self.setCentralWidget(central)

        status = QStatusBar()
        status.setSizeGripEnabled(False)
        self.setStatusBar(status)
        self._set_status("Ready")

    def _build_sidebar(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName("SidebarScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setFixedWidth(336)
        scroll.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(320)
        sidebar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(20, 18, 20, 14)
        layout.setSpacing(10)

        logo = QLabel()
        logo.setObjectName("AppLogo")
        logo.setFixedSize(40, 40)
        logo_pixmap = QPixmap(resource_path("assets/vebix_logo.jpg"))
        if not logo_pixmap.isNull():
            logo.setPixmap(logo_pixmap.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)

        brand = QLabel("Vebix Automation")
        brand.setObjectName("AppBrand")
        brand.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        title = QLabel("SensorDesk")
        title.setObjectName("AppTitle")
        subtitle = QLabel("Thermal Sensor Monitor")
        subtitle.setObjectName("AppSubtitle")
        brand.setMinimumHeight(20)
        title.setMinimumHeight(42)
        subtitle.setMinimumHeight(20)
        title.setWordWrap(True)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(10)
        brand_row.addWidget(logo)
        brand_row.addWidget(brand, stretch=1)
        layout.addLayout(brand_row)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        self._load_button = QPushButton("Load CSV")
        self._reload_button = QPushButton("Reload File")
        self._export_png_button = QPushButton("Export Chart PNG")
        self._export_csv_button = QPushButton("Export Filtered CSV")

        self._load_button.clicked.connect(self._choose_csv)
        self._reload_button.clicked.connect(self._reload_csv)
        self._export_png_button.clicked.connect(self._export_png)
        self._export_csv_button.clicked.connect(self._export_csv)

        for button in (self._load_button, self._reload_button, self._export_png_button, self._export_csv_button):
            button.setMinimumHeight(38)
            layout.addWidget(button)

        layout.addSpacing(8)
        serial_title = QLabel("Serial Input")
        serial_title.setObjectName("SectionTitle")
        layout.addWidget(serial_title)

        self._serial_port_combo = QComboBox()
        self._serial_port_combo.addItems(SERIAL_PORTS)
        default_port_index = self._serial_port_combo.findText("COM6")
        self._serial_port_combo.setCurrentIndex(default_port_index if default_port_index >= 0 else 0)
        self._serial_port_combo.setMinimumHeight(34)

        baud_label = QLabel(f"Baud rate: {DEFAULT_BAUD_RATE}")
        baud_label.setObjectName("FormLabel")

        serial_row = QHBoxLayout()
        self._start_serial_button = QPushButton("Start Serial")
        self._stop_serial_button = QPushButton("Stop Serial")
        self._start_serial_button.setMinimumHeight(34)
        self._stop_serial_button.setMinimumHeight(34)
        self._start_serial_button.clicked.connect(self._start_serial)
        self._stop_serial_button.clicked.connect(self._stop_serial)
        serial_row.addWidget(self._start_serial_button)
        serial_row.addWidget(self._stop_serial_button)

        layout.addWidget(self._serial_port_combo)
        layout.addWidget(baud_label)
        layout.addLayout(serial_row)

        layout.addSpacing(8)
        sensor_title = QLabel("Sensors")
        sensor_title.setObjectName("SectionTitle")
        layout.addWidget(sensor_title)

        for index in range(1, SENSOR_COUNT + 1):
            name = f"Sensor {index}"
            check = QCheckBox(name)
            check.setChecked(True)
            check.setStyleSheet(f"QCheckBox::indicator:checked {{ background: {SENSOR_COLORS[name]}; border-color: {SENSOR_COLORS[name]}; }}")
            check.stateChanged.connect(self._selection_changed)
            self._sensor_checks[name] = check
            layout.addWidget(check)

        row = QHBoxLayout()
        select_all = QPushButton("Select All Sensors")
        clear_all = QPushButton("Clear Sensors")
        select_all.setMinimumHeight(34)
        clear_all.setMinimumHeight(34)
        select_all.clicked.connect(lambda: self._set_all_sensors(True))
        clear_all.clicked.connect(lambda: self._set_all_sensors(False))
        row.addWidget(select_all)
        row.addWidget(clear_all)
        layout.addLayout(row)

        layout.addSpacing(4)

        self._sample_rate_combo = QComboBox()
        for label, interval_ms in (
            ("1 Hz", 1000),
            ("1 sample / 5 sec", 5000),
            ("1 sample / 10 sec", 10000),
            ("1 sample / 30 sec", 30000),
            ("1 sample / min", 60000),
            ("1 sample / 5 min", 300000),
            ("1 sample / 15 min", 900000),
            ("1 sample / hour", 3600000),
        ):
            self._sample_rate_combo.addItem(label, interval_ms)
        self._alarm_spin = QDoubleSpinBox()
        self._alarm_spin.setRange(-100.0, 500.0)
        self._alarm_spin.setDecimals(1)
        self._alarm_spin.setSuffix(" C")
        self._alarm_spin.setValue(75.0)
        self._alarm_spin.setAccelerated(True)
        self._load_acquisition_settings()

        self._sample_rate_combo.setMinimumWidth(180)
        self._sample_rate_combo.setMinimumHeight(34)
        for control in (self._alarm_spin,):
            control.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            control.setMinimumWidth(180)
            control.setMinimumHeight(34)

        for label_text, control in (
            ("Sample rate", self._sample_rate_combo),
            ("Alarm limit", self._alarm_spin),
        ):
            label = QLabel(label_text)
            label.setObjectName("FormLabel")
            layout.addWidget(label)
            layout.addWidget(control)

        self._sample_rate_combo.currentIndexChanged.connect(self._apply_acquisition_settings)
        self._alarm_spin.valueChanged.connect(self._apply_acquisition_settings)

        layout.addStretch(1)
        scroll.setWidget(sidebar)
        return scroll

    def _build_range_toolbar(self) -> QFrame:
        toolbar = QFrame()
        toolbar.setObjectName("RangeToolbar")
        toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(toolbar)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        title = QLabel("Time Range")
        title.setObjectName("SectionTitle")
        self._start_time_edit = QDateTimeEdit()
        self._end_time_edit = QDateTimeEdit()
        for editor in (self._start_time_edit, self._end_time_edit):
            editor.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            editor.setCalendarPopup(True)
            editor.setMinimumHeight(34)
            editor.setMinimumWidth(190)

        reset_button = QPushButton("Reset Range")
        reset_button.setMinimumHeight(34)
        reset_button.clicked.connect(self._reset_time_range)

        self._start_time_edit.dateTimeChanged.connect(self._time_range_changed)
        self._end_time_edit.dateTimeChanged.connect(self._time_range_changed)

        layout.addWidget(title)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Start"))
        layout.addWidget(self._start_time_edit)
        layout.addWidget(QLabel("End"))
        layout.addWidget(self._end_time_edit)
        layout.addWidget(reset_button)
        layout.addStretch(1)
        return toolbar

    def _build_toolbar(self) -> QFrame:
        toolbar = QFrame()
        toolbar.setObjectName("TopToolbar")
        layout = QHBoxLayout(toolbar)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        self._view_group = QButtonGroup(self)
        self._view_group.setExclusive(True)
        buttons = [
            ("Combined View", "combined"),
            ("Separate View", "separate"),
        ]
        for label, mode in buttons:
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, selected_mode=mode: self._set_mode(selected_mode))
            self._view_group.addButton(button)
            layout.addWidget(button)
            if mode == self._mode:
                button.setChecked(True)

        layout.addStretch(1)
        self._file_label = QLabel("No file loaded")
        self._file_label.setObjectName("FileLabel")
        self._file_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._file_label, stretch=1)
        return toolbar

    def _build_stats_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("StatsPanel")
        layout = QGridLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setHorizontalSpacing(18)
        layout.setVerticalSpacing(8)

        headers = ["Sensor", "Min", "Max", "Average", "Latest", "Rows"]
        for column, header in enumerate(headers):
            label = QLabel(header)
            label.setObjectName("StatsHeader")
            layout.addWidget(label, 0, column)

        for row in range(1, SENSOR_COUNT + 1):
            sensor = f"Sensor {row}"
            name = QLabel(sensor)
            name.setStyleSheet(f"color: {SENSOR_COLORS[sensor]}; font-weight: 700;")
            layout.addWidget(name, row, 0)
            for column, field in enumerate(("min", "max", "avg", "latest", "rows"), start=1):
                label = QLabel("-")
                label.setObjectName("StatsValue")
                key = f"{sensor}:{field}"
                self._stat_labels[key] = label
                layout.addWidget(label, row, column)

        return panel

    def _load_acquisition_settings(self) -> None:
        interval_ms = int(self._settings.value("acquisition/sample_interval_ms", 1000))
        index = self._sample_rate_combo.findData(interval_ms)
        self._sample_rate_combo.setCurrentIndex(index if index >= 0 else 0)
        self._alarm_spin.setValue(float(self._settings.value("acquisition/alarm_limit_c", 75.0)))

    def _save_acquisition_settings(self) -> None:
        self._settings.set_value("acquisition/sample_interval_ms", self._sample_interval_ms())
        self._settings.set_value("acquisition/alarm_limit_c", self._alarm_spin.value())

    def _selected_sensors(self) -> list[str]:
        return [name for name, check in self._sensor_checks.items() if check.isChecked()]

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._chart.set_mode(mode)
        messages = {
            "combined": "Combined view",
            "separate": "Separate view",
        }
        self._set_status(messages.get(mode, "View updated"))

    def _apply_acquisition_settings(self) -> None:
        if self._raw_data is None:
            return
        self._data = self._process_data(self._raw_data)
        self._chart.set_data(self._data)
        self._chart.set_selected_sensors(self._selected_sensors())
        self._update_stats()
        rows = len(self._data) if self._data is not None else 0
        self._set_status(f"{rows:,} displayed rows at {self._sample_rate_label()}")

    def _process_data(self, data: pd.DataFrame) -> pd.DataFrame:
        processed = data.copy()
        if self._time_range_enabled:
            start = self._qdatetime_to_timestamp(self._start_time_edit.dateTime())
            end = self._qdatetime_to_timestamp(self._end_time_edit.dateTime())
            processed = processed[(processed["timestamp"] >= start) & (processed["timestamp"] <= end)]

        interval_ms = self._sample_interval_ms()
        if interval_ms > 1 and len(processed) > 1:
            start = processed["timestamp"].min()
            elapsed_ms = (processed["timestamp"] - start).dt.total_seconds().mul(1000)
            buckets = elapsed_ms.floordiv(interval_ms).astype("int64")
            processed = processed.assign(
                timestamp=start + pd.to_timedelta(buckets * interval_ms, unit="ms")
            ).groupby("timestamp", as_index=False).mean(numeric_only=True)
        return processed

    def _sample_interval_ms(self) -> int:
        value = self._sample_rate_combo.currentData()
        return int(value) if value is not None else 1000

    def _sample_rate_label(self) -> str:
        return self._sample_rate_combo.currentText()

    def _time_range_changed(self) -> None:
        if self._syncing_time_controls or self._raw_data is None:
            return

        start = self._start_time_edit.dateTime()
        end = self._end_time_edit.dateTime()
        if start > end:
            sender = self.sender()
            self._syncing_time_controls = True
            if sender is self._start_time_edit:
                self._end_time_edit.setDateTime(start)
            else:
                self._start_time_edit.setDateTime(end)
            self._syncing_time_controls = False

        self._apply_acquisition_settings()

    def _reset_time_range(self) -> None:
        if self._raw_data is None:
            return
        self._set_time_range_bounds(self._raw_data)
        self._apply_acquisition_settings()

    def _set_time_range_bounds(self, data: pd.DataFrame) -> None:
        if data.empty:
            return
        self._sync_time_range_bounds(data, reset_selection=True)

    def _sync_time_range_bounds(self, data: pd.DataFrame, reset_selection: bool) -> None:
        if data.empty:
            return
        follow_start = self._start_time_edit.dateTime() == self._start_time_edit.minimumDateTime()
        follow_end = self._end_time_edit.dateTime() == self._end_time_edit.maximumDateTime()
        start = self._timestamp_to_qdatetime(data["timestamp"].min())
        end = self._timestamp_to_qdatetime(data["timestamp"].max())
        self._syncing_time_controls = True
        for editor in (self._start_time_edit, self._end_time_edit):
            editor.setMinimumDateTime(start)
            editor.setMaximumDateTime(end)
        if reset_selection or follow_start:
            self._start_time_edit.setDateTime(start)
        if reset_selection or follow_end:
            self._end_time_edit.setDateTime(end)
        self._syncing_time_controls = False

    def _timestamp_to_qdatetime(self, value: pd.Timestamp) -> QDateTime:
        stamp = pd.Timestamp(value)
        return QDateTime.fromString(stamp.strftime("%Y-%m-%d %H:%M:%S"), "yyyy-MM-dd HH:mm:ss")

    def _qdatetime_to_timestamp(self, value: QDateTime) -> pd.Timestamp:
        return pd.Timestamp(value.toPython())

    def _selection_changed(self) -> None:
        selected = self._selected_sensors()
        self._chart.set_selected_sensors(selected)
        self._update_stats()

    def _set_all_sensors(self, checked: bool) -> None:
        for check in self._sensor_checks.values():
            check.blockSignals(True)
            check.setChecked(checked)
            check.blockSignals(False)
        self._selection_changed()

    def _choose_csv(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Sensor CSV",
            self._settings.last_folder(),
            "CSV files (*.csv);;All files (*.*)",
        )
        if file_path:
            self._start_load(file_path)

    def _reload_csv(self) -> None:
        file_path = self._file_path or self._settings.last_file()
        if file_path:
            self._start_load(file_path)

    def _start_load(self, file_path: str) -> None:
        if self._thread is not None:
            QMessageBox.information(self, "Vebix Automation", "A CSV file is already loading.")
            return
        if self._serial_thread is not None:
            self._stop_serial()

        self._set_busy(True)
        self._set_status(f"Loading {Path(file_path).name}...")
        self._thread = QThread(self)
        self._worker = CsvLoaderWorker(file_path)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._load_finished)
        self._worker.failed.connect(self._load_failed)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.failed.connect(self._worker.deleteLater)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def _load_finished(self, result: CsvLoadResult) -> None:
        self._raw_data = result.data
        self._serial_source = ""
        self._time_range_enabled = True
        self._range_toolbar.setVisible(True)
        self._set_time_range_bounds(result.data)
        self._data = self._process_data(result.data)
        self._file_path = result.path
        self._settings.set_last_file(result.path)
        self._settings.set_last_folder(str(Path(result.path).parent))
        self._file_label.setText(Path(result.path).name)
        self._reload_button.setEnabled(True)
        self._chart.set_data(self._data)
        self._chart.set_selected_sensors(self._selected_sensors())
        self._update_stats()
        self._set_status(f"Loaded {result.row_count:,} raw rows from {Path(result.path).name}; displaying {len(self._data):,} samples at {self._sample_rate_label()}")

    def _start_serial(self) -> None:
        if self._thread is not None:
            QMessageBox.information(self, "Serial Input", "Wait for the CSV file to finish loading first.")
            return
        if self._serial_thread is not None:
            QMessageBox.information(self, "Serial Input", "Serial reading is already running.")
            return

        port = self._serial_port_combo.currentText()
        sensor_columns = [f"Sensor {index}" for index in range(1, SENSOR_COUNT + 1)]
        self._raw_data = pd.DataFrame(columns=["timestamp", *sensor_columns])
        self._data = self._raw_data.copy()
        self._file_path = ""
        self._serial_source = f"{port} @ {DEFAULT_BAUD_RATE}"
        self._time_range_enabled = False
        self._range_toolbar.setVisible(False)
        self._file_label.setText(self._serial_source)
        self._chart.set_data(self._data)
        self._chart.set_selected_sensors(self._selected_sensors())
        self._update_stats()

        self._serial_thread = QThread(self)
        self._serial_worker = SerialReaderWorker(port, DEFAULT_BAUD_RATE)
        self._serial_worker.moveToThread(self._serial_thread)
        self._serial_thread.started.connect(self._serial_worker.run)
        self._serial_worker.sample_received.connect(self._serial_sample_received)
        self._serial_worker.failed.connect(self._serial_failed)
        self._serial_worker.stopped.connect(self._serial_thread.quit)
        self._serial_worker.stopped.connect(self._serial_worker.deleteLater)
        self._serial_thread.finished.connect(self._serial_cleanup)
        self._serial_thread.start()
        self._update_action_state(False)
        self._set_status(f"Reading serial data from {self._serial_source}")

    def _stop_serial(self) -> None:
        if self._serial_worker is not None:
            self._serial_worker.stop()
        elif self._serial_thread is not None:
            self._serial_thread.quit()

    def _serial_sample_received(self, sample: object) -> None:
        if not isinstance(sample, dict):
            return
        row = pd.DataFrame([sample])
        if self._raw_data is None or self._raw_data.empty:
            self._raw_data = row
            self._time_range_enabled = True
            self._range_toolbar.setVisible(True)
            self._set_time_range_bounds(self._raw_data)
        else:
            self._raw_data = pd.concat([self._raw_data, row], ignore_index=True)
            self._sync_time_range_bounds(self._raw_data, reset_selection=False)
        self._apply_acquisition_settings()
        self._update_action_state(False)

    def _serial_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Serial Input", message)
        self._set_status("Serial input stopped")

    def _serial_cleanup(self) -> None:
        if self._serial_thread is not None:
            self._serial_thread.deleteLater()
        self._serial_worker = None
        self._serial_thread = None
        self._update_action_state(False)
        if self._serial_source:
            self._set_status(f"Stopped serial input from {self._serial_source}")

    def _load_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Could not load CSV", message)
        self._set_status("CSV load failed")

    def _cleanup_thread(self) -> None:
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None
        self._update_action_state(False)

    def _set_busy(self, busy: bool) -> None:
        self._update_action_state(busy)

    def _update_action_state(self, busy: bool) -> None:
        has_data = self._data is not None and not self._data.empty
        has_reload_target = bool(self._file_path or self._settings.last_file())
        serial_running = self._serial_thread is not None
        self._load_button.setEnabled(not busy and not serial_running)
        self._reload_button.setEnabled(not busy and not serial_running and has_reload_target)
        self._serial_port_combo.setEnabled(not busy and not serial_running)
        self._start_serial_button.setEnabled(not busy and not serial_running)
        self._stop_serial_button.setEnabled(serial_running)
        self._export_png_button.setEnabled(not busy and has_data)
        self._export_csv_button.setEnabled(not busy and has_data)

    def _update_stats(self) -> None:
        selected = set(self._selected_sensors())
        alarm_limit = self._alarm_spin.value()
        for sensor in self._sensor_checks:
            active = self._data is not None and sensor in selected
            values = self._data[sensor] if active else None
            latest_value = values.dropna().iloc[-1] if values is not None and not values.dropna().empty else None
            stats = {
                "min": f"{values.min(skipna=True):.2f} C" if values is not None else "-",
                "max": f"{values.max(skipna=True):.2f} C" if values is not None else "-",
                "avg": f"{values.mean(skipna=True):.2f} C" if values is not None else "-",
                "latest": f"{latest_value:.2f} C" if latest_value is not None else "-",
                "rows": f"{len(values):,}" if values is not None else "-",
            }
            for field, text in stats.items():
                label = self._stat_labels[f"{sensor}:{field}"]
                label.setText(text)
                if field == "latest" and latest_value is not None and latest_value >= alarm_limit:
                    label.setProperty("alarm", True)
                else:
                    label.setProperty("alarm", False)
                label.style().unpolish(label)
                label.style().polish(label)

    def _export_png(self) -> None:
        if self._data is None or self._data.empty:
            QMessageBox.information(self, "Export PNG", "Load a CSV file or start serial input before exporting a chart.")
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Export Chart PNG", self._settings.last_folder(), "PNG image (*.png)")
        if not file_path:
            return
        if not file_path.lower().endswith(".png"):
            file_path += ".png"
        try:
            self._chart.export_png(file_path)
            self._set_status(f"Exported chart to {Path(file_path).name}")
        except Exception as exc:
            QMessageBox.warning(self, "Export PNG failed", str(exc))

    def _export_csv(self) -> None:
        if self._data is None or self._data.empty:
            QMessageBox.information(self, "Export CSV", "Load a CSV file or start serial input before exporting data.")
            return
        selected = self._selected_sensors()
        if not selected:
            QMessageBox.information(self, "Export CSV", "Select at least one sensor before exporting.")
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Export Sensor Data", self._settings.last_folder(), "CSV files (*.csv)")
        if not file_path:
            return
        if not file_path.lower().endswith(".csv"):
            file_path += ".csv"
        try:
            self._data[["timestamp", *selected]].to_csv(file_path, index=False)
            self._set_status(f"Exported filtered data to {Path(file_path).name}")
        except OSError as exc:
            QMessageBox.warning(self, "Export CSV failed", str(exc))

    def _set_hover_text(self, text: str) -> None:
        if text:
            self._set_status(text)

    def _set_status(self, message: str) -> None:
        self.statusBar().showMessage(message)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".csv"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            file_path = url.toLocalFile()
            if file_path.lower().endswith(".csv"):
                self._start_load(file_path)
                return

    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_serial()
        if self._serial_thread is not None:
            self._serial_thread.quit()
            self._serial_thread.wait(1500)
        self._settings.set_window_size(self.size())
        self._settings.set_window_state(self.saveState())
        self._save_acquisition_settings()
        super().closeEvent(event)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background: #f4f7fb;
                color: #1f2937;
                font-family: "Segoe UI";
                font-size: 10pt;
            }
            #SidebarScroll {
                background: #ffffff;
                border-right: 1px solid #d8e0ea;
            }
            #SidebarScroll QScrollBar:vertical {
                background: #eef3f8;
                width: 10px;
                margin: 0px;
            }
            #SidebarScroll QScrollBar::handle:vertical {
                background: #94a3b8;
                border-radius: 5px;
                min-height: 32px;
            }
            #SidebarScroll QScrollBar::add-line:vertical,
            #SidebarScroll QScrollBar::sub-line:vertical {
                height: 0px;
            }
            #Sidebar {
                background: #ffffff;
                border-right: 0px;
            }
            #AppBrand {
                color: #0f5f8f;
                font-size: 10pt;
                font-weight: 800;
                letter-spacing: 0px;
            }
            #AppTitle {
                font-size: 23pt;
                font-weight: 800;
                color: #0f3a5f;
            }
            #AppSubtitle, #FileLabel {
                color: #64748b;
            }
            #SectionTitle {
                color: #0f172a;
                font-weight: 700;
                margin-top: 8px;
            }
            #FormLabel {
                color: #475569;
                font-size: 9pt;
                font-weight: 700;
                margin-top: 4px;
            }
            QPushButton {
                background: #0f5f8f;
                border: 1px solid #0b527d;
                border-radius: 8px;
                color: #ffffff;
                padding: 8px 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #0b73ad;
                border-color: #0284c7;
            }
            QPushButton:pressed, QPushButton:checked {
                background: #063f60;
                border-color: #063f60;
            }
            QPushButton:disabled {
                background: #e2e8f0;
                color: #94a3b8;
                border-color: #cbd5e1;
            }
            QCheckBox {
                spacing: 9px;
                min-height: 24px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1px solid #94a3b8;
                background: #ffffff;
            }
            #TopToolbar, #StatsPanel, #ChartFrame {
                background: #ffffff;
                border: 1px solid #d8e0ea;
                border-radius: 8px;
            }
            #StatsHeader {
                color: #64748b;
                font-weight: 700;
            }
            #StatsValue {
                color: #1e293b;
            }
            #StatsValue[alarm="true"] {
                color: #b91c1c;
                font-weight: 800;
            }
            QComboBox, QDateTimeEdit, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 7px;
                color: #1e293b;
                min-height: 30px;
                padding: 4px 24px 4px 8px;
            }
            QComboBox:focus, QDateTimeEdit:focus, QDoubleSpinBox:focus {
                border-color: #0ea5e9;
            }
            #RangeToolbar {
                background: #ffffff;
                border: 1px solid #d8e0ea;
                border-radius: 8px;
            }
            QStatusBar {
                background: #ffffff;
                color: #475569;
                border-top: 1px solid #d8e0ea;
            }
            """
        )
