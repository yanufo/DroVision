"""Request and response bodies. These are the contract with the frontend."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, StringConstraints

Order = Literal["asc", "desc"]
RowStatus = Literal["Queued", "Processing", "Completed", "Failed"]
SolarStatus = Literal["Uploading", "Queued", "Processing", "Completed", "Failed"]
InspectionType = Literal["row", "solar"]
# The keys of upload_rules.SOLAR_DATASETS
SolarDataset = Literal["mapping", "thermal_eo", "thermal_ir"]


# Leading and trailing spaces removed; the service's checks say what is wrong.
Stripped = Annotated[str, StringConstraints(strip_whitespace=True)]


def text(max_length):
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
    ]


class ErrorResponse(BaseModel):
    code: str = Field(description="Stable identifier for programs.")
    detail: str = Field(description="Message that can be shown to the user.")
    field: str | None = Field(
        default=None,
        description="The request field or dataset the error is about, if any. "
        "Left out otherwise.",
    )

    model_config = ConfigDict(json_schema_extra={
        "example": {"code": "not_found", "detail": "Report not found."},
    })


class CreatedReport(BaseModel):
    id: int


class ReportStatus(BaseModel):
    id: int
    status: RowStatus | SolarStatus


class RowReport(BaseModel):
    id: int
    report_name: str = Field(description="Entered by the user. Display only for now.")
    filename: str = Field(
        description="<uav>_<date>_<time>_<clearance>, the name the pipeline uses.",
    )
    drone_model: str
    uav_id: str
    inspection_datetime: datetime = Field(description="Local time, as entered.")
    safe_clearance_distance: int = Field(description="Metres.")
    status: RowStatus
    error_message: str | None = Field(description="Why the report failed.")
    created_at: datetime = Field(description="UTC.")
    updated_at: datetime = Field(description="UTC.")


class ArchiveRequest(BaseModel):
    report_ids: list[int] = Field(min_length=1)
    files: list[Literal["report", "video"]] = Field(min_length=1)


class SolarArchiveRequest(BaseModel):
    report_ids: list[int] = Field(min_length=1)


class NewSolarReport(BaseModel):
    report_name: text(100) = Field(
        description="Unique. Letters, digits, '_' and '-' only.",
    )
    drone_model: text(100)
    inspection_site: text(200)
    uav_id: text(50)
    inspection_datetime: NaiveDatetime = Field(
        description="Local time without a timezone.",
    )

    model_config = ConfigDict(json_schema_extra={"example": {
        "report_name": "20261126_meiji",
        "drone_model": "DJI M4TD",
        "inspection_site": "Meiji Solar Farm",
        "uav_id": "15001",
        "inspection_datetime": "2026-11-26T12:00:00",
    }})


class SolarReport(BaseModel):
    id: int
    report_name: str
    drone_model: str
    inspection_site: str
    uav_id: str
    inspection_datetime: datetime = Field(description="Local time, as entered.")
    status: SolarStatus
    error_message: str | None = Field(description="Why the report failed.")
    created_at: datetime = Field(description="UTC.")
    updated_at: datetime = Field(description="UTC.")


class DatasetFiles(BaseModel):
    file_count: int = Field(description="Images now in the dataset.")


class DatasetSummary(BaseModel):
    file_count: int
    total_size: int = Field(description="Bytes.")


class SolarFiles(BaseModel):
    """The images on the server, per dataset."""
    mapping: DatasetSummary
    thermal_eo: DatasetSummary
    thermal_ir: DatasetSummary


class ExpectedFiles(BaseModel):
    mapping: int = Field(ge=1)
    thermal_eo: int = Field(ge=1)
    thermal_ir: int = Field(ge=1)


class SubmitRequest(BaseModel):
    expected_files: ExpectedFiles | None = Field(
        default=None,
        description="Number of images sent per dataset. Optional for a retry.",
    )


# ==================================================
# CHECKS BEFORE UPLOADING
# ==================================================

class Problem(BaseModel):
    code: str = Field(description="Stable identifier for programs.")
    field: str | None = Field(
        description="The request field or dataset the problem is about, e.g. "
        "`report_name` or `thermal_ir`.",
    )
    detail: str = Field(description="Message that can be shown to the user.")


class CheckResult(BaseModel):
    problems: list[Problem] = Field(description="Empty if the report can be sent.")
    warnings: list[Problem] = Field(
        default=[],
        description="Advice the user may override, e.g. Solar folders taken in "
        "different places. Never stops a report.",
    )


Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]


class FileInfo(BaseModel):
    name: str = Field(description="File name without folders.")
    size: int = Field(ge=0, description="Bytes.")


class SolarCheck(BaseModel):
    """The form as it stands: every field may still be empty."""
    report_name: str = ""
    drone_model: str = ""
    inspection_site: str = ""
    uav_id: str = ""
    inspection_datetime: NaiveDatetime | None = None
    files: dict[SolarDataset, list[FileInfo]] = Field(
        default={},
        description="The files about to be sent, per dataset.",
    )
    report_id: int | None = Field(
        default=None,
        description="A `Failed` report about to be retried. Its datasets left "
        "out of `files` keep their uploaded files, which are checked instead.",
    )
    locations: dict[
        SolarDataset,
        list[tuple[Latitude, Longitude] | None],
    ] = Field(
        default={},
        description="Optional. The GPS position [latitude, longitude] of each "
        "image about to be sent, per dataset, null for an image without one. "
        "Gives `warnings` if the datasets were taken in different places.",
    )

    model_config = ConfigDict(str_strip_whitespace=True, json_schema_extra={"example": {
        "report_name": "20261126_meiji",
        "drone_model": "DJI M4TD",
        "inspection_site": "Meiji Solar Farm",
        "uav_id": "15001",
        "inspection_datetime": "2026-11-26T12:00:00",
        "files": {
            "mapping": [{"name": "DJI_0001.JPG", "size": 12000000}],
            "thermal_eo": [{"name": "DJI_0002_V.JPG", "size": 9000000}],
            "thermal_ir": [{"name": "DJI_0002_T.JPG", "size": 1500000}],
        },
    }})


class RowCheck(BaseModel):
    """The form as it stands: every field may still be empty."""
    report_name: str = ""
    drone_model: str = ""
    uav_id: str = ""
    inspection_datetime: NaiveDatetime | None = None
    safe_clearance: int | None = Field(default=None, description="Metres.")
    video: FileInfo | None = None
    srt: FileInfo | None = None

    model_config = ConfigDict(str_strip_whitespace=True)


def errors(*status_codes):
    """The responses argument of an endpoint, for the documentation."""
    return {code: {"model": ErrorResponse} for code in status_codes}


class UploadLimits(BaseModel):
    """What a form needs to set up its inputs. The checks themselves are
    the /check endpoints'."""
    solar_max_folder_size: int = Field(
        description="Bytes a Solar dataset may hold in total.",
    )
    solar_datasets: dict[SolarDataset, str] = Field(
        description="Dataset -> label to show, in the order of the form.",
    )
    solar_file_types: dict[str, dict[str, list[str]]] = Field(
        description="Drone model -> dataset -> accepted extensions, e.g. `.jpg`.",
    )
    row_file_types: dict[str, list[str]] = Field(
        description="`video` and `srt` -> accepted extensions.",
    )
    report_name_pattern: str = Field(
        description="Regular expression a report name must match in full.",
    )
    uav_id_pattern: str = Field(
        description="Regular expression a Right-of-Way UAV ID must match in full.",
    )
    safe_clearance_range: tuple[int, int] = Field(
        description="Lowest and highest Right-of-Way safe clearance distance, in metres.",
    )


class StorageEstimate(BaseModel):
    free: int = Field(description="Free bytes where the report's files are saved.")
    required: int = Field(
        description="Bytes the report may need: uploads, processing files and a margin.",
    )
    sufficient: bool = Field(description="Whether free is at least required.")


class Notification(BaseModel):
    id: int
    report_id: int
    inspection_type: InspectionType
    report_name: str
    status: Literal["Completed", "Failed"]
    message: str | None = Field(description="Why the report failed. None when Completed.")
    created_at: datetime = Field(description="UTC.")
    is_read: bool


class Notifications(BaseModel):
    unread: int = Field(description="Unread notifications in total, not only those listed.")
    items: list[Notification] = Field(description="Newest first.")


class MarkRead(BaseModel):
    up_to_id: int = Field(
        description="Notifications with this ID or lower become read. Newer ones stay unread.",
    )
