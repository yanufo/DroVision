"""Backend settings, read from config/config.yml and environment variables."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

load_dotenv(CONFIG_DIR / ".env")

with open(CONFIG_DIR / "config.yml", "r") as f:
    _settings = yaml.safe_load(f)

# Everything except the output directory is optional in config.yml, so that
# existing on-site files keep working.
_directories = _settings["directories"]
_solar_layout = _settings.get("solar_layout") or {}
_storage = _settings.get("storage") or {}
_failure_messages = dict(_settings.get("failure_messages") or {})


# Right-of-Way ------------------------------------------------------

# Uploaded files go here; Airflow picks them up.
INPUT_DIR = Path(_directories.get("input", "/data/EGAT/inspections/row"))

# Airflow writes the finished videos and HTML reports here.
OUTPUT_DIR = Path(_directories["output"])


# Solar -------------------------------------------------------------

# Contains one folder per report.
SOLAR_DIR = Path(_directories.get("solar", "/data/solar"))

# Dataset name in the API -> folder inside the report folder.
SOLAR_DATASETS = {
    "mapping": _solar_layout.get("mapping", "mapping"),
    "thermal_eo": _solar_layout.get("thermal_eo", "thermal/EO"),
    "thermal_ir": _solar_layout.get("thermal_ir", "thermal/IR"),
}

SOLAR_OUTPUTS = _solar_layout.get("outputs", "Output")
SOLAR_REPORT_PATTERN = _solar_layout.get("report_pattern", "Report.html")


# Free disk space ---------------------------------------------------

# Space a new report may need = upload size x factor + margin.
SOLAR_MAPPING_FACTOR = float(_storage.get("solar_mapping_factor", 20))
SOLAR_THERMAL_FACTOR = float(_storage.get("solar_thermal_factor", 3))
ROW_FACTOR = float(_storage.get("row_factor", 3))
STORAGE_MARGIN_BYTES = int(float(_storage.get("margin_gb", 5)) * 1024**3)

# Most a Solar dataset may hold in total, in bytes.
SOLAR_MAX_FOLDER_BYTES = int(float(_storage.get("solar_max_folder_gb", 2)) * 1024**3)

# The Solar folders should be from one area: a warning beyond this distance.
SOLAR_LOCATION_RADIUS_M = float(_storage.get("solar_location_radius_m", 1000))

# An upload is refused if less than this would be left after saving it.
STORAGE_FLOOR_BYTES = 1024**3

# WSL2: the Windows drive holding WSL's virtual disk, or None.
HOST_DRIVE = Path(_storage["host_drive"]) if _storage.get("host_drive") else None


# Airflow -----------------------------------------------------------

AIRFLOW_URL = os.getenv("AIRFLOW_URL") or "http://airflow-webserver:8080"
AIRFLOW_API_USER = os.getenv("AIRFLOW_API_USER") or "airflow"
AIRFLOW_API_PASSWORD = os.getenv("AIRFLOW_API_PASSWORD") or "airflow"

# The Right-of-Way DAG. Started by the .dropbox file, not by this application.
ROW_DAG_ID = os.getenv("ROW_DAG_ID") or "EGATWorkflowPipeline"

# The DAG that the application triggers for a Solar report.
SOLAR_PREPROCESSING_DAG_ID = (
    os.getenv("SOLAR_PREPROCESSING_DAG_ID") or "SolarPreprocessingPipeline"
)

# The DAG that follows it and writes the HTML report. Without it, failures of
# that DAG are only noticed after SOLAR_TIMEOUT_HOURS.
SOLAR_PROCESSING_DAG_ID = os.getenv("SOLAR_PROCESSING_DAG_ID") or None

STATUS_SYNC_SECONDS = float(os.getenv("STATUS_SYNC_SECONDS") or 15)
SOLAR_TIMEOUT_HOURS = float(os.getenv("SOLAR_TIMEOUT_HOURS") or 24)

# A Right-of-Way report fails if Airflow shows no run for it this long after
# the upload. The run is started by the .dropbox file, outside this application.
ROW_START_TIMEOUT_MINUTES = float(os.getenv("ROW_START_TIMEOUT_MINUTES") or 60)


# Failure messages --------------------------------------------------

# Shown to users when a run fails: {DAG ID: {task ID: message}}.
# {step} in the default is replaced by the failed step's name.
DEFAULT_FAILURE_MESSAGE = _failure_messages.pop(
    "default",
    'Processing failed at the step "{step}". Try again. If it fails again, '
    "contact the administrator.",
)
FAILURE_MESSAGES = {
    dag_id: dict(tasks or {}) for dag_id, tasks in _failure_messages.items()
}
