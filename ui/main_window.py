from __future__ import annotations

from pathlib import Path

import pandas as pd
from PySide6.QtCore import QThread, Qt
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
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
    QSpinBox,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from services.csv_loader import CsvLoaderWorker, CsvLoadResult, SENSOR_COUNT
from utils.settings import AppSettings
from widgets.chart_widget import ChartWidget, SENSOR_COLORS


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SensorDesk")
        self.setAcceptDrops(True)

        self._settings = AppSettings()
        self._raw_data: pd.DataFrame | None = None
        self._data: pd.DataFrame | None = None
        self._file_path = ""
        self._thread: QThread | None = None
        self._worker: CsvLoaderWorker | None = None
        self._mode = "combined"
        self._syncing_sample_controls = False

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

        self._stats_panel = self._build_stats_panel()
        self._stats_panel.setMaximumHeight(220)
        content_layout.addWidget(self._stats_panel)

        root.addWidget(content, stretch=1)
        self.setCentralWidget(central)

        status = QStatusBar()
        status.setSizeGripEnabled(False)
        self.setStatusBar(status)
        self._set_status("Ready")

    def _build_sidebar(self) -> QScrollArea:
        # Scrollable container — fixed width, transparent so #Sidebar styles the inner frame
        scroll = QScrollArea()
        scroll.setObjectName("Sidebar")
        scroll.setFixedWidth(260)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        inner = QWidget()
        inner.setObjectName("SidebarInner")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        title = QLabel("SensorDesk")
        title.setObjectName("AppTitle")
        subtitle = QLabel("Thermal CSV Monitor")
        subtitle.setObjectName("AppSubtitle")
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
        select_all = QPushButton("Select All")
        clear_all = QPushButton("Clear All")
        select_all.clicked.connect(lambda: self._set_all_sensors(True))
        clear_all.clicked.connect(lambda: self._set_all_sensors(False))
        row.addWidget(select_all)
        row.addWidget(clear_all)
        layout.addLayout(row)

        layout.addSpacing(8)
        config_title = QLabel("Acquisition Setup")
        config_title.setObjectName("SectionTitle")
        layout.addWidget(config_title)

        self._subsystem_combo = QComboBox()
        self._subsystem_combo.addItems(["Thermal Sensor Array", "Acquisition Board", "Cooling Loop", "Power Module"])
        self._sample_rate_spin = QDoubleSpinBox()
        self._sample_rate_spin.setRange(0.01, 1000.0)
        self._sample_rate_spin.setDecimals(2)
        self._sample_rate_spin.setSuffix(" Hz")
        self._sample_rate_spin.setValue(1.0)
        self._sample_period_spin = QSpinBox()
        self._sample_period_spin.setRange(1, 600000)
        self._sample_period_spin.setSuffix(" ms")
        self._sample_period_spin.setValue(1000)
        self._smoothing_spin = QSpinBox()
        self._smoothing_spin.setRange(1, 100)
        self._smoothing_spin.setSuffix(" samples")
        self._smoothing_spin.setValue(1)
        self._alarm_spin = QDoubleSpinBox()
        self._alarm_spin.setRange(-100.0, 500.0)
        self._alarm_spin.setDecimals(1)
        self._alarm_spin.setSuffix(" C")
        self._alarm_spin.setValue(75.0)
        self._load_acquisition_settings()

        for label_text, control in (
            ("Sub-system", self._subsystem_combo),
            ("Sample rate", self._sample_rate_spin),
            ("Sample period", self._sample_period_spin),
            ("Smoothing", self._smoothing_spin),
            ("Alarm limit", self._alarm_spin),
        ):
            label = QLabel(label_text)
            label.setObjectName("FormLabel")
            layout.addWidget(label)
            layout.addWidget(control)

        self._sample_rate_spin.valueChanged.connect(self._sample_rate_changed)
        self._sample_period_spin.valueChanged.connect(self._sample_period_changed)
        self._smoothing_spin.valueChanged.connect(self._apply_acquisition_settings)
        self._alarm_spin.valueChanged.connect(self._apply_acquisition_settings)
        self._subsystem_combo.currentTextChanged.connect(self._apply_acquisition_settings)

        layout.addStretch(1)

        hint = QLabel("Load a CSV, choose the active sensors, then adjust acquisition settings to inspect the processed data.")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        scroll.setWidget(inner)
        return scroll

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
            ("Compare Selected", "compare"),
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
        self._file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._file_label.setMinimumWidth(60)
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
        self._subsystem_combo.setCurrentText(str(self._settings.value("acquisition/subsystem", "Thermal Sensor Array")))
        self._sample_period_spin.setValue(int(self._settings.value("acquisition/sample_period_ms", 1000)))
        self._sample_rate_spin.setValue(float(self._settings.value("acquisition/sample_rate_hz", 1.0)))
        self._smoothing_spin.setValue(int(self._settings.value("acquisition/smoothing_samples", 1)))
        self._alarm_spin.setValue(float(self._settings.value("acquisition/alarm_limit_c", 75.0)))

    def _save_acquisition_settings(self) -> None:
        self._settings.set_value("acquisition/subsystem", self._subsystem_combo.currentText())
        self._settings.set_value("acquisition/sample_rate_hz", self._sample_rate_spin.value())
        self._settings.set_value("acquisition/sample_period_ms", self._sample_period_spin.value())
        self._settings.set_value("acquisition/smoothing_samples", self._smoothing_spin.value())
        self._settings.set_value("acquisition/alarm_limit_c", self._alarm_spin.value())

    def _selected_sensors(self) -> list[str]:
        return [name for name, check in self._sensor_checks.items() if check.isChecked()]

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._chart.set_mode(mode)
        self._set_status("Separate view" if mode == "separate" else "Combined comparison view")

    def _sample_rate_changed(self, value: float) -> None:
        if self._syncing_sample_controls:
            return
        self._syncing_sample_controls = True
        self._sample_period_spin.setValue(max(1, round(1000.0 / value)))
        self._syncing_sample_controls = False
        self._apply_acquisition_settings()

    def _sample_period_changed(self, value: int) -> None:
        if self._syncing_sample_controls:
            return
        self._syncing_sample_controls = True
        self._sample_rate_spin.setValue(1000.0 / value)
        self._syncing_sample_controls = False
        self._apply_acquisition_settings()

    def _apply_acquisition_settings(self) -> None:
        if self._raw_data is None:
            return
        self._data = self._process_data(self._raw_data)
        self._chart.set_data(self._data)
        self._chart.set_selected_sensors(self._selected_sensors())
        self._update_stats()
        subsystem = self._subsystem_combo.currentText()
        period_ms = self._sample_period_spin.value()
        rows = len(self._data) if self._data is not None else 0
        self._set_status(f"{subsystem}: {rows:,} displayed rows at {self._sample_rate_spin.value():.2f} Hz ({period_ms} ms)")

    def _process_data(self, data: pd.DataFrame) -> pd.DataFrame:
        processed = data.copy()
        sensor_columns = [f"Sensor {index}" for index in range(1, SENSOR_COUNT + 1)]
        smoothing = self._smoothing_spin.value()
        if smoothing > 1:
            processed[sensor_columns] = processed[sensor_columns].rolling(window=smoothing, min_periods=1).mean()

        period_ms = self._sample_period_spin.value()
        if period_ms > 1 and len(processed) > 1:
            processed = (
                processed.set_index("timestamp")
                .resample(f"{period_ms}ms")
                .mean(numeric_only=True)
                .dropna(how="all")
                .reset_index()
            )
        return processed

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
            QMessageBox.information(self, "SensorDesk", "A CSV file is already loading.")
            return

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
        self._data = self._process_data(result.data)
        self._file_path = result.path
        self._settings.set_last_file(result.path)
        self._settings.set_last_folder(str(Path(result.path).parent))
        self._file_label.setText(Path(result.path).name)
        self._reload_button.setEnabled(True)
        self._chart.set_data(self._data)
        self._chart.set_selected_sensors(self._selected_sensors())
        self._update_stats()
        self._set_status(f"Loaded {result.row_count:,} raw rows from {Path(result.path).name}; displaying {len(self._data):,} configured samples")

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
        has_data = self._data is not None
        has_reload_target = bool(self._file_path or self._settings.last_file())
        self._load_button.setEnabled(not busy)
        self._reload_button.setEnabled(not busy and has_reload_target)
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
        if self._data is None:
            QMessageBox.information(self, "Export PNG", "Load a CSV file before exporting a chart.")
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
        if self._data is None:
            QMessageBox.information(self, "Export CSV", "Load a CSV file before exporting data.")
            return
        selected = self._selected_sensors()
        if not selected:
            QMessageBox.information(self, "Export CSV", "Select at least one sensor before exporting.")
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Export Selected Sensor Data", self._settings.last_folder(), "CSV files (*.csv)")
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
            #Sidebar {
                background: #ffffff;
                border-right: 1px solid #d8e0ea;
            }
            #SidebarInner {
                background: #ffffff;
            }
            QScrollArea#Sidebar > QWidget > QWidget {
                background: #ffffff;
            }
            QScrollBar:vertical {
                background: #f1f5f9;
                width: 6px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical {
                background: #cbd5e1;
                border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            #AppTitle {
                font-size: 24pt;
                font-weight: 800;
                color: #0f3a5f;
            }
            #AppSubtitle, #Hint, #FileLabel {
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
            QComboBox, QSpinBox, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 7px;
                color: #1e293b;
                min-height: 30px;
                padding: 4px 8px;
            }
            QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
                border-color: #0ea5e9;
            }
            QStatusBar {
                background: #ffffff;
                color: #475569;
                border-top: 1px solid #d8e0ea;
            }
            """
        )
        
