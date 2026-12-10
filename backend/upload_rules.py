"""The rules uploaded files must follow. The only place they are written down.

Everything here is decided from file names and sizes alone, without opening a
file. What is inside the files is the pipeline's to check.

The rules guarantee the folder the pipeline receives (docs/architecture.md,
"Solar handover"):

    <report_name>/mapping/      JPEG
    <report_name>/thermal/EO/   JPEG
    <report_name>/thermal/IR/   R-JPEG

A problem is {"code", "field", "detail"}: field is the request field or
dataset it is about, detail the message for the user.
"""

import re
from collections import Counter
from pathlib import PurePath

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

# Shared by both inspection types: the name becomes a folder or file name.
REPORT_NAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}"

MAX_FILENAME_BYTES = 200


def solar_file_types(dataset, drone_model):
    """The extensions a dataset accepts for a drone model, e.g. (".jpg", ".jpeg")."""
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

        found = solar_file_problems(dataset, drone_model, sizes)
        found += size_problems(dataset, sum(sizes.values()), limit)
        problems += found

        if not found:
            complete[dataset] = list(sizes)

    return problems + solar_set_problems(drone_model, complete)
