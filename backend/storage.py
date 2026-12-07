"""All access to inspection files on disk."""

import io
import shutil
import zipfile
from pathlib import Path

from backend import config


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


def read_file(path):
    """Return the file's bytes, or None if there is no such file."""

    if not path or not Path(path).exists():
        return None

    return Path(path).read_bytes()


def read_output_file(name):
    return read_file(config.OUTPUT_DIR / name)


def zip_output_files(names):
    """Return (zip buffer, names that could not be found)."""

    buffer = io.BytesIO()
    missing = []

    with zipfile.ZipFile(
        buffer,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
    ) as zip_file:
        for name in names:
            path = config.OUTPUT_DIR / name
            if path.exists():
                zip_file.write(path, arcname=name)
            else:
                missing.append(name)

    buffer.seek(0)

    return buffer, missing
