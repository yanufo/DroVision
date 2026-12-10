"""Solar endpoints."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from backend import solar_service
from backend.api.schemas import (
    CheckResult,
    CreatedReport,
    DatasetFiles,
    NewSolarReport,
    Order,
    ReportStatus,
    SolarArchiveRequest,
    SolarCheck,
    SolarFiles,
    SolarReport,
    SolarStatus,
    SubmitRequest,
    errors,
)
from backend.errors import NotFoundError

router = APIRouter(prefix="/solar/reports", tags=["Solar"])

Dataset = Literal["mapping", "thermal_eo", "thermal_ir"]

SolarSort = Literal[
    "created",
    "report_name",
    "inspection_site",
    "drone_model",
    "uav_id",
    "inspection_datetime",
    "status",
]


@router.get("", response_model=list[SolarReport])
def list_reports(
    search: Annotated[
        str | None,
        Query(description="Part of the report name or inspection site"),
    ] = None,
    drone_model: Annotated[list[str] | None, Query()] = None,
    uav_id: Annotated[list[str] | None, Query()] = None,
    status: Annotated[list[SolarStatus] | None, Query()] = None,
    date_from: Annotated[date | None, Query(description="Inclusive")] = None,
    date_to: Annotated[date | None, Query(description="Inclusive")] = None,
    sort: SolarSort = "created",
    order: Order = "desc",
):
    """Repeat `drone_model`, `uav_id` or `status` to accept several values."""
    return solar_service.list_reports(
        search=search,
        drone_models=drone_model,
        uav_ids=uav_id,
        statuses=status,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        order=order,
    )


@router.post(
    "",
    status_code=201,
    response_model=CreatedReport,
    responses=errors(400, 409),
)
def create_report(report: NewSolarReport):
    """Step 1 of 3: reserve the report name. The status is `Uploading`."""
    return {"id": solar_service.create_report(**report.model_dump())}


@router.post("/check", response_model=CheckResult, responses=errors(404, 409))
def check_report(check: SolarCheck):
    """Step 0: everything that would go wrong, before any file is sent.

    Send the form as it stands and the names and sizes of the files about to
    be uploaded. Every problem comes back, each with the field or dataset it
    is about; none means the report can be created, uploaded and submitted.
    The same rules apply again on upload and on submit.

    With `locations`, the GPS positions of the images, `warnings` says if
    the datasets were taken in different places. For a retry, the datasets
    that keep their uploaded images are compared too. Warnings never stop a
    report.
    """
    details = check.model_dump(exclude={"files", "report_id", "locations"})
    files = {
        dataset: {item.name: item.size for item in items}
        for dataset, items in check.files.items()
    }
    return {
        "problems": solar_service.check_report(details, files, check.report_id),
        "warnings": solar_service.location_warnings(
            check.locations, check.report_id, sent=check.files.keys()
        ),
    }


# Must come before /{report_id}
@router.get("/statuses", response_model=list[ReportStatus])
def get_statuses(ids: Annotated[list[int], Query()]):
    """Only the statuses, for frequent polling. Unknown IDs are left out."""
    return [
        {"id": report_id, "status": status}
        for report_id, status in solar_service.get_statuses(ids).items()
    ]


@router.post("/archive", response_class=FileResponse, responses=errors(404))
def download_archive(request: SolarArchiveRequest):
    """ZIP with the HTML reports of several reports.

    The `X-Missing-Files` header lists reports without an HTML report,
    separated by commas.
    """
    path, missing = solar_service.build_zip(request.report_ids)

    return FileResponse(
        path,
        filename="solar_reports.zip",
        media_type="application/zip",
        headers={"X-Missing-Files": ",".join(missing)},
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@router.get("/{report_id}", response_model=SolarReport, responses=errors(404))
def get_report(report_id: int):
    return solar_service.get_report(report_id)


@router.patch(
    "/{report_id}",
    response_model=SolarReport,
    responses=errors(400, 404, 409),
)
def update_report(report_id: int, report: NewSolarReport):
    """Change the inspection information of a `Failed` report before retrying it.

    A new report name must be unique, as when creating a report.
    """
    solar_service.update_report(report_id, **report.model_dump())
    return solar_service.get_report(report_id)


@router.get("/{report_id}/files", response_model=SolarFiles, responses=errors(404))
def get_files(report_id: int):
    """The images uploaded so far, per dataset."""
    return solar_service.get_files(report_id)


@router.delete(
    "/{report_id}/datasets/{dataset}/files",
    status_code=204,
    responses=errors(404, 409),
)
def clear_dataset(report_id: int, dataset: Dataset):
    """Delete the images of one dataset, to send others in their place.

    Only before submitting or when the report is `Failed`.
    """
    solar_service.clear_dataset(report_id, dataset)


@router.post(
    "/{report_id}/datasets/{dataset}/files",
    response_model=DatasetFiles,
    responses=errors(400, 404, 409),
)
def upload_files(
    report_id: int,
    dataset: Dataset,
    files: Annotated[
        list[UploadFile],
        File(description="JPEG images; at most 1000 per request"),
    ],
):
    """Step 2 of 3: send the images, in as many requests as you like.

    Filenames are kept and must be unique within a dataset. Sending a file
    again replaces it, so a failed request can simply be repeated. Images can
    also be sent when the report is `Failed`, to correct them before a retry.

    - `mapping`: EO images of the mapping mission
    - `thermal_eo`: EO images of the thermal mission
    - `thermal_ir`: IR images of the thermal mission

    All datasets take `.jpg`/`.jpeg` files.
    A dataset may hold at most `storage.solar_max_folder_gb` (2 GB) in total.
    """
    count = solar_service.add_files(
        report_id,
        dataset,
        [(upload.filename, upload.file) for upload in files],
    )
    return {"file_count": count}


@router.post(
    "/{report_id}/submit",
    status_code=202,
    response_model=SolarReport,
    responses=errors(400, 404, 409, 502),
)
def submit_report(report_id: int, request: SubmitRequest):
    """Step 3 of 3: check that all images arrived and start processing.

    Also retries a report with the status `Failed`; send `expected_files` if
    images were changed. If the pipeline cannot be started (502), the images
    are kept and the report can be submitted again.
    """
    expected = request.expected_files
    solar_service.submit_report(report_id, expected and expected.model_dump())
    return solar_service.get_report(report_id)


@router.get(
    "/{report_id}/files/report",
    response_class=FileResponse,
    responses=errors(404),
)
def download_report(report_id: int):
    """The generated HTML report. 404 until the status is `Completed`."""
    report = solar_service.get_report(report_id)
    path = solar_service.find_html_report(report)

    if path is None:
        raise NotFoundError("The HTML report is not available.")

    return FileResponse(path, filename=f"{report['report_name']}.html")


@router.delete("/{report_id}", status_code=204, responses=errors(404, 409, 502))
def delete_report(
    report_id: int,
    unsubmitted_only: Annotated[
        bool,
        Query(description="Refuse (409) if the report has been submitted"),
    ] = False,
):
    """Delete the report and its folder, in any status. Frees the report name.

    Processing that is still running is stopped first (502 if Airflow cannot
    be reached; nothing is deleted then). With `unsubmitted_only=true`, only
    an upload that was never submitted is deleted: for cleaning up after a
    failed upload.
    """
    if unsubmitted_only:
        solar_service.discard_report(report_id)
    else:
        solar_service.delete_report(report_id)
