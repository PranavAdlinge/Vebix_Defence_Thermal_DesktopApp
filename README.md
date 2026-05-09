# SensorDesk

SensorDesk is a Windows desktop application for loading, inspecting, and exporting thermal sensor data from CSV files or a serial port. It is built with Python, PySide6, pandas, pyserial, and pyqtgraph, with a packaging path for PyInstaller.

## Features

- Load CSV files with six temperature sensors.
- Read live serial data from COM1 through COM6 at 115200 baud.
- Drag and drop CSV files into the window.
- Select sensors, switch between combined and separate views, and export charts.
- Configure sub-system profile, sample rate, sample period, smoothing window, and alarm limit.
- Resample the displayed/exported data from the configured sample period so operators can see the acquisition profile immediately.
- Remember last window size, folder, file, and acquisition settings.

## Folder Structure

```text
SensorDesk/
|-- main.py
|-- requirements.txt
|-- ui/
|   |-- __init__.py
|   `-- main_window.py
|-- services/
|   |-- __init__.py
|   `-- csv_loader.py
|-- widgets/
|   |-- __init__.py
|   `-- chart_widget.py
|-- utils/
|   |-- __init__.py
|   `-- settings.py
`-- assets/
```

## Demo Data

`sample_data.CSV` contains one-second samples in the supported Date/Time/CH1-CH6 format. Load it and change the sample period from `1000 ms` to `5000 ms` or `10000 ms` to see the displayed sample count and chart update.

## Install

Python 3.12+ is recommended.

```powershell
python -m pip install -r requirements.txt
```

## Run Locally

```powershell
python main.py
```

## CSV Format

The first column can contain timestamps, or the file can use separate `Date` and `Time` columns followed by six sensor temperature columns. Values such as `NIL`, `NA`, `N/A`, `NULL`, and blank readings are treated as `0`.

```csv
timestamp,sensor1,sensor2,sensor3,sensor4,sensor5,sensor6
2026-04-29 10:00:00,25,26,24,27,28,25
2026-04-29 10:01:00,25.1,26.2,24.4,27.1,28.1,25.2
```

```csv
Date,Time,CH1,CH2,CH3,CH4,CH5,CH6
25/04/2000,19:07:22,NIL,NIL,NIL,NIL,NIL,NIL
25/04/2000,19:07:32,36.2,NIL,NIL,NIL,NIL,NIL
```

Header variants such as `temp1`, `Sensor_1`, `S1`, `T1`, `channel1`, and `probe1` are normalized automatically.

## Serial Format

Serial input expects one sample per line. It accepts six readings, or a date/time plus six readings.

```text
36.2,NIL,0,0,0,0
25/04/2000,19:07:32,36.2,NIL,NIL,NIL,NIL,NIL
CH1=36.2,CH2=NIL,CH3=0,CH4=0,CH5=0,CH6=0
CH1:34 CH2:45 CH3:NIL CH4:NIL CH5:12 CH6:NIL
```

## Build EXE

Recommended Windows command:

```powershell
python -m PyInstaller --onefile --windowed --name SensorDesk --icon assets\vebix_logo.ico --add-data "assets\vebix_logo.jpg;assets" --add-data "assets\vebix_logo.ico;assets" --collect-all pyqtgraph --collect-all pandas --collect-all serial --hidden-import pyqtgraph.exporters --hidden-import serial --hidden-import serial.tools.list_ports main.py
```

Short form, if `pyinstaller` is already on PATH:

```powershell
pyinstaller --onefile --windowed --name SensorDesk --icon assets\vebix_logo.ico --add-data "assets\vebix_logo.jpg;assets" --add-data "assets\vebix_logo.ico;assets" --collect-all pyqtgraph --collect-all pandas --collect-all serial --hidden-import pyqtgraph.exporters --hidden-import serial --hidden-import serial.tools.list_ports main.py
```

The generated executable will be in `dist\SensorDesk.exe`.
