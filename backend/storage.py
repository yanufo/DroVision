"""All access to inspection files on disk."""

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from backend import config
from backend.errors import InsufficientStorageError


# ==================================================
# FREE DISK SPACE
# ==================================================

def _existing(path):
    """path, or its nearest parent that exists."""

    path = Path(path).absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def free_bytes(path):
    """Free disk space where path is, or will be.

    On WSL2, the Linux file system is a virtual disk that reports its size
    limit, not what Windows has free; config.HOST_DRIVE then caps the result.
    """

    free = shutil.disk_usage(_existing(path)).free

    if config.HOST_DRIVE is not None:
        try:
            free = min(free, shutil.disk_usage(config.HOST_DRIVE).free)
        except OSError:
            pass

    return free


def estimate_solar(mapping=0, thermal_eo=0, thermal_ir=0):
    """Bytes a Solar report may need: uploads, processing files and a margin."""

    return int(
        mapping * config.SOLAR_MAPPING_FACTOR
        + (thermal_eo + thermal_ir) * config.SOLAR_THERMAL_FACTOR
        + config.STORAGE_MARGIN_BYTES
    )


def estimate_row(video=0, srt=0):
    """Bytes a Right-of-Way report may need: uploads, processing files and a margin."""

    return int((video + srt) * config.ROW_FACTOR + config.STORAGE_MARGIN_BYTES)


def file_size(source):
    """Size of a seekable binary file object. Leaves it at the start."""

    source.seek(0, os.SEEK_END)
    size = source.tell()
    source.seek(0)
    return size


def file_head(source, count):
    """The first count bytes of a seekable binary file object. Leaves it at the start."""

    source.seek(0)
    head = source.read(count)
    source.seek(0)
    return head


def ensure_room(path, incoming):
    """Raise InsufficientStorageError if incoming bytes would nearly fill the disk."""

    free = free_bytes(path)

    if free < incoming + config.STORAGE_FLOOR_BYTES:
        raise InsufficientStorageError(
            f"Not enough free disk space to save the files: "
            f"{free / 1024**3:.1f} GB free. Free up space or delete old reports, "
            f"then try again."
        )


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


# What Airflow writes to directories.output for a report: <filename>.<extension>
ROW_OUTPUT_EXTENSIONS = {"report": "html", "video": "mp4"}


def row_output_path(filename, kind):
    """Where the pipeline writes a report's output; kind is "report" or "video"."""
    return config.OUTPUT_DIR / f"{filename}.{ROW_OUTPUT_EXTENSIONS[kind]}"


def delete_output_files(filename):

    if config.OUTPUT_DIR.exists() and filename:
        for path in config.OUTPUT_DIR.iterdir():
            if path.is_file() and path.name.startswith(f"{filename}."):
                path.unlink()


def find_row_debug_video(filename):
    """Return the debug video of a Right-of-Way report, or None.

    While the pipeline runs, <filename>.json next to the upload has a
    vp_upload_path whose sibling folder "Debug" holds the video. The JSON is
    gone once the run has finished; then the video is found in
    Logs/<uav>/<date>/<run time>/Debug/<filename>.mp4. A re-upload with the
    same name gets a new run folder, so the newest one wins.
    """

    try:
        data = json.loads((config.INPUT_DIR / f"{filename}.json").read_text())
        debug_dir = Path(data["vp_upload_path"]).parent / "Debug"
        videos = sorted(path for path in debug_dir.glob("*.mp4") if path.is_file())
        if videos:
            return videos[0]
    except (OSError, ValueError, KeyError, TypeError):
        pass

    logged = [
        (path.stat().st_mtime, path)
        for path in (config.INPUT_DIR / "Logs").glob(f"*/*/*/Debug/{filename}.mp4")
        if path.is_file()
    ]

    return max(logged)[1] if logged else None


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


def solar_images(report_name, dataset):
    """The complete images of a dataset, as Paths."""
    folder = solar_report_dir(report_name) / config.SOLAR_DATASETS[dataset]
    return [
        path
        for path in folder.glob("*")
        if path.is_file() and path.suffix != ".part"
    ]


def solar_file_sizes(report_name, dataset):
    """Return {name: size in bytes} of the complete files of a dataset."""
    return {
        path.name: path.stat().st_size
        for path in solar_images(report_name, dataset)
    }


def count_solar_files(report_name):
    """Return {dataset: number of complete images}."""
    return {
        dataset: len(solar_images(report_name, dataset))
        for dataset in config.SOLAR_DATASETS
    }


def solar_file_summary(report_name):
    """Return {dataset: {"file_count", "total_size"}} of the complete images."""
    summary = {}

    for dataset in config.SOLAR_DATASETS:
        images = solar_images(report_name, dataset)
        summary[dataset] = {
            "file_count": len(images),
            "total_size": sum(path.stat().st_size for path in images),
        }

    return summary


def clear_solar_dataset(report_name, dataset):
    """Delete the images of one dataset. Subfolders (thermal/EO, thermal/IR) stay."""
    folder = solar_report_dir(report_name) / config.SOLAR_DATASETS[dataset]

    for path in folder.glob("*"):
        if path.is_file():
            path.unlink(missing_ok=True)


def rename_solar_dir(old_name, new_name):
    """Raises FileExistsError if the new name has a folder."""
    target = solar_report_dir(new_name)

    if target.exists():
        raise FileExistsError(target)

    solar_report_dir(old_name).rename(target)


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
