"""Reference data for forms."""

from typing import Annotated

from fastapi import APIRouter, Query

from backend import config, storage, upload_rules
from backend.api.schemas import InspectionType, StorageEstimate, UploadLimits
from database import reference_queries

router = APIRouter(tags=["Reference"])

Size = Annotated[int, Query(ge=0, description="Bytes")]


@router.get("/drone-models", response_model=list[str])
def list_drone_models(inspection_type: Annotated[InspectionType, Query()]):
    """The drone models that may be chosen for an inspection type."""
    return reference_queries.get_drone_models(inspection_type)


@router.get("/upload-limits", response_model=UploadLimits)
def upload_limits():
    """Limits and accepted file types, to set up the upload form.

    A form may use them for its file pickers and hints. Whether an upload is
    acceptable is for `POST /solar/reports/check` and `POST /row/reports/check`
    to say.
    """
    return {
        "solar_max_folder_size": config.SOLAR_MAX_FOLDER_BYTES,
        "solar_file_types": upload_rules.all_solar_file_types(
            reference_queries.get_drone_models("solar")
        ),
        "row_file_types": {
            kind: list(types) for kind, types in upload_rules.ROW_FILE_TYPES.items()
        },
        "report_name_pattern": upload_rules.REPORT_NAME_PATTERN,
    }


@router.get("/storage", response_model=StorageEstimate)
def estimate_storage(
    inspection_type: Annotated[InspectionType, Query()],
    mapping: Size = 0,
    thermal_eo: Size = 0,
    thermal_ir: Size = 0,
    video: Size = 0,
    srt: Size = 0,
):
    """Whether there is enough free disk space for a new report of these upload sizes.

    Solar uses mapping, thermal_eo and thermal_ir; Right-of-Way uses video and srt.
    Only an estimate: processing creates many intermediate files.
    """

    if inspection_type == "solar":
        path = config.SOLAR_DIR
        required = storage.estimate_solar(mapping, thermal_eo, thermal_ir)
    else:
        path = config.INPUT_DIR
        required = storage.estimate_row(video, srt)

    free = storage.free_bytes(path)

    return {"free": free, "required": required, "sufficient": free >= required}
