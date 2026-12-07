"""Solar endpoints and service, with a fake database and fake Airflow."""

import json
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError

from backend import airflow, config, solar_service
from backend.api.main import app
from tests.fakes import FakeResponse, FakeSolarQueries

URL = "/api/v1/solar/reports"
NAME = "20261126_meiji"
REPORT = {
    "report_name": NAME,
    "drone_model": "DJI M4TD",
    "inspection_site": "Meiji Solar Farm",
    "uav_id": "15001",
    "inspection_datetime": "2026-11-26T12:00:00",
}
COUNTS = {"mapping": 2, "thermal_eo": 1, "thermal_ir": 1}

client = TestClient(app)


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    db = FakeSolarQueries()
    monkeypatch.setattr(solar_service, "queries", db)
    monkeypatch.setattr(config, "SOLAR_DIR", tmp_path / "solar")
    return db


@pytest.fixture(autouse=True)
def http(monkeypatch):
    """The HTTP call to Airflow."""
    http = Mock(return_value=FakeResponse(200, {}))
    monkeypatch.setattr(airflow.requests, "request", http)
    return http


def create(**overrides):
    return client.post(URL, json={**REPORT, **overrides})


def upload(dataset, *names, content=b"image"):
    return client.post(
        f"{URL}/1/datasets/{dataset}/files",
        files=[("files", (name, content)) for name in names],
    )


def submit(counts=COUNTS):
    return client.post(f"{URL}/1/submit", json={"expected_files": counts})


def create_and_upload():
    assert create().status_code == 201
    assert upload("mapping", "DJI_1.JPG").json() == {"file_count": 1}
    assert upload("mapping", "DJI_2.JPG").json() == {"file_count": 2}
    upload("thermal_eo", "DJI_1_V.JPG")
    upload("thermal_ir", "DJI_1_T.tiff")


def test_complete_submission(http):
    create_and_upload()
    http.assert_not_called()

    response = submit()

    assert response.status_code == 202
    assert response.json()["status"] == "Queued"
    root = config.SOLAR_DIR / NAME
    files = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
    assert files == {
        "report_metadata.json",
        "mapping/DJI_1.JPG",
        "mapping/DJI_2.JPG",
        "thermal/EO/DJI_1_V.JPG",
        "thermal/IR/DJI_1_T.tiff",
    }
    assert json.loads((root / "report_metadata.json").read_text()) == {
        "drone_model": "DJI M4TD",
        "UAV_ID": "15001",
        "report_name": NAME,
        "inspection_site": "Meiji Solar Farm",
        "inspection_datetime": "2026-11-26_120000",
        "inspection_scope": {"mapping": "True", "thermal": "True"},
    }


def test_trigger_request(http, db):
    create_and_upload()
    submit()

    method, url = http.call_args.args
    assert method == "POST"
    assert url.endswith("/api/v1/dags/SolarPreprocessingPipeline/dagRuns")
    assert http.call_args.kwargs["json"] == {
        "dag_run_id": db.rows[1]["pipeline_run_id"],
        "conf": {"report_name": NAME},
    }


def test_responses_hide_internal_fields():
    create_and_upload()

    for body in (submit().json(), client.get(f"{URL}/1").json(), client.get(URL).json()[0]):
        assert not {"input_path", "output_path", "pipeline_run_id"} & set(body)


@pytest.mark.parametrize("name", [
    "../x", "a/b", "a b", ".hidden", "-a", "a.b", "a\\b", "é", "x" * 101, "a\nb",
])
def test_invalid_report_name(name, db):
    assert create(report_name=name).status_code in (400, 422)
    assert not db.rows


@pytest.mark.parametrize("field", REPORT)
def test_parameters_are_required(field):
    assert create(**{field: " "}).status_code == 422


def test_duplicate_name():
    create()

    response = create()

    assert response.status_code == 409
    assert response.json()["code"] == "duplicate_report"


def test_existing_folder_is_not_touched(db):
    existing = config.SOLAR_DIR / NAME / "mapping"
    existing.mkdir(parents=True)
    (existing / "old.jpg").write_bytes(b"old")

    assert create().status_code == 409
    assert (existing / "old.jpg").read_bytes() == b"old"
    assert not db.rows


def test_folders_take_permissions_of_base_folder():
    config.SOLAR_DIR.mkdir()
    config.SOLAR_DIR.chmod(0o777)
    create()

    for folder in (NAME, f"{NAME}/mapping", f"{NAME}/thermal", f"{NAME}/thermal/IR"):
        assert (config.SOLAR_DIR / folder).stat().st_mode & 0o777 == 0o777


# python-multipart may shorten names with slashes, so test the rule itself too.
@pytest.mark.parametrize("name", [
    "../a.jpg", "..\\a.jpg", "/a.jpg", ".a.jpg", "a.exe", "a", "", "a\0.jpg",
])
def test_invalid_filename(name):
    with pytest.raises(solar_service.ValidationError):
        solar_service.check_filename(name)


def test_one_bad_file_rejects_the_request():
    create()

    assert upload("mapping", "a.jpg", "notes.txt").status_code == 400
    assert not list((config.SOLAR_DIR / NAME / "mapping").iterdir())


def test_unknown_dataset():
    create()
    assert upload("other", "a.jpg").status_code == 422


def test_uploading_again_replaces_the_file():
    create()
    upload("mapping", "a.jpg", content=b"first")

    assert upload("mapping", "a.jpg", content=b"second").json() == {"file_count": 1}
    assert (config.SOLAR_DIR / NAME / "mapping/a.jpg").read_bytes() == b"second"


@pytest.mark.parametrize("counts", [{**COUNTS, "mapping": 3}, None])
def test_incomplete_upload_is_not_processed(http, db, counts):
    create_and_upload()

    assert submit(counts).status_code == 400
    assert db.rows[1]["status"] == "Uploading"
    http.assert_not_called()


def test_empty_dataset_is_not_processed(http):
    create()
    upload("mapping", "a.jpg", "b.jpg")

    assert submit().status_code == 400
    http.assert_not_called()


def test_second_submit_is_refused(http):
    create_and_upload()
    submit()

    response = submit()

    assert (response.status_code, response.json()["code"]) == (409, "invalid_state")
    assert http.call_count == 1


def test_simultaneous_submit_is_refused(http, db, monkeypatch):
    create_and_upload()
    monkeypatch.setattr(db, "claim_for_processing", lambda *args: False)

    assert submit().status_code == 409
    http.assert_not_called()


def refused():
    return requests.ConnectionError(
        MaxRetryError(None, "/", NewConnectionError(None, "refused"))
    )


@pytest.mark.parametrize("outcome", [refused(), FakeResponse(404), FakeResponse(401)])
def test_failed_trigger_can_be_retried(http, db, outcome):
    create_and_upload()
    http.side_effect = [outcome]

    response = submit()

    assert (response.status_code, response.json()["code"]) == (502, "pipeline_error")
    assert db.rows[1]["status"] == "Failed"
    assert db.rows[1]["error_message"]

    http.side_effect = None
    assert client.post(f"{URL}/1/submit", json={}).status_code == 202
    assert db.rows[1]["status"] == "Queued"
    assert db.rows[1]["error_message"] is None


@pytest.mark.parametrize("outcome", [
    requests.ReadTimeout(),
    requests.ConnectionError(ProtocolError("reset")),
    FakeResponse(503),
    FakeResponse(409),
])
def test_unknown_trigger_outcome_stays_queued(http, db, outcome):
    """status_sync finds out whether the run exists."""
    create_and_upload()
    http.side_effect = [outcome]

    assert submit().status_code == 202
    assert db.rows[1]["status"] == "Queued"


def test_files_are_locked_after_submit():
    create_and_upload()
    submit()

    assert upload("mapping", "late.jpg").status_code == 409


def test_discard():
    create_and_upload()

    assert client.delete(f"{URL}/1").status_code == 204
    assert not (config.SOLAR_DIR / NAME).exists()
    assert create().status_code == 201


def test_submitted_report_cannot_be_discarded():
    create_and_upload()
    submit()

    assert client.delete(f"{URL}/1").status_code == 409
    assert (config.SOLAR_DIR / NAME / "mapping/DJI_1.JPG").exists()


def test_html_report(db, tmp_path):
    create()
    missing = client.get(f"{URL}/1/files/report")
    html = tmp_path / "result.html"
    html.write_text("<h1>ok</h1>")
    db.rows[1]["output_path"] = str(html)

    assert missing.status_code == 404
    assert missing.json()["detail"] == "The HTML report is not available."
    assert client.get(f"{URL}/1/files/report").text == "<h1>ok</h1>"


def test_statuses():
    create()
    response = client.get(f"{URL}/statuses", params={"ids": [1, 99]})
    assert response.json() == [{"id": 1, "status": "Uploading"}]


@pytest.mark.parametrize("method, path", [
    ("GET", "/99"),
    ("DELETE", "/99"),
    ("GET", "/99/files/report"),
])
def test_not_found(method, path):
    assert client.request(method, URL + path).status_code == 404
