import io
import zipfile
from datetime import datetime
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend import config, row_service
from backend.api.main import app
from backend.errors import ValidationError

NAME = "7_2026-01-02_030405_15"

FORM = {
    "report_name": "line_7",
    "drone_model": "DrN-25",
    "uav_id": "7",
    "inspection_datetime": "2026-01-02T03:04:05",
    "safe_clearance": "15",
}

URL = "/api/v1/row/reports"

client = TestClient(app)


def upload(form=FORM):
    files = {"video": ("a.mp4", b"video"), "srt": ("a.srt", b"srt")}
    return client.post(URL, data=form, files=files)


@pytest.fixture
def report(tmp_path):
    video = tmp_path / f"{NAME}.mp4"
    video.write_bytes(b"finished video")
    return {
        "id": 1,
        "report_name": "line_7",
        "filename": NAME,
        "drone_model": "DrN-25",
        "uav_id": "7",
        "inspection_datetime": datetime(2026, 1, 2, 3, 4, 5),
        "safe_clearance_distance": 15,
        "status": "Completed",
        "error_message": None,
        "pipeline_run_id": "run-1",
        "input_path": "/in/x",
        "created_at": datetime(2026, 1, 2),
        "updated_at": datetime(2026, 1, 3),
        "report_path": str(tmp_path / "missing.html"),
        "video_path": str(video),
        "debug_path": None,
    }


@pytest.fixture(autouse=True)
def fake(tmp_path, monkeypatch, report):
    """Real service with temp directories, fake database and fake Airflow.

    Only report 1 exists.
    """
    fake = Mock()
    fake.queries.get_reports.return_value = [report]
    fake.queries.get_report_by_id.side_effect = {1: report}.get
    fake.queries.create_report.return_value = (2, None)
    monkeypatch.setattr(row_service, "queries", fake.queries)
    monkeypatch.setattr(row_service, "airflow", fake.airflow)
    monkeypatch.setattr(config, "INPUT_DIR", tmp_path / "in")
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    return fake


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_list_and_get_hide_file_paths():
    expected = {
        "id": 1,
        "report_name": "line_7",
        "filename": NAME,
        "drone_model": "DrN-25",
        "uav_id": "7",
        "inspection_datetime": "2026-01-02T03:04:05",
        "safe_clearance_distance": 15,
        "status": "Completed",
        "error_message": None,
        "created_at": "2026-01-02T00:00:00",
        "updated_at": "2026-01-03T00:00:00",
    }

    assert client.get(URL).json() == [expected]
    assert client.get(f"{URL}/1").json() == expected


def test_create_saves_files():
    response = upload()

    assert (response.status_code, response.json()) == (201, {"id": 2})
    assert (config.INPUT_DIR / f"{NAME}.mp4").read_bytes() == b"video"
    assert (config.INPUT_DIR / f"{NAME}.srt").read_bytes() == b"srt"
    assert (config.INPUT_DIR / f"{NAME}.dropbox").exists()


def test_create_duplicate(fake):
    fake.queries.create_report.return_value = (None, "report_name")

    response = upload()

    assert response.status_code == 409
    assert response.json() == {
        "code": "duplicate_report",
        "detail": "A report with this name already exists.",
        "field": "report_name",
    }


def test_create_passes_report_name_and_drone_model(fake):
    assert upload().status_code == 201

    saved = fake.queries.create_report.call_args.kwargs
    assert (saved["report_name"], saved["drone_model"]) == ("line_7", "DrN-25")
    assert saved["filename"] == NAME


@pytest.mark.parametrize("field, value", [
    ("report_name", "bad name"),
    ("drone_model", "DJI M4T"),
])
def test_create_rejects_invalid_name_or_drone(fake, field, value):
    response = upload({**FORM, field: value})

    assert response.status_code == 400
    fake.queries.create_report.assert_not_called()


def test_service_validation_error(monkeypatch):
    error = ValidationError("Please enter a UAV ID.")
    monkeypatch.setattr(row_service, "create_report", Mock(side_effect=error))

    response = upload()

    assert response.status_code == 400
    assert response.json() == {
        "code": "invalid_request",
        "detail": "Please enter a UAV ID.",
    }


@pytest.mark.parametrize("field, value", [
    ("uav_id", "../7"),
    ("safe_clearance", "201"),
    ("inspection_datetime", "yesterday"),
    ("inspection_datetime", "2026-01-02T03:04:05Z"),
])
def test_create_rejects_invalid_fields(fake, field, value):
    assert upload({**FORM, field: value}).status_code == 422
    fake.queries.create_report.assert_not_called()


def test_create_requires_files():
    assert client.post(URL, data=FORM).status_code == 422


def test_delete(fake):
    assert client.delete(f"{URL}/1").status_code == 204
    fake.queries.delete_report.assert_called_once_with(1)


def test_download():
    response = client.get(f"{URL}/1/files/video")

    assert response.content == b"finished video"
    assert f"{NAME}.mp4" in response.headers["content-disposition"]


@pytest.mark.parametrize("method, path", [
    ("GET", f"{URL}/99"),
    ("DELETE", f"{URL}/99"),
    ("GET", f"{URL}/99/files/video"),
    ("GET", f"{URL}/1/files/report"),
    ("GET", f"{URL}/1/files/debug"),
])
def test_not_found(fake, method, path):
    assert client.request(method, path).status_code == 404
    fake.queries.delete_report.assert_not_called()


def test_list_passes_filters(fake):
    response = client.get(
        URL,
        params={
            "search": "7_",
            "uav_id": ["7", "08"],
            "drone_model": ["DrN-25"],
            "status": ["Completed"],
            "date_from": "2026-01-01",
            "clearance_max": 20,
            "sort": "safe_clearance_distance",
            "order": "asc",
        },
    )

    assert response.status_code == 200
    filters = fake.queries.get_reports.call_args.kwargs
    assert filters["uav_ids"] == ["7", "08"]
    assert filters["drone_models"] == ["DrN-25"]
    assert filters["date_from"].isoformat() == "2026-01-01"
    assert (filters["sort"], filters["order"]) == ("safe_clearance_distance", "asc")


def test_list_rejects_unknown_sort():
    response = client.get(URL, params={"sort": "id; DROP TABLE reports"})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_statuses(fake):
    fake.queries.get_statuses.return_value = [
        {"id": 1, "status": "Queued"}
    ]

    response = client.get(f"{URL}/statuses", params={"ids": [1, 99]})

    assert response.json() == [{"id": 1, "status": "Queued"}]


def test_create_rejects_wrong_file_type(fake):
    files = {"video": ("a.avi", b"video"), "srt": ("a.srt", b"srt")}

    assert client.post(URL, data=FORM, files=files).status_code == 400
    fake.queries.create_report.assert_not_called()


@pytest.mark.parametrize("kind", ["video", "srt"])
def test_create_rejects_empty_file(fake, kind):
    files = {"video": ("a.mp4", b"video"), "srt": ("a.srt", b"srt")}
    files[kind] = (files[kind][0], b"")

    response = client.post(URL, data=FORM, files=files)

    assert response.status_code == 400
    assert "empty file" in response.json()["detail"]
    fake.queries.create_report.assert_not_called()


def test_archive():
    response = client.post(
        f"{URL}/archive",
        json={"report_ids": [1], "files": ["video", "report"]},
    )

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.read(f"{NAME}.mp4") == b"finished video"
    assert response.headers["x-missing-files"] == f"{NAME}.html"


def test_filename_keeps_leading_zeros():
    assert upload({**FORM, "uav_id": "007"}).status_code == 201
    assert (config.INPUT_DIR / f"00{NAME}.mp4").exists()


@pytest.mark.parametrize("inspection_type, expected", [
    ("row", ["DrN-25"]),
    ("solar", ["DJI M4T", "DJI M4TD"]),
])
def test_drone_models(inspection_type, expected):
    response = client.get("/api/v1/drone-models", params={"inspection_type": inspection_type})

    assert response.json() == expected


def test_drone_models_rejects_unknown_type():
    response = client.get("/api/v1/drone-models", params={"inspection_type": "wind"})

    assert response.status_code == 422


def test_create_refused_when_disk_is_full(fake, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_FLOOR_BYTES", 10**18)

    response = upload()

    assert response.status_code == 507
    assert response.json()["code"] == "insufficient_storage"
    fake.queries.create_report.assert_not_called()
