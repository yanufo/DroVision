# HTTP API

Base URL: `http://localhost:8000/api/v1`

The complete schemas are generated from the code: `/docs` (interactive, needs internet access for its scripts) and `/openapi.json` (works offline, for client generators).

There is **no authentication**, so the API is only published on the local machine. Add authentication before opening it to a network.

## Conventions

- IDs are per inspection type: RoW report 1 and Solar report 1 are different reports.
- `inspection_datetime` is local time without a timezone: `2026-11-26T12:00:00`. `created_at` and `updated_at` are UTC.
- To filter by several values, repeat the parameter: `?status=Queued&status=Processing`.
- Lists are not paginated.

Every error has the same form. `code` is stable; `detail` can be shown to users. `field`, when present, names the request field or dataset the error is about (`report_name`, `thermal_ir`, ...), so a UI can show it next to that input.

```json
{"code": "duplicate_report", "detail": "A report with this name already exists.", "field": "report_name"}
```

| HTTP | `code` | Meaning |
|---|---|---|
| 400, 422 | `invalid_request` | Missing or invalid parameters or files |
| 404 | `not_found` | No such report or file |
| 409 | `duplicate_report` | The report already exists |
| 409 | `invalid_state` | Not possible in the current status |
| 502 | `pipeline_error` | Airflow refused the request or was unreachable |
| 507 | `insufficient_storage` | Saving the upload would leave less than 1 GB free on the disk; nothing was saved |
| other 4xx/5xx | `http_error` | Raised by the web framework itself, e.g. `405` for a wrong method |
| 500 | `internal_error` | Unexpected; see the API log |

| Status | Meaning |
|---|---|
| `Uploading` | Solar only: created, not submitted yet |
| `Queued` | Waiting for the pipeline |
| `Processing` | Being processed |
| `Completed` | The report can be opened |
| `Failed` | `error_message` says what probably went wrong and what to do, and can be shown to users. Solar reports can be submitted again |

## Building a client

The API decides; a client only shows. Any UI (the Streamlit app is a prototype) needs only these requests, and none of the rules:

1. **Set up the form** with `GET /drone-models` and `GET /upload-limits` (Solar dataset labels, file types for the pickers, size limit, report name and UAV ID patterns for hints, safe clearance range).
2. **Check before sending anything:** `POST /solar/reports/check` or `POST /row/reports/check` with the form as it stands and the names and sizes of the chosen files. Show each problem next to its `field`. Call it as often as you like, for example whenever a folder is chosen.
3. **Send** only when the check returns no problems: Solar step 1 to 3 below, or the one Right-of-Way request. The same rules run again there, so a client that skips the check gets the same messages, just later.
4. **Follow the status** with `GET .../statuses?ids=`, and `GET /notifications`.

`GET /storage` estimates whether the disk has room ([below](#free-disk-space-get-storage)); it is a warning the user may override, not a check. Likewise the Solar check's `warnings` (folders taken in different places) are advice: show them and let the user go ahead.

## Drone models

`GET /drone-models?inspection_type=row` returns the models that may be chosen, for example `["DrN-25"]`. For `solar`: `["DJI M4T", "DJI M4TD"]` (DrN-25 is not supported for Solar yet). Any other `drone_model` is refused with `400`.

## Upload settings: `GET /upload-limits`

```json
{
  "solar_max_folder_size": 2147483648,
  "solar_datasets": {
    "mapping": "Mapping mission: EO images",
    "thermal_eo": "Thermal mission: EO images",
    "thermal_ir": "Thermal mission: IR images"
  },
  "solar_file_types": {
    "DJI M4T": {"mapping": [".jpg", ".jpeg"], "thermal_eo": [".jpg", ".jpeg"], "thermal_ir": [".jpg", ".jpeg"]},
    "DJI M4TD": {"mapping": [".jpg", ".jpeg"], "thermal_eo": [".jpg", ".jpeg"], "thermal_ir": [".jpg", ".jpeg"]}
  },
  "row_file_types": {"video": [".mp4"], "srt": [".srt"]},
  "report_name_pattern": "[A-Za-z0-9][A-Za-z0-9_-]{0,99}",
  "uav_id_pattern": "[0-9]{1,9}",
  "safe_clearance_range": [0, 200]
}
```

For setting up inputs and hints only. Whether a report is acceptable is the check endpoints' to say. The rules are in `backend/upload_rules.py`. `solar_file_types` is per drone model so that a model with other file types can be added; today every model takes JPEG.

## Free disk space: `GET /storage`

`GET /storage?inspection_type=solar&mapping=<bytes>&thermal_eo=<bytes>&thermal_ir=<bytes>`, or `inspection_type=row&video=<bytes>&srt=<bytes>`. Sizes left out count as 0.

```json
{"free": 412316860416, "required": 64424509440, "sufficient": true}
```

`required` is an estimate: upload size × a factor per dataset (`storage.*_factor` in `config.yml`) + `storage.margin_gb`. `sufficient: false` is a warning the user may override. The upload itself is refused with `507` only if less than 1 GB would be left.

## Solar

Order: check → create → upload in batches → submit. If an upload or the submit fails, discard the report (`DELETE ...?unsubmitted_only=true`) to free its name; after `502` on submit, the images are kept and the report can be retried instead.

### 0. Check: `POST /solar/reports/check`

```bash
curl -X POST localhost:8000/api/v1/solar/reports/check -H 'Content-Type: application/json' -d '{
  "report_name": "20261126_meiji",
  "drone_model": "DJI M4TD",
  "inspection_site": "Meiji Solar Farm",
  "uav_id": "15001",
  "inspection_datetime": "2026-11-26T12:00:00",
  "files": {
    "mapping":    [{"name": "DJI_0001.JPG", "size": 12000000}],
    "thermal_eo": [{"name": "DJI_0003_V.JPG", "size": 9000000}],
    "thermal_ir": [{"name": "DJI_0004_T.JPG", "size": 1500000}]
  }
}'
```

`200 {"problems": [...], "warnings": [...]}`; `problems` is empty when the report can be created, uploaded and submitted, `warnings` is empty unless `locations` are sent (below):

```json
{"problems": [{
  "code": "invalid_request",
  "field": "thermal_ir",
  "detail": "1 thermal EO and IR image(s) do not have the same capture number, such as DJI_0003_V.JPG / DJI_0004_T.JPG. Is an image missing from one of the folders?"
}]}
```

Every field may be empty or left out; each missing one is a problem. Nothing is saved. It checks:

| `field` | Rule |
|---|---|
| `report_name` | Letters, digits, `_` and `-`, starting with a letter or digit, at most 100 characters; not taken by another Solar report or folder |
| `drone_model` | One of `GET /drone-models?inspection_type=solar` |
| `inspection_site`, `uav_id`, `inspection_datetime` | Filled in |
| each dataset | Has files; plain file names (no folders, not hidden, at most 200 bytes); only the dataset's file types for the drone; at most `solar_max_folder_size` in total; no two names that differ only in case or JPEG extension |
| `thermal_ir` | As many IR images as EO images, and EO and IR images in name order have the same capture number (`_0003_V` and `_0003_T`) |

**Location warnings.** Optionally add `"locations"`: the GPS position `[latitude, longitude]` of each chosen image, per dataset, `null` for one without a position. The client reads them from the images' EXIF (DJI M4T and M4TD write them into EO and IR JPEGs alike). The result then also has `"warnings"`, same shape as problems. They never stop the report.

| `code` | `field` | When |
|---|---|---|
| `location_mismatch` | the dataset taken elsewhere, or `null` if all three differ | A dataset's median position is more than `storage.solar_location_radius_m` (`config/config.yml`, default 1000 m) from the others |
| `location_spread` | dataset | More than 10% of a dataset's images lie beyond that radius from the rest of it |
| `location_unknown` | dataset | Some images have no GPS position; they are left out of the comparison |

For a retry (`report_id`), the datasets left out of `files` keep their uploaded images, and the server reads their positions itself. Any other dataset left out of `locations` is not compared.

For a `Failed` report about to be retried, add `"report_id": 1`. Datasets left out of `files` keep their uploaded files, which are checked instead; a dataset sent with `[]` is one the user is replacing but has not chosen yet. `409` if the report is not `Failed`.

### 1. Create: `POST /solar/reports`

```bash
curl -X POST localhost:8000/api/v1/solar/reports -H 'Content-Type: application/json' -d '{
  "report_name": "20261126_meiji",
  "drone_model": "DJI M4TD",
  "inspection_site": "Meiji Solar Farm",
  "uav_id": "15001",
  "inspection_datetime": "2026-11-26T12:00:00"
}'
```

`201 {"id": 1}`. `report_name` is unique and may contain letters, digits, `_` and `-` (at most 100 characters).

### 2. Upload: `POST /solar/reports/{id}/datasets/{dataset}/files`

`dataset` is `mapping`, `thermal_eo` or `thermal_ir`. Send multipart form data with one or more `files`:

```bash
curl -F files=@DJI_0001.JPG -F files=@DJI_0002.JPG \
     localhost:8000/api/v1/solar/reports/1/datasets/mapping/files
```

`200 {"file_count": 2}`, the number of images now in the dataset.

- The file types of `GET /upload-limits`: JPEG (`.jpg`, `.jpeg`). At most 1000 files per request.
- Only the rules about single files apply here, including that each file really is a JPEG: its first bytes must be `FF D8 FF`, whatever its name. Submit checks the datasets as a whole (duplicates, EO/IR pairs).
- A dataset may hold at most 2 GB in total (`storage.solar_max_folder_gb` in `config.yml`; `GET /upload-limits` returns it in bytes as `{"solar_max_folder_size": 2147483648}`). A request that would go over it is refused with `400` and nothing of it is saved. Small batches are easier to retry.
- Names are kept and must be unique within a dataset. Sending a name again replaces the file, so a failed request can be repeated.
- `507` if saving the files would leave less than 1 GB free; nothing of the request is saved.

### 3. Submit: `POST /solar/reports/{id}/submit`

```bash
curl -X POST localhost:8000/api/v1/solar/reports/1/submit -H 'Content-Type: application/json' \
     -d '{"expected_files": {"mapping": 2, "thermal_eo": 1, "thermal_ir": 1}}'
```

`202` with the report. `400` with the first problem `/check` would report for the files on the server (with its `field`), or if the counts differ from what arrived. Nothing is processed before this request.

After `502` the images are kept and the status is `Failed`. To retry any `Failed` report, submit again; the body may then be `{}`.

### Correct a failed report before retrying

While the status is `Failed`, the information and images can be changed, then submitted again with `expected_files`:

| Request | Result |
|---|---|
| `GET /solar/reports/{id}/files` | `{"mapping": {"file_count": 2, "total_size": 10485760}, ...}`: the images uploaded so far |
| `PATCH /solar/reports/{id}` | Body as for creating. `200` with the report. A new `report_name` renames the report's folder; `409` if taken, or if the report is not `Failed` |
| `DELETE /solar/reports/{id}/datasets/{dataset}/files` | `204`. Deletes the dataset's images, to upload others (step 2) in their place. Also before submitting; `409` once submitted |

### Read

| Request | Result |
|---|---|
| `GET /solar/reports` | List. Filters: `search` (name or site), `drone_model`, `uav_id`, `status`, `date_from`, `date_to`. Sorting: `sort`, `order` |
| `GET /solar/reports/{id}` | One report |
| `GET /solar/reports/statuses?ids=1&ids=2` | `[{"id": 1, "status": "Queued"}]`, for polling |
| `GET /solar/reports/{id}/files/report` | HTML report; `404` until `Completed` |
| `POST /solar/reports/archive` | ZIP of `<report_name>.html` files. Body: `{"report_ids": [1, 2]}`. Reports without an HTML report are listed in the `X-Missing-Files` header |
| `DELETE /solar/reports/{id}` | `204`. Deletes the report and its folder in any status, stopping running processing first (`502` and nothing deleted if Airflow cannot be reached) |
| `DELETE /solar/reports/{id}?unsubmitted_only=true` | `204`. Only discards an upload that was never submitted, otherwise `409`. For cleaning up after a failed upload |

```json
{
  "id": 1,
  "report_name": "20261126_meiji",
  "drone_model": "DJI M4TD",
  "inspection_site": "Meiji Solar Farm",
  "uav_id": "15001",
  "inspection_datetime": "2026-11-26T12:00:00",
  "status": "Processing",
  "error_message": null,
  "created_at": "2026-11-26T08:00:00",
  "updated_at": "2026-11-26T08:05:00"
}
```

`sort`: `created` (default), `report_name`, `inspection_site`, `drone_model`, `uav_id`, `inspection_datetime`, `status`. `order`: `desc` (default), `asc`.

## Right-of-Way

Order: check → create.

### Check: `POST /row/reports/check`

```bash
curl -X POST localhost:8000/api/v1/row/reports/check -H 'Content-Type: application/json' -d '{
  "report_name": "line_north",
  "drone_model": "DrN-25",
  "uav_id": "15001",
  "inspection_datetime": "2026-01-02T03:04:05",
  "safe_clearance": 15,
  "video": {"name": "flight.mp4", "size": 1800000000},
  "srt": {"name": "flight.srt", "size": 40000}
}'
```

`200 {"problems": [...], "warnings": []}` as for Solar (Right-of-Way has no warnings). Every field may be empty or left out. It checks what creating checks, before the video is sent: the report name (format, and not taken), the drone model, a UAV ID of 1 to 9 digits, a safe clearance of 0 to 200, the date/time, an `.mp4` and an `.srt` file, and that no report has the same UAV, time and clearance (`field`: `inspection_datetime`).

### Create: `POST /row/reports`

Multipart form data. Processing starts by itself.

```bash
curl -F report_name=line_north -F drone_model=DrN-25 \
     -F uav_id=15001 -F inspection_datetime=2026-01-02T03:04:05 -F safe_clearance=15 \
     -F video=@flight.mp4 -F srt=@flight.srt localhost:8000/api/v1/row/reports
```

`201 {"id": 1}`. `report_name` is unique and may only contain letters, digits, `_` and `-`; it is only displayed for now. The pipeline names the files `<uav_id>_<date>_<time>_<clearance>` (`filename`). `uav_id` has 1 to 9 digits; `safe_clearance` is 0 to 200 metres. A taken report name, or the same UAV, time and clearance again, gives `409`. `507` if saving the files would leave less than 1 GB free.

### Read, download, delete

| Request | Result |
|---|---|
| `GET /row/reports` | List. Filters: `search` (report name or filename), `drone_model`, `uav_id`, `status`, `date_from`, `date_to`, `clearance_min`, `clearance_max`. Sorting: `sort`, `order` |
| `GET /row/reports/{id}` | One report |
| `GET /row/reports/statuses?ids=1&ids=2` | Statuses, for polling |
| `GET /row/reports/{id}/files/{kind}` | `report` (HTML), `video` or `debug` (MP4, supports range requests) |
| `POST /row/reports/archive` | ZIP. Body: `{"report_ids": [1, 2], "files": ["video", "report"]}`. Missing files are listed in the `X-Missing-Files` header |
| `DELETE /row/reports/{id}` | `204`. Stops processing and deletes the report **and its files** |

```json
{
  "id": 1,
  "report_name": "line_north",
  "filename": "15001_2026-01-02_030405_15",
  "drone_model": "DrN-25",
  "uav_id": "15001",
  "inspection_datetime": "2026-01-02T03:04:05",
  "safe_clearance_distance": 15,
  "status": "Completed",
  "error_message": null,
  "created_at": "2026-01-02T01:00:00",
  "updated_at": "2026-01-02T01:30:00"
}
```

`sort`: `created` (default), `report_name`, `filename`, `drone_model`, `uav_id`, `inspection_datetime`, `safe_clearance_distance`, `status`.

## Notifications

A notification is added when a report becomes `Completed` or `Failed`. There are no user accounts, so read or unread is the same for everyone. Deleting a report deletes its notifications.

| Request | Result |
|---|---|
| `GET /notifications?limit=20` | The latest notifications, newest first, and the total number of unread ones. `limit` is 1 to 100 |
| `POST /notifications/read` | `204`. Body: `{"up_to_id": 42}`. Marks notifications up to that ID as read; newer ones, which the user has not seen yet, stay unread |

```json
{
  "unread": 1,
  "items": [
    {
      "id": 42,
      "report_id": 1,
      "inspection_type": "solar",
      "report_name": "20261126_meiji",
      "status": "Failed",
      "message": "Some images could not be read. Check that the thermal IR images are radiometric JPEGs from the drone, then try again.",
      "created_at": "2026-11-26T08:05:00",
      "is_read": false
    }
  ]
}
```

`message` is the report's `error_message`, and `null` for `Completed`. `created_at` is UTC.

## Health

`GET /health` (without `/api/v1`) returns `{"status": "ok", "version": "<application version>"}`.
