"""The frontend's only connection to the backend: the HTTP API."""

import os

import httpx

API_URL = os.getenv("API_URL") or "http://localhost:8000"

ROW = "/row/reports"
SOLAR = "/solar/reports"

# Saving a large upload or packing a ZIP takes the server a while.
LONG_TIMEOUT = httpx.Timeout(None, connect=10)

_client = httpx.Client(
    base_url=f"{API_URL.rstrip('/')}/api/v1",
    timeout=30,
)


class ApiError(Exception):
    """The message can be shown to the user. field is the form field or
    dataset it is about, if the server said."""

    def __init__(self, message, code=None, field=None):
        super().__init__(message)
        self.code = code
        self.field = field


def _request(method, path, **kwargs):
    try:
        response = _client.request(method, path, **kwargs)
    except httpx.HTTPError as error:
        raise ApiError("The DroVision server cannot be reached.") from error

    if response.is_success:
        return response

    try:
        body = response.json()
        raise ApiError(body["detail"], body["code"], body.get("field"))
    except (ValueError, KeyError, TypeError):
        raise ApiError(f"Unexpected server error (HTTP {response.status_code}).") from None


def _get_file(path):
    """Return the file's bytes, or None if it does not exist."""
    try:
        return _request("GET", path, timeout=LONG_TIMEOUT).content
    except ApiError as error:
        if error.code == "not_found":
            return None
        raise


def _get_statuses(path, report_ids):
    rows = _request("GET", f"{path}/statuses", params={"ids": report_ids}).json()
    return {row["id"]: row["status"] for row in rows}


# ==================================================
# REFERENCE DATA
# ==================================================

def get_version():
    """The application's version, from GET /health. Raises ApiError."""
    try:
        response = httpx.get(f"{API_URL.rstrip('/')}/health", timeout=5)
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise ApiError("The DroVision server cannot be reached.") from error
    return response.json()["version"]


def get_drone_models(inspection_type):
    """Drone models that may be chosen for "row" or "solar"."""
    return _request(
        "GET",
        "/drone-models",
        params={"inspection_type": inspection_type},
    ).json()


def get_upload_limits():
    """Return the settings of the upload forms.

    {"solar_max_folder_size": bytes,
     "solar_datasets": {dataset: label},
     "solar_file_types": {drone model: {dataset: [".jpg", ...]}},
     "row_file_types": {"video": [".mp4"], "srt": [".srt"]},
     "report_name_pattern": regular expression,
     "uav_id_pattern": regular expression,
     "safe_clearance_range": [lowest, highest] in metres}
    For file pickers and hints only: whether an upload is acceptable is the
    check_*_report() functions' to say.
    """
    return _request("GET", "/upload-limits").json()


def get_storage_estimate(inspection_type, **sizes):
    """Return {free, required, sufficient} in bytes for a new report.

    sizes: mapping, thermal_eo, thermal_ir for "solar"; video, srt for "row".
    """
    return _request(
        "GET",
        "/storage",
        params={"inspection_type": inspection_type, **sizes},
    ).json()


# ==================================================
# RIGHT-OF-WAY
# ==================================================

def list_row_reports(filters=None):
    return _request("GET", ROW, params=filters).json()


def get_row_report(report_id):
    return _request("GET", f"{ROW}/{report_id}").json()


def get_row_statuses(report_ids):
    """Return {report id: status}."""
    return _get_statuses(ROW, report_ids)


def check_row_report(details, video=None, srt=None):
    """Return the problems the report would run into: [{code, field, detail}].

    details: report_name, drone_model, uav_id, inspection_datetime (ISO
    text), safe_clearance, any of them empty. video and srt: (name, size).
    """
    body = {key: value for key, value in details.items() if value is not None}
    for kind, item in (("video", video), ("srt", srt)):
        if item is not None:
            body[kind] = {"name": item[0], "size": item[1]}
    return _request("POST", f"{ROW}/check", json=body).json()["problems"]


def create_row_report(
    report_name,
    drone_model,
    uav_id,
    inspection_datetime,
    safe_clearance,
    video,
    srt,
):
    """video and srt are Streamlit uploads."""
    _request(
        "POST",
        ROW,
        data={
            "report_name": report_name,
            "drone_model": drone_model,
            "uav_id": uav_id,
            "inspection_datetime": inspection_datetime.isoformat(),
            "safe_clearance": safe_clearance,
        },
        files={"video": (video.name, video), "srt": (srt.name, srt)},
        timeout=LONG_TIMEOUT,
    )


def delete_row_report(report_id):
    _request("DELETE", f"{ROW}/{report_id}")


def get_row_file(report_id, kind):
    """kind is "report", "video" or "debug"."""
    return _get_file(f"{ROW}/{report_id}/files/{kind}")


def get_row_archive(report_ids, kinds):
    """Return (ZIP bytes, names of missing files)."""
    response = _request(
        "POST",
        f"{ROW}/archive",
        json={"report_ids": report_ids, "files": kinds},
        timeout=LONG_TIMEOUT,
    )
    missing = response.headers.get("X-Missing-Files", "")
    return response.content, [name for name in missing.split(",") if name]


# ==================================================
# SOLAR
# ==================================================

def list_solar_reports(filters=None):
    return _request("GET", SOLAR, params=filters).json()


def get_solar_report(report_id):
    return _request("GET", f"{SOLAR}/{report_id}").json()


def get_solar_statuses(report_ids):
    """Return {report id: status}."""
    return _get_statuses(SOLAR, report_ids)


def check_solar_report(details, files, report_id=None, locations=None):
    """Return {"problems", "warnings"}, each [{code, field, detail}].

    Problems stop the report; warnings are advice the user may override.
    details: report_name, drone_model, inspection_site, uav_id,
    inspection_datetime (ISO text), any of them empty.
    files: {dataset: [(name, size)]} about to be uploaded. report_id: a
    Failed report being retried; its datasets left out of files keep theirs.
    locations: {dataset: [(lat, lon) or None]} of the images in files.
    """
    body = {key: value for key, value in details.items() if value is not None}
    body["files"] = {
        dataset: [{"name": name, "size": size} for name, size in items]
        for dataset, items in files.items()
    }
    if report_id is not None:
        body["report_id"] = report_id
    if locations:
        body["locations"] = locations
    result = _request("POST", f"{SOLAR}/check", json=body).json()
    return {"problems": result["problems"], "warnings": result.get("warnings", [])}


def create_solar_report(**parameters):
    """Return the ID of the new, still empty report."""
    return _request("POST", SOLAR, json=parameters).json()["id"]


def get_solar_files(report_id):
    """Return {dataset: {"file_count", "total_size"}} of the uploaded images."""
    return _request("GET", f"{SOLAR}/{report_id}/files").json()


def update_solar_report(report_id, **parameters):
    """Change the inspection information of a Failed report."""
    _request("PATCH", f"{SOLAR}/{report_id}", json=parameters)


def clear_solar_dataset(report_id, dataset):
    """Delete a dataset's images, before uploading others in their place."""
    _request("DELETE", f"{SOLAR}/{report_id}/datasets/{dataset}/files")


def upload_solar_files(report_id, dataset, files):
    """files are (filename, file object) pairs."""
    _request(
        "POST",
        f"{SOLAR}/{report_id}/datasets/{dataset}/files",
        files=[("files", item) for item in files],
        timeout=LONG_TIMEOUT,
    )


def submit_solar_report(report_id, expected_files=None):
    """Start processing. expected_files may be left out to retry a failed
    report whose images did not change."""
    _request(
        "POST",
        f"{SOLAR}/{report_id}/submit",
        json={"expected_files": expected_files},
        timeout=60,
    )


def discard_solar_report(report_id):
    """Delete an upload that was never submitted. Refused once submitted."""
    _request("DELETE", f"{SOLAR}/{report_id}", params={"unsubmitted_only": "true"})


def delete_solar_report(report_id):
    """Delete the report and its files in any status, stopping any processing."""
    _request("DELETE", f"{SOLAR}/{report_id}")


def get_solar_archive(report_ids):
    """Return (ZIP bytes, names of missing HTML reports)."""
    response = _request(
        "POST",
        f"{SOLAR}/archive",
        json={"report_ids": report_ids},
        timeout=LONG_TIMEOUT,
    )
    missing = response.headers.get("X-Missing-Files", "")
    return response.content, [name for name in missing.split(",") if name]


def get_solar_html(report_id):
    return _get_file(f"{SOLAR}/{report_id}/files/report")


# ==================================================
# NOTIFICATIONS
# ==================================================

def get_notifications(limit=20):
    """Return {"unread": count, "items": newest first}."""
    return _request("GET", "/notifications", params={"limit": limit}).json()


def mark_notifications_read(up_to_id):
    """Mark notifications up to this ID as read, for everyone."""
    _request("POST", "/notifications/read", json={"up_to_id": up_to_id})
