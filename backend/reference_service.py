"""Reference data for the forms, called by backend/api/reference.py."""

from backend import config, storage, upload_rules
from database import reference_queries


def drone_models(inspection_type):
    """The drone models that may be chosen for "row" or "solar"."""
    return reference_queries.get_drone_models(inspection_type)


def upload_limits():
    """What a form needs to set up its inputs (schemas.UploadLimits)."""
    return {
        "solar_max_folder_size": config.SOLAR_MAX_FOLDER_BYTES,
        "solar_datasets": dict(upload_rules.SOLAR_DATASETS),
        "solar_file_types": upload_rules.all_solar_file_types(drone_models("solar")),
        "row_file_types": {
            kind: list(types) for kind, types in upload_rules.ROW_FILE_TYPES.items()
        },
        "report_name_pattern": upload_rules.REPORT_NAME_PATTERN,
        "uav_id_pattern": upload_rules.UAV_ID_PATTERN,
        "safe_clearance_range": [
            upload_rules.SAFE_CLEARANCE_MIN,
            upload_rules.SAFE_CLEARANCE_MAX,
        ],
    }


def estimate_storage(inspection_type, mapping=0, thermal_eo=0, thermal_ir=0, video=0, srt=0):
    """{free, required, sufficient} in bytes for a new report of these upload sizes.

    Solar uses mapping, thermal_eo and thermal_ir; Right-of-Way video and srt.
    """
    if inspection_type == "solar":
        path = config.SOLAR_DIR
        required = storage.estimate_solar(mapping, thermal_eo, thermal_ir)
    else:
        path = config.INPUT_DIR
        required = storage.estimate_row(video, srt)

    free = storage.free_bytes(path)

    return {"free": free, "required": required, "sufficient": free >= required}
