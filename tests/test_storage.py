"""Free disk space: estimates, the hard floor and GET /storage."""

import io
from collections import namedtuple

import pytest
from fastapi.testclient import TestClient

from backend import config, storage
from backend.api.main import app
from backend.errors import InsufficientStorageError

GB = 1024**3
Usage = namedtuple("Usage", "total used free")

client = TestClient(app)


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SOLAR_MAPPING_FACTOR", 20)
    monkeypatch.setattr(config, "SOLAR_THERMAL_FACTOR", 3)
    monkeypatch.setattr(config, "ROW_FACTOR", 3)
    monkeypatch.setattr(config, "STORAGE_MARGIN_BYTES", 5 * GB)
    monkeypatch.setattr(config, "HOST_DRIVE", None)
    monkeypatch.setattr(config, "SOLAR_DIR", tmp_path / "solar")
    monkeypatch.setattr(config, "INPUT_DIR", tmp_path / "in")


@pytest.fixture
def disks(monkeypatch):
    """Free bytes by path; any other path has 100 GB free."""
    free = {}

    def disk_usage(path):
        return Usage(0, 0, free.get(str(path), 100 * GB))

    monkeypatch.setattr(storage.shutil, "disk_usage", disk_usage)
    return free


def test_estimates():
    assert storage.estimate_solar(1 * GB, 1 * GB, 1 * GB) == (20 + 6 + 5) * GB
    assert storage.estimate_row(1 * GB, 0) == (3 + 5) * GB
    assert storage.estimate_row() == 5 * GB


def test_free_bytes_of_missing_folder_uses_parent(tmp_path):
    assert storage.free_bytes(tmp_path / "a" / "b") > 0


def test_host_drive_caps_free_space(monkeypatch, disks):
    disks["/host/c"] = 10 * GB
    monkeypatch.setattr(config, "HOST_DRIVE", "/host/c")

    assert storage.free_bytes("/") == 10 * GB


def test_ensure_room(disks, tmp_path):
    disks[str(tmp_path)] = 3 * GB

    storage.ensure_room(tmp_path, 1 * GB)

    with pytest.raises(InsufficientStorageError):
        storage.ensure_room(tmp_path, 2.5 * GB)


def test_file_size_rewinds():
    source = io.BytesIO(b"12345")
    source.read(2)

    assert storage.file_size(source) == 5
    assert source.tell() == 0


def test_storage_endpoint(disks):
    response = client.get(
        "/api/v1/storage",
        params={"inspection_type": "solar", "mapping": GB, "thermal_ir": GB},
    )

    assert response.json() == {
        "free": 100 * GB,
        "required": (20 + 3 + 5) * GB,
        "sufficient": True,
    }

    response = client.get(
        "/api/v1/storage",
        params={"inspection_type": "row", "video": 40 * GB},
    )

    assert response.json()["sufficient"] is False


def test_storage_endpoint_rejects_negative_size():
    response = client.get(
        "/api/v1/storage",
        params={"inspection_type": "row", "video": -1},
    )

    assert response.status_code == 422


def test_upload_limits_endpoint(monkeypatch):
    monkeypatch.setattr(config, "SOLAR_MAX_FOLDER_BYTES", 3 * GB)

    response = client.get("/api/v1/upload-limits")

    body = response.json()
    assert body["solar_max_folder_size"] == 3 * GB
    assert list(body["solar_file_types"]) == ["DJI M4T", "DJI M4TD"]
    assert body["solar_file_types"]["DJI M4TD"] == {
        "mapping": [".jpg", ".jpeg"],
        "thermal_eo": [".jpg", ".jpeg"],
        "thermal_ir": [".jpg", ".jpeg"],
    }
    assert body["row_file_types"] == {"video": [".mp4"], "srt": [".srt"]}
    assert body["report_name_pattern"]
    assert list(body["solar_datasets"]) == ["mapping", "thermal_eo", "thermal_ir"]
    assert body["uav_id_pattern"] == "[0-9]{1,9}"
    assert body["safe_clearance_range"] == [0, 200]
