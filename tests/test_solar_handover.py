"""The Solar handover, tested against the real pipeline checks.

docs/architecture.md promises that a report folder the backend hands to
SolarPreprocessingPipeline never fails the pipeline's own input checks
(ValidateMapping / ValidateThermal, i.e. Solar's src/check_report.py). The
rules are written twice, once here in backend/upload_rules.py and once in the
pipeline, so this test runs both on the same uploads:

    the backend accepts an upload  =>  the pipeline's check passes it

The backend may be stricter (it refuses hidden files and unknown types that
the pipeline ignores); that is not asserted.

The pipeline is imported from a Solar checkout: SOLAR_PIPELINE_DIR, or
../Solar next to this repository. Without one, this module is skipped.
Run it after changing upload_rules.py, or the pipeline's checks, drone
profiles or folder layout.
"""

import importlib
import os
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import airflow, config, solar_service, upload_rules
from backend.api.main import app
from tests.conftest import DRONE_MODELS
from tests.fakes import FakeResponse, FakeSolarQueries

REPO_ROOT = Path(__file__).resolve().parents[1]
SOLAR_REPO = Path(os.getenv("SOLAR_PIPELINE_DIR") or REPO_ROOT.parent / "Solar")

URL = "/api/v1/solar/reports"
NAME = "handover"
BATCH = 1000  # most files per upload request

client = TestClient(app)


# ==================================================
# FIXTURES
# ==================================================

@pytest.fixture(scope="module")
def pipeline():
    """The Solar pipeline's check, config and drone profiles."""
    if not (SOLAR_REPO / "src" / "check_report.py").is_file():
        pytest.skip(
            f"No Solar pipeline checkout at {SOLAR_REPO} "
            "(set SOLAR_PIPELINE_DIR to test the handover)"
        )

    sys.path.insert(0, str(SOLAR_REPO))
    try:
        check = importlib.import_module("src.check_report")
        settings = importlib.import_module("src.utils.config")
        drone = importlib.import_module("src.utils.drone")
    finally:
        sys.path.remove(str(SOLAR_REPO))

    class Pipeline:
        check_report = staticmethod(check.check_report)
        ReportPaths = settings.ReportPaths
        config = settings.load_config()
        DRONE_PROFILES = drone.DRONE_PROFILES

    return Pipeline


@pytest.fixture
def backend(tmp_path, monkeypatch):
    """A fresh backend: fake database, report folders in tmp_path, fake Airflow."""
    monkeypatch.setattr(solar_service, "queries", FakeSolarQueries())
    monkeypatch.setattr(config, "SOLAR_DIR", tmp_path / "solar")
    monkeypatch.setattr(
        airflow.requests, "request", lambda *a, **k: FakeResponse(200, {})
    )
    return tmp_path / "solar"


# ==================================================
# HELPERS
# ==================================================

def hand_over(drone_model, files):
    """Create, upload and submit a report through the API.

    files: {dataset: [names]}. Returns True if the backend accepted it, False
    if a request was refused.
    """
    response = client.post(URL, json={
        "report_name": NAME,
        "drone_model": drone_model,
        "inspection_site": "Handover Farm",
        "uav_id": "15001",
        "inspection_datetime": "2026-11-26T12:00:00",
    })
    assert response.status_code == 201, response.text
    report_id = response.json()["id"]

    for dataset, names in files.items():
        for start in range(0, len(names), BATCH):
            batch = names[start:start + BATCH]
            response = client.post(
                f"{URL}/{report_id}/datasets/{dataset}/files",
                files=[("files", (name, b"\xff\xd8\xff image")) for name in batch],
            )
            if response.status_code == 400:
                return False
            assert response.status_code == 200, response.text

    counts = {dataset: len(set(names)) for dataset, names in files.items()}
    response = client.post(
        f"{URL}/{report_id}/submit", json={"expected_files": counts}
    )
    if response.status_code in (400, 422):  # 422: a dataset with no files
        return False
    assert response.status_code == 202, response.text
    return True


def pipeline_problems(pipeline, solar_dir):
    """None if the pipeline's check passes the handed-over folder, else its message."""
    paths = pipeline.ReportPaths(pipeline.config, NAME, base_path=solar_dir)
    try:
        pipeline.check_report(paths, "all")
    except ValueError as e:
        return str(e)
    return None


def assert_handover(pipeline, solar_dir, drone_model, files, label):
    """If the backend accepts the upload, the pipeline must pass it."""
    accepted = hand_over(drone_model, files)
    if accepted:
        problems = pipeline_problems(pipeline, solar_dir)
        assert problems is None, (
            f"[{label}] The backend accepted this {drone_model} upload, but the "
            f"pipeline's check refuses it:\n{problems}\n\nFiles: {files}"
        )
    return accepted


def dji_names(start=1, count=3, kind="V", stamp=None, step=2):
    """DJI-style names. With stamp, DJI_<YYYYmmddHHMMSS>_<NNNN>_<kind>.JPG."""
    names = []
    for i in range(count):
        number = (start + i) % 10000
        if stamp:
            when = (stamp + timedelta(seconds=step * i)).strftime("%Y%m%d%H%M%S")
            names.append(f"DJI_{when}_{number:04d}_{kind}.JPG")
        else:
            names.append(f"DJI_{number:04d}_{kind}.JPG")
    return names


def dji_report(start=1, count=3, stamp=None, ir_offset=0):
    """A complete DJI report: mapping images and matching EO/IR pairs."""
    ir_stamp = stamp + timedelta(seconds=ir_offset) if stamp else None
    return {
        "mapping": dji_names(start, count, "W", stamp),
        "thermal_eo": dji_names(start, count, "V", stamp),
        "thermal_ir": dji_names(start, count, "T", ir_stamp),
    }


STAMP = datetime(2026, 11, 26, 12, 0, 0)


def edited(files, dataset, change):
    """A copy of files with change(list of names) applied to one dataset."""
    copy = {name: list(names) for name, names in files.items()}
    copy[dataset] = change(copy[dataset])
    return copy


# ==================================================
# SETTINGS
# ==================================================

@pytest.mark.parametrize("drone_model", DRONE_MODELS["solar"])
def test_offered_drone_models_are_supported_by_the_pipeline(pipeline, drone_model):
    profile = pipeline.DRONE_PROFILES.get(drone_model)
    assert profile is not None, (
        f"drovision offers {drone_model} for Solar, but the pipeline has no "
        f"profile for it (DRONE_PROFILES: {', '.join(pipeline.DRONE_PROFILES)})"
    )
    assert profile["thermal_decoder"], (
        f"drovision offers {drone_model} for Solar, but the pipeline cannot "
        "decode its thermal data yet, so every such report would fail"
    )


def test_folder_layout_matches_the_pipeline(pipeline):
    paths = pipeline.config["paths"]
    assert config.SOLAR_DATASETS == {
        "mapping": paths["mapping"]["base"],
        "thermal_eo": paths["thermal"]["eo"],
        "thermal_ir": paths["thermal"]["ir"],
    }


def test_report_folder_and_metadata_match_the_pipeline(pipeline):
    assert str(config.SOLAR_DIR) == pipeline.config["storage"]["base_path"]
    assert pipeline.config["paths"]["report_metadata"] == "report_metadata.json"


# ==================================================
# NAMED CASES
# ==================================================

ACCEPTED = {
    "basic": dji_report(),
    "timestamped": dji_report(stamp=STAMP, count=5),
    "ir_one_second_later": dji_report(stamp=STAMP, count=5, ir_offset=1),
    "mixed_extensions": edited(
        dji_report(count=3), "thermal_ir",
        lambda names: ["DJI_0001_T.jpg", "DJI_0002_T.jpeg", "DJI_0003_T.JPEG"],
    ),
    "crossing_9_to_10": dji_report(start=8, count=4),
    "crossing_99_to_100": dji_report(start=98, count=4),
    "rollover_9999_to_0000": dji_report(start=9997, count=5),
    "timestamped_rollover": dji_report(start=9998, count=4, stamp=STAMP),
    "non_dji_mapping_names": edited(
        dji_report(), "mapping", lambda names: ["IMG_2.jpg", "IMG_10.jpg", "map-a.JPG"]
    ),
    "over_one_batch": {
        "mapping": dji_names(1, 1001, "W"),
        "thermal_eo": dji_names(1, 1001, "V"),
        "thermal_ir": dji_names(1, 1001, "T"),
    },
}

REFUSED = {
    "eo_ir_count_mismatch": edited(dji_report(), "thermal_ir", lambda names: names[:-1]),
    "capture_numbers_differ": edited(
        dji_report(), "thermal_ir", lambda names: names[:-1] + ["DJI_0009_T.JPG"]
    ),
    "names_differ_in_case": edited(
        dji_report(), "mapping", lambda names: names + ["dji_0001_w.jpg"]
    ),
    "names_differ_in_extension": edited(
        dji_report(), "thermal_eo", lambda names: names + ["DJI_0001_V.jpeg"]
    ),
    "xml_in_mapping": edited(dji_report(), "mapping", lambda names: names + ["DJI_0001_W.xml"]),
    "bin_in_ir": edited(dji_report(), "thermal_ir", lambda names: names + ["DJI_0001_T.bin"]),
    "png_in_eo": edited(dji_report(), "thermal_eo", lambda names: names + ["DJI_0004_V.png"]),
    "hidden_file": edited(dji_report(), "mapping", lambda names: names + [".DS_Store"]),
    "ir_number_not_padded": edited(
        dji_report(), "thermal_ir", lambda names: ["DJI_1_T.JPG", "DJI_0002_T.JPG", "DJI_0003_T.JPG"]
    ),
}


@pytest.mark.parametrize("drone_model", DRONE_MODELS["solar"])
@pytest.mark.parametrize("case", ACCEPTED)
def test_accepted_uploads_pass_the_pipeline(pipeline, backend, case, drone_model):
    assert assert_handover(pipeline, backend, drone_model, ACCEPTED[case], case), (
        f"[{case}] the backend refused an upload it should accept"
    )


@pytest.mark.parametrize("case", REFUSED)
def test_bad_uploads_are_refused_by_the_backend(pipeline, backend, case):
    drone_model = DRONE_MODELS["solar"][0]
    assert not assert_handover(pipeline, backend, drone_model, REFUSED[case], case), (
        f"[{case}] the backend accepted an upload it should refuse"
    )


# ==================================================
# SEEDED FUZZ
# ==================================================

SEEDS = range(200)


def _rename_number(rng, name):
    """The same name with another 4-digit capture number."""
    stem, dot, ext = name.rpartition(".")
    parts = stem.split("_")
    for i in range(len(parts) - 1, -1, -1):
        if len(parts[i]) == 4 and parts[i].isdigit():
            parts[i] = f"{rng.randint(0, 9999):04d}"
            break
    return "_".join(parts) + dot + ext


def random_upload(seed):
    """(drone model, files, edits): a realistic DJI upload with 0 to 3 random edits."""
    rng = random.Random(seed)
    drone_model = rng.choice(DRONE_MODELS["solar"])
    count = rng.randint(1, 15)
    start = rng.choice([1, 8, 98, 9995, rng.randint(0, 9999)])
    stamp = STAMP + timedelta(minutes=rng.randint(0, 600)) if rng.random() < 0.5 else None
    files = dji_report(start, count, stamp, ir_offset=rng.choice([0, 0, 1]) if stamp else 0)

    def pick(dataset):
        names = files[dataset]
        return rng.randrange(len(names)) if names else None

    edits = []
    for _ in range(rng.randint(0, 3)):
        kind = rng.choice([
            "drop", "extension", "lowercase", "near_duplicate", "renumber",
            "stray", "non_dji", "unpadded",
        ])
        dataset = rng.choice(list(files))
        i = pick(dataset)
        if i is None:
            continue
        name = files[dataset][i]
        stem, _, ext = name.rpartition(".")

        if kind == "drop":
            files[dataset].pop(i)
        elif kind == "extension":
            files[dataset][i] = f"{stem}.{rng.choice(['jpg', 'jpeg', 'JPEG', 'Jpg'])}"
        elif kind == "lowercase":
            files[dataset][i] = name.lower()
        elif kind == "near_duplicate":
            files[dataset].append(rng.choice([name.lower(), f"{stem}.jpeg", name.upper()]))
        elif kind == "renumber":
            files[dataset][i] = _rename_number(rng, name)
        elif kind == "stray":
            files[dataset].append(
                rng.choice(["notes.txt", f"{stem}.xml", f"{stem}.png", f"{stem}.bin", ".hidden.jpg"])
            )
        elif kind == "non_dji":
            files[dataset][i] = f"IMG_{rng.randint(1, 200)}.jpg"
        elif kind == "unpadded":
            files[dataset][i] = name.replace("_000", "_", 1)
        edits.append(f"{kind} in {dataset}")

    # Sending the same name twice only replaces the file
    files = {dataset: list(dict.fromkeys(names)) for dataset, names in files.items()}
    return drone_model, files, edits


@pytest.mark.parametrize("seed", SEEDS)
def test_random_uploads_accepted_by_the_backend_pass_the_pipeline(pipeline, backend, seed):
    drone_model, files, edits = random_upload(seed)
    assert_handover(
        pipeline, backend, drone_model, files,
        f"seed {seed}, edits: {', '.join(edits) or 'none'}",
    )


def test_random_uploads_are_both_accepted_and_refused():
    """The fuzz is only useful if it produces uploads on both sides of the rules."""
    accepted = 0
    for seed in SEEDS:
        drone_model, files, _ = random_upload(seed)
        sizes = {dataset: {name: 1 for name in names} for dataset, names in files.items()}
        if not upload_rules.solar_problems(drone_model, sizes, config.SOLAR_MAX_FOLDER_BYTES):
            accepted += 1

    assert len(SEEDS) * 0.2 <= accepted <= len(SEEDS) * 0.8, f"{accepted} of {len(SEEDS)} accepted"
