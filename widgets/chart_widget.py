from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import pyqtgraph as pg
import pyqtgraph.exporters
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtWidgets import QFrame, QSizePolicy, QVBoxLayout


SENSOR_COLORS = {
    "Sensor 1": "#0ea5e9",
    "Sensor 2": "#dc2626",
    "Sensor 3": "#16a34a",
    "Sensor 4": "#ca8a04",
    "Sensor 5": "#7c3aed",
    "Sensor 6": "#ea580c",
}


@dataclass(frozen=True)
class SeriesPayload:
    x: np.ndarray
    y: np.ndarray
    timestamps: pd.Series


class TimeAxisItem(pg.AxisItem):
    def __init__(self) -> None:
        super().__init__(orientation="bottom")
        self._timestamps: pd.Series | None = None

    def set_timestamps(self, timestamps: pd.Series | None) -> None:
        self._timestamps = timestamps

    def tickStrings(self, values, scale, spacing):  # noqa: N802 - pyqtgraph API
        if self._timestamps is None or self._timestamps.empty:
            return [str(int(value)) for value in values]
        labels = []
        max_index = len(self._timestamps) - 1
        for value in values:
            index = int(round(value))
            if 0 <= index <= max_index:
                stamp = self._timestamps.iloc[index]
                labels.append(stamp.strftime("%H:%M:%S") if spacing < 120 else stamp.strftime("%Y-%m-%d"))
            else:
                labels.append("")
        return labels


class ChartWidget(QFrame):
    hoverChanged = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("ChartFrame")
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)

        self._data: pd.DataFrame | None = None
        self._mode = "combined"
        self._selected: list[str] = []
        self._plots: list[pg.PlotWidget] = []
        self._crosshairs: list[tuple[pg.InfiniteLine, pg.InfiniteLine]] = []

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(10)

        pg.setConfigOptions(antialias=True, foreground="#334155", background="#ffffff")
        self._empty_plot("Drop a CSV file or click Load CSV")

    def set_data(self, data: pd.DataFrame | None) -> None:
        self._data = data
        self.refresh()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.refresh()

    def set_selected_sensors(self, sensors: list[str]) -> None:
        self._selected = sensors
        self.refresh()

    def export_png(self, file_path: str) -> None:
        if not self._plots:
            raise RuntimeError("No chart is available to export.")
        exporter = pg.exporters.ImageExporter(self._plots[0].plotItem)
        exporter.parameters()["width"] = 1800
        exporter.export(file_path)

    def refresh(self) -> None:
        self._clear()
        if self._data is None:
            self._empty_plot("Drop a CSV file or click Load CSV")
            return
        if not self._selected:
            self._empty_plot("Select at least one sensor")
            return
        if self._mode == "separate":
            self._render_separate()
        else:
            self._render_combined()

    def _clear(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._plots.clear()
        self._crosshairs.clear()

    def _empty_plot(self, message: str) -> None:
        plot = self._new_plot()
        plot.setTitle(message, color="#475569", size="14pt")
        plot.hideAxis("bottom")
        plot.hideAxis("left")
        self._layout.addWidget(plot)
        self._plots.append(plot)

    def _new_plot(self) -> pg.PlotWidget:
        axis = TimeAxisItem()
        plot = pg.PlotWidget(axisItems={"bottom": axis})
        plot.setMinimumSize(0, 0)
        plot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        plot.setMenuEnabled(False)
        plot.showGrid(x=True, y=True, alpha=0.28)
        plot.setMouseEnabled(x=True, y=True)
        plot.setClipToView(True)
        plot.setDownsampling(auto=True, mode="peak")
        plot.getViewBox().setBackgroundColor("#ffffff")
        plot.getAxis("left").setPen("#cbd5e1")
        plot.getAxis("bottom").setPen("#cbd5e1")
        plot.getAxis("left").setTextPen("#475569")
        plot.getAxis("bottom").setTextPen("#475569")
        return plot

    def _payload(self, sensor: str) -> SeriesPayload:
        assert self._data is not None
        timestamps = self._data["timestamp"]
        x = np.arange(len(self._data), dtype=float)
        y = self._data[sensor].to_numpy(dtype=float)
        return SeriesPayload(x=x, y=y, timestamps=timestamps)

    def _render_combined(self) -> None:
        assert self._data is not None
        plot = self._new_plot()
        plot.setLabel("left", "Temperature", units="C")
        plot.setLabel("bottom", "Timestamp")
        plot.addLegend(offset=(12, 12), labelTextColor="#1e293b")
        plot.getAxis("bottom").set_timestamps(self._data["timestamp"])

        for sensor in self._selected:
            payload = self._payload(sensor)
            plot.plot(
                payload.x,
                payload.y,
                pen=pg.mkPen(SENSOR_COLORS[sensor], width=2),
                name=sensor,
                connect="finite",
            )

        self._attach_crosshair(plot)
        plot.enableAutoRange()
        self._layout.addWidget(plot)
        self._plots.append(plot)

    def _render_separate(self) -> None:
        assert self._data is not None
        for sensor in self._selected:
            plot = self._new_plot()
            payload = self._payload(sensor)
            plot.setTitle(sensor, color=SENSOR_COLORS[sensor], size="11pt")
            plot.setLabel("left", "C")
            plot.getAxis("bottom").set_timestamps(payload.timestamps)
            plot.plot(
                payload.x,
                payload.y,
                pen=pg.mkPen(SENSOR_COLORS[sensor], width=2),
                connect="finite",
            )
            self._attach_crosshair(plot)
            plot.enableAutoRange()
            self._layout.addWidget(plot, stretch=1)
            self._plots.append(plot)

    def _attach_crosshair(self, plot: pg.PlotWidget) -> None:
        vertical = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#64748b", width=1, style=Qt.PenStyle.DashLine))
        horizontal = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#64748b", width=1, style=Qt.PenStyle.DashLine))
        vertical.setZValue(100)
        horizontal.setZValue(100)
        plot.addItem(vertical, ignoreBounds=True)
        plot.addItem(horizontal, ignoreBounds=True)
        self._crosshairs.append((vertical, horizontal))

        proxy = pg.SignalProxy(plot.scene().sigMouseMoved, rateLimit=30, slot=lambda event: self._mouse_moved(plot, vertical, horizontal, event))
        plot._sensor_proxy = proxy

    def _mouse_moved(self, plot: pg.PlotWidget, vertical: pg.InfiniteLine, horizontal: pg.InfiniteLine, event) -> None:
        if self._data is None or not self._selected:
            return
        position = event[0]
        if not plot.sceneBoundingRect().contains(position):
            self.hoverChanged.emit("")
            return

        point: QPointF = plot.plotItem.vb.mapSceneToView(position)
        index = int(round(point.x()))
        if index < 0 or index >= len(self._data):
            return

        vertical.setPos(index)
        horizontal.setPos(point.y())
        stamp = self._data["timestamp"].iloc[index].strftime("%Y-%m-%d %H:%M:%S")
        readings = []
        for sensor in self._selected:
            value = self._data[sensor].iloc[index]
            if pd.notna(value):
                readings.append(f"{sensor}: {value:.2f} C")
        self.hoverChanged.emit(f"{stamp}    " + "    ".join(readings))
