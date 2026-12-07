"""All access to inspection files on disk."""

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from backend import config


# ==================================================
# RIGHT-OF-WAY
# ==================================================

def save_input_files(filename, video, srt):
    """Save the uploaded file objects, then create the Airflow trigger file."""

    config.INPUT_DIR.mkdir(parents=True, exist_ok=True)

    for source, extension in ((video, "mp4"), (srt, "srt")):
        source.seek(0)
        with open(config.INPUT_DIR / f"{filename}.{extension}", "wb") as f:
            shutil.copyfileobj(source, f)

    # Must come last: Airflow starts processing when this file appears.
    (config.INPUT_DIR / f"{filename}.dropbox").touch()


def delete_input_files(filename):
    """Usually Airflow cleans these up, but just in case."""

    if config.INPUT_DIR.exists() and filename:
        for path in config.INPUT_DIR.iterdir():
            if path.is_file() and path.stem == filename:
                path.unlink()


def delete_output_files(filename):

    if config.OUTPUT_DIR.exists() and filename:
        for path in config.OUTPUT_DIR.iterdir():
            if path.is_file() and path.name.startswith(f"{filename}."):
                path.unlink()


def find_file(path):
    """Return the Path, or None if there is no such file."""

    if not path or not Path(path).is_file():
        return None

    return Path(path)


def zip_files(files):
    """Zip (path, name in the zip) pairs into a temporary file.

    Returns its Path. The caller deletes it.
    """

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp:
        path = Path(temp.name)

        try:
            with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zip_file:
                for source, name in files:
                    zip_file.write(source, arcname=name)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    return path


# ==================================================
# SOLAR
# ==================================================

def solar_report_dir(report_name):
    return config.SOLAR_DIR / report_name


def _make_shared_dir(path):
    """Create a folder with the owner and permissions of its parent.

    The backend runs as root in Docker. Airflow may not, and must still be
    able to write into the report folder.
    """

    path.mkdir()
    parent = path.parent.stat()

    if os.geteuid() == 0:
        os.chown(path, parent.st_uid, parent.st_gid)

    path.chmod(parent.st_mode & 0o7777)


def create_solar_dirs(report_name):
    """Create the input folders. Raises FileExistsError if the report has a folder."""

    config.SOLAR_DIR.mkdir(parents=True, exist_ok=True)
    root = solar_report_dir(report_name)
    _make_shared_dir(root)

    try:
        for dataset in config.SOLAR_DATASETS.values():
            path = root
            for part in Path(dataset).parts:
                path = path / part
                if not path.exists():
                    _make_shared_dir(path)
    except OSError:
        shutil.rmtree(root, ignore_errors=True)
        raise


def save_solar_file(report_name, dataset, filename, source):
    """Save one image. Until it is complete, it is called <filename>.part."""

    target = solar_report_dir(report_name) / config.SOLAR_DATASETS[dataset] / filename
    partial = target.with_name(f"{filename}.part")

    try:
        with open(partial, "wb") as f:
            shutil.copyfileobj(source, f, 1024 * 1024)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def count_solar_files(report_name):
    """Return {dataset: number of complete images}."""

    root = solar_report_dir(report_name)

    return {
        dataset: sum(
            1
            for path in (root / folder).glob("*")
            if path.is_file() and path.suffix != ".part"
        )
        for dataset, folder in config.SOLAR_DATASETS.items()
    }


def write_solar_metadata(report_name, metadata):

    target = solar_report_dir(report_name) / "report_metadata.json"
    partial = target.with_name(f"{target.name}.part")
    partial.write_text(
        json.dumps(metadata, indent=4, ensure_ascii=False),
        encoding="utf-8",
    )
    partial.replace(target)


def find_solar_html(report_name, newer_than):
    """Return the newest non-empty HTML report written since a timestamp, or None."""

    outputs = solar_report_dir(report_name) / config.SOLAR_OUTPUTS
    candidates = [
        (path.stat().st_mtime, path)
        for path in outputs.glob(config.SOLAR_REPORT_PATTERN)
        if path.is_file() and path.stat().st_size > 0
    ]
    candidates = [item for item in candidates if item[0] >= newer_than]

    return max(candidates)[1] if candidates else None


def delete_solar_dir(report_name):
    shutil.rmtree(solar_report_dir(report_name), ignore_errors=True)
