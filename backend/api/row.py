"""Right-of-Way endpoints."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import NaiveDatetime
from starlette.background import BackgroundTask

from backend import row_service, upload_rules
from backend.api.schemas import (
    ArchiveRequest,
    CheckResult,
    CreatedReport,
    Order,
    ReportStatus,
    RowCheck,
    RowReport,
    RowStatus,
    Stripped,
    errors,
)
from backend.errors import NotFoundError

router = APIRouter(prefix="/row/reports", tags=["Right-of-Way"])

RowSort = Literal[
    "created",
    "report_name",
    "filename",
    "drone_model",
    "uav_id",
    "inspection_datetime",
    "safe_clearance_distance",
    "status",
]


@router.get("", response_model=list[RowReport])
def list_reports(
    search: Annotated[
        str | None,
        Query(description="Part of the report name or filename"),
    ] = None,
    drone_model: Annotated[list[str] | None, Query()] = None,
    uav_id: Annotated[list[str] | None, Query()] = None,
    status: Annotated[list[RowStatus] | None, Query()] = None,
    date_from: Annotated[date | None, Query(description="Inclusive")] = None,
    date_to: Annotated[date | None, Query(description="Inclusive")] = None,
    clearance_min: int | None = None,
    clearance_max: int | None = None,
    sort: RowSort = "created",
    order: Order = "desc",
):
    """Repeat `drone_model`, `uav_id` or `status` to accept several values."""
    return row_service.list_reports(
        search=search,
        drone_models=drone_model,
        uav_ids=uav_id,
        statuses=status,
        date_from=date_from,
        date_to=date_to,
        clearance_min=clearance_min,
        clearance_max=clearance_max,
        sort=sort,
        order=order,
    )


@router.post(
    "",
    status_code=201,
    response_model=CreatedReport,
    responses=errors(400, 409),
)
def create_report(
    report_name: Annotated[
        Stripped,
        Form(description="Unique. Letters, digits, '_' and '-' only. Display only for now."),
    ],
    drone_model: Annotated[
        Stripped, Form(description="One of GET /drone-models?inspection_type=row")
    ],
    # Text, because leading zeros must survive in the filename.
    uav_id: Annotated[
        str, Form(pattern=f"^{upload_rules.UAV_ID_PATTERN}$", description="Digits only")
    ],
    # Without a timezone: the database stores local time, as entered in the UI.
    inspection_datetime: Annotated[NaiveDatetime, Form()],
    safe_clearance: Annotated[int, Form(
        ge=upload_rules.SAFE_CLEARANCE_MIN,
        le=upload_rules.SAFE_CLEARANCE_MAX,
        description="Metres",
    )],
    video: Annotated[UploadFile, File(description="MP4 file")],
    srt: Annotated[UploadFile, File(description="SRT file")],
):
    """Upload an inspection. Processing starts by itself.

    UAV ID, inspection date/time and safe clearance together must be unique:
    they make the filename the pipeline works with.
    """
    report_id = row_service.create_report(
        report_name=report_name,
        drone_model=drone_model,
        uav_id=uav_id,
        inspection_dt=inspection_datetime,
        safe_clearance=safe_clearance,
        video=video.file,
        srt=srt.file,
        video_name=video.filename,
        srt_name=srt.filename,
    )

    return {"id": report_id}


@router.post("/check", response_model=CheckResult)
def check_report(check: RowCheck):
    """Everything that would go wrong, before the video is sent.

    Send the form as it stands and the names and sizes of the two files.
    Every problem comes back, each with the field it is about; none means
    `POST /row/reports` will accept the report. It runs the same checks.
    """
    details = check.model_dump(exclude={"video", "srt"})
    files = {
        kind: (info.name, info.size) if info else None
        for kind, info in (("video", check.video), ("srt", check.srt))
    }
    return {"problems": row_service.check_report(details, files)}


# Must come before /{report_id}
@router.get("/statuses", response_model=list[ReportStatus])
def get_statuses(ids: Annotated[list[int], Query()]):
    """Only the statuses, for frequent polling. Unknown IDs are left out."""
    return [
        {"id": report_id, "status": status}
        for report_id, status in row_service.get_statuses(ids).items()
    ]


@router.post("/archive", response_class=FileResponse, responses=errors(404))
def download_archive(request: ArchiveRequest):
    """ZIP with the files of several reports.

    The `X-Missing-Files` header lists files that do not exist, separated by commas.
    """
    path, missing = row_service.build_zip(request.report_ids, request.files)

    return FileResponse(
        path,
        filename="reports.zip",
        media_type="application/zip",
        headers={"X-Missing-Files": ",".join(missing)},
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@router.get("/{report_id}", response_model=RowReport, responses=errors(404))
def get_report(report_id: int):
    return row_service.get_report(report_id)


@router.delete("/{report_id}", status_code=204, responses=errors(404, 502))
def delete_report(report_id: int):
    """Stop processing and delete the report with all its files."""
    row_service.delete_report(report_id)


@router.get(
    "/{report_id}/files/{kind}",
    response_class=FileResponse,
    responses=errors(404),
)
def download_file(report_id: int, kind: Literal["report", "video", "debug"]):
    """`report` is HTML, `video` and `debug` are MP4. Range requests work."""
    path = row_service.find_report_file(row_service.get_report(report_id), kind)

    if path is None:
        raise NotFoundError("File not found.")

    return FileResponse(path, filename=path.name)
