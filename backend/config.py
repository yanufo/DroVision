"""Backend settings, read from config/config.yml and environment variables."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

load_dotenv(CONFIG_DIR / ".env")

with open(CONFIG_DIR / "config.yml", "r") as f:
    _directories = yaml.safe_load(f)["directories"]

# Uploaded files go here; Airflow picks them up.
# Optional in config.yml so that existing on-site files keep working.
INPUT_DIR = Path(_directories.get("input", "/data/EGAT/inspections/row"))

# Airflow writes the finished videos and HTML reports here.
OUTPUT_DIR = Path(_directories["output"])

AIRFLOW_URL = os.getenv("AIRFLOW_URL") or "http://airflow-webserver:8080"
AIRFLOW_API_USER = os.getenv("AIRFLOW_API_USER") or "airflow"
AIRFLOW_API_PASSWORD = os.getenv("AIRFLOW_API_PASSWORD") or "airflow"
AIRFLOW_DAG_ID = "EGATWorkflowPipeline"
