"""Reading where and when an image was taken: the Solar form before the check,
and the server for a retry's kept images."""

import io
import os
from datetime import datetime
from pathlib import Path

import pytest

from backend import image_gps
from frontend.components.gps import read_gps, read_image_info
from tests.fakes import jpeg_bytes

TOYOTA = (34.7078268, 137.2998995)


@pytest.mark.parametrize("position", [TOYOTA, (-33.8688, 151.2093), (51.5, -0.1278)])
def test_frontend_and_backend_read_the_same_position(position, tmp_path):
    data = jpeg_bytes(position)
    path = tmp_path / "a.jpg"
    path.write_bytes(data)

    front = read_gps(io.BytesIO(data))
    back = image_gps.file_position(path)

    assert front == back
    assert front == pytest.approx(position, abs=1e-5)


def test_reads_capture_time_and_rewinds():
    taken = datetime(2026, 10, 8, 14, 5, 18)
    data = io.BytesIO(jpeg_bytes(TOYOTA, taken))

    position, when = read_image_info(data)

    assert when == taken
    assert position == pytest.approx(TOYOTA, abs=1e-5)
    assert data.tell() == 0


def test_no_exif_is_none():
    assert read_image_info(io.BytesIO(jpeg_bytes())) == (None, None)


def test_zero_position_is_none():
    assert read_gps(io.BytesIO(jpeg_bytes((0.0, 0.0)))) is None


def test_not_an_image_is_none(tmp_path):
    assert read_image_info(io.BytesIO(b"not a jpeg")) == (None, None)
    (tmp_path / "x.jpg").write_bytes(b"not a jpeg")
    assert image_gps.file_position(tmp_path / "x.jpg") is None
    assert image_gps.file_position(tmp_path / "missing.jpg") is None


def test_backend_cache_sees_a_replaced_file(tmp_path):
    path = tmp_path / "a.jpg"
    path.write_bytes(jpeg_bytes(TOYOTA))
    assert image_gps.file_position(path) == pytest.approx(TOYOTA, abs=1e-5)

    path.write_bytes(jpeg_bytes((51.5, -0.1278)) + b"\0")  # another size
    assert image_gps.file_position(path) == pytest.approx((51.5, -0.1278), abs=1e-5)


SAMPLE = Path(
    os.environ.get("SOLAR_PIPELINE_DIR")
    or Path(__file__).resolve().parents[2] / "Solar"
) / "workspace/test_data/test_toyota_report"


@pytest.mark.skipif(not SAMPLE.exists(), reason="no Solar sample report")
def test_dji_eo_and_ir_pair_read_the_same_place_and_time():
    from backend.upload_rules import distance_m

    eo = sorted((SAMPLE / "thermal/EO").glob("*.JPG"))[0]
    ir = sorted((SAMPLE / "thermal/IR").glob("*.JPG"))[0]
    with eo.open("rb") as e, ir.open("rb") as r:
        (a, ta), (b, tb) = read_image_info(e), read_image_info(r)

    assert a and b
    assert distance_m(a, b) < 10
    assert ta and tb and abs((ta - tb).total_seconds()) < 5
    assert image_gps.file_position(ir) == b
