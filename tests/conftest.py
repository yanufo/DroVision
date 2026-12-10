import os

import pytest

# backend/config.py fills in missing variables from config/.env, but never
# overrides set ones. Setting the defaults here keeps a developer's .env out
# of the tests. Tests that need another value patch backend.config.
for name, value in {
    "AIRFLOW_URL": "http://airflow-webserver:8080",
    "AIRFLOW_API_USER": "airflow",
    "AIRFLOW_API_PASSWORD": "airflow",
    "ROW_DAG_ID": "EGATWorkflowPipeline",
    "SOLAR_PREPROCESSING_DAG_ID": "SolarPreprocessingPipeline",
    "SOLAR_PROCESSING_DAG_ID": "",
    "STATUS_SYNC_SECONDS": "15",
    "SOLAR_TIMEOUT_HOURS": "24",
    "ROW_START_TIMEOUT_MINUTES": "60",
}.items():
    os.environ[name] = value

from database import reference_queries  # noqa: E402

# The same as database/migrations/001_initial_schema.sql
DRONE_MODELS = {
    "row": ["DrN-25"],
    "solar": ["DJI M4T", "DJI M4TD"],
}


@pytest.fixture(autouse=True)
def drone_models(request, monkeypatch):
    """Without a database, the allowed drone models come from DRONE_MODELS."""
    if request.module.__name__.endswith("test_database"):
        return
    monkeypatch.setattr(
        reference_queries,
        "get_drone_models",
        lambda inspection_type: list(DRONE_MODELS.get(inspection_type, [])),
    )
