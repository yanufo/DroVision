
import pytest

from database import reference_queries

# The same as database/migrations/001_initial_schema.sql
DRONE_MODELS = {
    "row": ["DrN-25"],
    "solar": ["DJI M4T", "DJI M4TD", "DrN-25"],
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
