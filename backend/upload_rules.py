"""The rules a new report's fields and files must follow.

Every rule that can be decided from the request alone is written down here;
backend/api and the services take them from this module. Checks that need the
database or the disk (duplicate names, an incomplete upload) are in the
services, and the drone models allowed come from the database
(backend/validation.py).

Everything here is decided from file names, sizes and, on upload, the first
bytes of each file, without opening a file itself. What is inside the images
beyond that is the pipeline's to check. location_warnings() is advice, not a
rule: it compares the images' GPS positions and never stops a report.

The rules guarantee the folder the pipeline receives (docs/architecture.md,
"Solar handover"):

    <report_name>/mapping/      JPEG
    <report_name>/thermal/EO/   JPEG
    <report_name>/thermal/IR/   R-JPEG

A problem is {"code", "field", "detail"}: field is the request field or
dataset it is about, detail the message for the user.
"""

import math
import re
from collections import Counter
from pathlib import PurePath
from statistics import median

from backend.errors import ValidationError

# ==================================================
# FILE TYPES
# ==================================================

SOLAR_DATASETS = {
    "mapping": "Mapping mission: EO images",
    "thermal_eo": "Thermal mission: EO images",
    "thermal_ir": "Thermal mission: IR images",
}

# Every Solar dataset of every supported drone model is JPEG.
JPEG = (".jpg", ".jpeg")

# Drones whose files carry the DJI capture number, "..._0001_T.JPG". A thermal
# EO image and its IR image share that number.
DJI_NUMBERED = {"DJI M4T", "DJI M4TD"}

ROW_FILE_TYPES = {"video": (".mp4",), "srt": (".srt",)}

# Right-of-Way fields. The UAV ID is text, so that leading zeros survive in
# the filename.
UAV_ID_PATTERN = r"[0-9]{1,9}"
SAFE_CLEARANCE_MIN = 0
SAFE_CLEARANCE_MAX = 200   # metres; also a CHECK in the database schema

# Shared by both inspection types: the name becomes a folder or file name.
REPORT_NAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}"

MAX_FILENAME_BYTES = 200


def solar_file_types(dataset, drone_model):
    """The extensions a dataset accepts for a drone model, e.g. (".jpg", ".jpeg").

    Every drone model offered for Solar takes JPEG in every dataset today. A
    model with other types (DrN-25: .bin and .xml in thermal_ir) is added
    here; the API already reports the types per model and dataset.
    """
    return JPEG


def all_solar_file_types(drone_models):
    """{drone model: {dataset: [extensions]}}, for the upload rules endpoint."""
    return {
        drone: {
            dataset: list(solar_file_types(dataset, drone))
            for dataset in SOLAR_DATASETS
        }
        for drone in drone_models
    }


# ==================================================
# PROBLEMS
# ==================================================

def problem(field, detail):
    return {"code": "invalid_request", "field": field, "detail": detail}


def warning(code, field, detail):
    """Like a problem, but the user may go ahead anyway."""
    return {"code": code, "field": field, "detail": detail}


def raise_first(problems):
    """Raise ValidationError for the first problem, if there is one."""
    if problems:
        raise ValidationError(problems[0]["detail"], problems[0]["field"])


def _list(names, most=3):
    """'a.jpg, b.jpg and 4 more'"""
    names = sorted(names)
    text = ", ".join(names[:most])
    if len(names) > most:
        text += f" and {len(names) - most} more"
    return text


def _types_text(types):
    return ", ".join(types)


def _suffix(name):
    return PurePath(name).suffix.lower()


def _stem(name):
    return PurePath(name).stem


# ==================================================
# REPORT INFORMATION
# ==================================================

def report_name_problems(report_name):
    if not report_name:
        return [problem("report_name", "Please enter a report name.")]
    if not re.fullmatch(REPORT_NAME_PATTERN, report_name):
        return [problem(
            "report_name",
            "The report name may only contain letters, digits, '_' and '-', "
            "and must start with a letter or digit (at most 100 characters).",
        )]
    return []


def uav_id_problems(uav_id):
    if uav_id and not re.fullmatch(UAV_ID_PATTERN, uav_id):
        return [problem("uav_id", "The UAV ID may only contain digits (at most 9).")]
    return []


def safe_clearance_problems(clearance):
    if clearance is not None and not SAFE_CLEARANCE_MIN <= clearance <= SAFE_CLEARANCE_MAX:
        return [problem(
            "safe_clearance",
            f"The Safe Clearance Distance must be {SAFE_CLEARANCE_MIN} to "
            f"{SAFE_CLEARANCE_MAX} m.",
        )]
    return []


def drone_model_problems(drone_model, allowed):
    if not drone_model:
        return [problem("drone_model", "Please choose a drone model.")]
    if drone_model not in allowed:
        return [problem(
            "drone_model",
            f"Please choose one of these drone models: {', '.join(allowed)}.",
        )]
    return []


def required_problems(values, messages):
    """values {field: value}; messages {field: message if it is empty}."""
    return [
        problem(field, message)
        for field, message in messages.items()
        if values.get(field) in (None, "")
    ]


# ==================================================
# FILES, ONE BY ONE
# ==================================================

def is_plain_filename(name):
    """No folders, no hidden files, nothing a file system could trip over."""
    return bool(
        name
        and len(name.encode()) <= MAX_FILENAME_BYTES
        and not name.startswith(".")
        and not re.search(r'[/\\\x00-\x1f]', name)
    )


def file_problems(field, label, names, types, drone_model=None):
    """Names that are not plain file names or not of an accepted type."""

    names = list(names)
    unsafe = [name for name in names if not is_plain_filename(name)]
    if unsafe:
        return [problem(
            field,
            f"'{label}' contains file names that cannot be saved: "
            f"{_list(repr(name) for name in unsafe)}. Use plain file names.",
        )]

    wrong = [name for name in names if _suffix(name) not in types]
    if wrong:
        drone = f" for {drone_model}" if drone_model else ""
        return [problem(
            field,
            f"'{label}' accepts only {_types_text(types)} files{drone}, "
            f"but contains {len(wrong)} other file(s): {_list(wrong)}.",
        )]

    return []


# Every JPEG starts with these bytes: start of image, then a marker.
JPEG_SIGNATURE = b"\xff\xd8\xff"
HEAD_BYTES = len(JPEG_SIGNATURE)


def content_problems(dataset, heads):
    """Files named .jpg that are not JPEG images.

    heads: {name: the file's first HEAD_BYTES bytes}.
    """
    fake = [name for name, head in heads.items() if not head.startswith(JPEG_SIGNATURE)]
    if fake:
        return [problem(
            dataset,
            f"'{SOLAR_DATASETS[dataset]}' has {len(fake)} file(s) named "
            f"{_types_text(JPEG)} that are not JPEG images: {_list(fake)}.",
        )]
    return []


def empty_problems(field, label, sizes):
    """Files of 0 bytes. sizes: {name: size}."""
    empty = [name for name, size in sizes.items() if size == 0]
    if empty:
        return [problem(
            field,
            f"'{label}' contains {len(empty)} empty file(s): {_list(empty)}. "
            "Please choose files that are not empty.",
        )]
    return []


def solar_file_problems(dataset, drone_model, names):
    return file_problems(
        dataset,
        SOLAR_DATASETS[dataset],
        names,
        solar_file_types(dataset, drone_model),
        drone_model,
    )


def size_problems(dataset, total, limit):
    if total > limit:
        return [problem(
            dataset,
            f"'{SOLAR_DATASETS[dataset]}' may be at most {limit / 1024**3:g} GB "
            f"in total.",
        )]
    return []


# ==================================================
# SOLAR FILES, AS A WHOLE
# ==================================================
# These need every file of a dataset, so they run on /check and at submit,
# not on each upload batch.

def _duplicate_problems(dataset, names):
    """Names that differ only in case or JPEG extension, e.g. a.jpg and A.JPEG.

    The pipeline pairs files by name without regard to case.
    """
    stems = Counter(_stem(name).casefold() for name in names)
    repeated = sorted(stem for stem, count in stems.items() if count > 1)
    if repeated:
        return [problem(
            dataset,
            f"'{SOLAR_DATASETS[dataset]}' has several files called "
            f"{_list(repeated)}, differing only in case or extension. "
            "File names must be unique.",
        )]
    return []


def natural_key(name):
    """IMG_2 before IMG_10, as the pipeline sorts them."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", _stem(name))
    ]


DJI_NUMBER = re.compile(r"_(\d{4})(?:_[A-Za-z]+)?$")


def _dji_number(name):
    match = DJI_NUMBER.search(_stem(name))
    return match.group(1) if match else None


def _thermal_pair_problems(drone_model, eo, ir):
    """Thermal EO and IR images are pairs: same number, same capture."""

    eo = sorted(eo, key=natural_key)
    ir = sorted(ir, key=natural_key)

    if len(eo) != len(ir):
        return [problem(
            "thermal_ir",
            f"'{SOLAR_DATASETS['thermal_eo']}' has {len(eo)} images but "
            f"'{SOLAR_DATASETS['thermal_ir']}' has {len(ir)}. Thermal EO and "
            "IR images must be pairs with the same field of view, one EO image "
            "for each IR image.",
        )]

    if drone_model in DJI_NUMBERED:
        misaligned = [
            f"{e} / {r}" for e, r in zip(eo, ir)
            if _dji_number(e) is None or _dji_number(e) != _dji_number(r)
        ]
        if misaligned:
            return [problem(
                "thermal_ir",
                f"{len(misaligned)} thermal EO and IR image(s) do not have the "
                f"same capture number, such as {_list(misaligned, 2)}. Is an "
                "image missing from one of the folders?",
            )]

    return []


def solar_set_problems(drone_model, files):
    """Problems of the datasets together. files: {dataset: [names]}, complete."""

    problems = []

    for dataset, names in files.items():
        problems += _duplicate_problems(dataset, names)

    if not problems and "thermal_eo" in files and "thermal_ir" in files:
        problems += _thermal_pair_problems(
            drone_model, files["thermal_eo"], files["thermal_ir"]
        )

    return problems


def solar_problems(drone_model, files, limit):
    """Every file problem of a Solar report.

    files: {dataset: {name: size}} with the complete content of each dataset.
    A dataset that is missing or empty is reported as such.
    """

    problems = []
    complete = {}

    for dataset, label in SOLAR_DATASETS.items():
        sizes = files.get(dataset) or {}

        if not sizes:
            problems.append(problem(dataset, f"Please choose a folder for '{label}'."))
            continue

        found = (
            solar_file_problems(dataset, drone_model, sizes)
            or empty_problems(dataset, label, sizes)
        )
        found += size_problems(dataset, sum(sizes.values()), limit)
        problems += found

        if not found:
            complete[dataset] = list(sizes)

    return problems + solar_set_problems(drone_model, complete)


# ==================================================
# SOLAR LOCATIONS: WARNINGS, NOT PROBLEMS
# ==================================================
# All three datasets should come from the same inspection area. If they do
# not, the report may make no sense, but it can still be made: the user is
# warned and decides. The client reads the positions from the images' EXIF
# before sending them; nothing here opens a file.

EARTH_RADIUS_M = 6_371_000

# A dataset mixes locations if more than this share of its images lie
# farther than the radius from the rest.
STRAY_SHARE = 0.1

LOCATION_ADVICE = (
    "All folders should be from the same inspection area. Processing can "
    "continue, but the report may not make sense."
)


def distance_m(a, b):
    """Great-circle distance in metres between two (lat, lon) in degrees."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, h)))


def _distance_text(metres):
    if metres < 1000:
        return f"{metres:.0f} m"
    return f"{metres / 1000:.1f} km"


def _centre(points):
    """The median position: a few stray images do not move it."""
    return (median(p[0] for p in points), median(p[1] for p in points))


def location_warnings(locations, radius_m):
    """Warnings when the datasets were not taken over the same area.

    locations: {dataset: [(lat, lon) or None for each image]}, None for an
    image without a GPS position. A dataset left out was not looked at.
    radius_m: how far apart images of one inspection area may be.
    """

    warnings = []
    centres = {}

    for dataset, points in locations.items():
        if not points:
            continue
        label = SOLAR_DATASETS[dataset]
        known = [tuple(p) for p in points if p is not None]

        missing = len(points) - len(known)
        if missing:
            warnings.append(warning(
                "location_unknown",
                dataset,
                f"{missing} of {len(points)} images in '{label}' have no GPS "
                "position, so where they were taken could not be checked.",
            ))

        if not known:
            continue

        centre = centres[dataset] = _centre(known)
        strays = [p for p in known if distance_m(p, centre) > radius_m]
        if len(strays) > STRAY_SHARE * len(known):
            warnings.append(warning(
                "location_spread",
                dataset,
                f"'{label}' mixes locations: {len(strays)} of {len(known)} "
                f"images were taken more than {_distance_text(radius_m)} from "
                f"the rest of the folder. {LOCATION_ADVICE}",
            ))

    far = {
        dataset: [
            distance_m(centre, other)
            for name, other in centres.items() if name != dataset
        ]
        for dataset, centre in centres.items()
    }
    odd = [
        dataset for dataset, distances in far.items()
        if distances and min(distances) > radius_m
    ]

    if len(odd) == 1:
        dataset = odd[0]
        warnings.append(warning(
            "location_mismatch",
            dataset,
            f"'{SOLAR_DATASETS[dataset]}' was taken about "
            f"{_distance_text(min(far[dataset]))} from the other folders. "
            f"{LOCATION_ADVICE}",
        ))
    elif odd:
        labels = " and ".join(f"'{SOLAR_DATASETS[d]}'" for d in odd)
        widest = max(max(far[d]) for d in odd)
        warnings.append(warning(
            "location_mismatch",
            None,
            f"{labels} were taken in different places, up to "
            f"{_distance_text(widest)} apart. {LOCATION_ADVICE}",
        ))

    return warnings
