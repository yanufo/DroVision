# HTTP API

Base URL: `http://localhost:8000/api/v1`

The complete schemas are generated from the code: `/docs` (interactive, needs internet access for its scripts) and `/openapi.json` (works offline, for client generators).

There is **no authentication**, so the API is only published on the local machine. Add authentication before opening it to a network.

## Conventions

- IDs are per inspection type: RoW report 1 and Solar report 1 are different reports.
- `inspection_datetime` is local time without a timezone: `2026-11-26T12:00:00`. `created_at` and `updated_at` are UTC.
- To filter by several values, repeat the parameter: `?status=Queued&status=Processing`.
- Lists are not paginated.

Every error has the same form. `code` is stable; `detail` can be shown to users.

```json
{"code": "duplicate_report", "detail": "A report with this name already exists."}
```

| HTTP | `code` | Meaning |
|---|---|---|
| 400, 422 | `invalid_request` | Missing or invalid parameters or files |
| 404 | `not_found` | No such report or file |
| 409 | `duplicate_report` | The report already exists |
| 409 | `invalid_state` | Not possible in the current status |
| 502 | `pipeline_error` | Airflow refused the request or was unreachable |
| 500 | `internal_error` | Unexpected; see the API log |

| Status | Meaning |
|---|---|
| `Uploading` | Solar only: created, not submitted yet |
| `Queued` | Waiting for the pipeline |
| `Processing` | Being processed |
| `Completed` | The report can be opened |
| `Failed` | `error_message` says what probably went wrong and what to do, and can be shown to users. Solar reports can be submitted again |

## Drone models

`GET /drone-models?inspection_type=row` returns the models that may be chosen, for example `["DrN-25"]`. For `solar`: `["DJI M4T", "DJI M4TD", "DrN-25"]`. Any other `drone_model` is refused with `400`.

## Solar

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

- JPEG (`.jpg`, `.jpeg`). For a DrN-25 report, `thermal_ir` takes `.bin` files instead, each with an `.xml` file of the same name; unpaired files are refused at submit. At most 1000 files per request.
- A dataset may hold at most 2 GB in total (`storage.solar_max_folder_gb` in `config.yml`; `GET /upload-limits` returns it in bytes as `{"solar_max_folder_size": 2147483648}`). A request that would go over it is refused with `400` and nothing of it is saved. Small batches are easier to retry.
- Names are kept and must be unique within a dataset. Sending a name again replaces the file, so a failed request can be repeated.

### 3. Submit: `POST /solar/reports/{id}/submit`

```bash
curl -X POST localhost:8000/api/v1/solar/reports/1/submit -H 'Content-Type: application/json' \
     -d '{"expected_files": {"mapping": 2, "thermal_eo": 1, "thermal_ir": 1}}'
```

`202` with the report. `400` if the counts differ from what arrived. Nothing is processed before this request.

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

### Create: `POST /row/reports`

Multipart form data. Processing starts by itself.

```bash
curl -F report_name=line_north -F drone_model=DrN-25 \
     -F uav_id=15001 -F inspection_datetime=2026-01-02T03:04:05 -F safe_clearance=15 \
     -F video=@flight.mp4 -F srt=@flight.srt localhost:8000/api/v1/row/reports
```

`201 {"id": 1}`. `report_name` is unique and may only contain letters, digits, `_` and `-`; it is only displayed for now. The pipeline names the files `<uav_id>_<date>_<time>_<clearance>` (`filename`). `uav_id` has 1 to 9 digits; `safe_clearance` is 0 to 200 metres. A taken report name, or the same UAV, time and clearance again, gives `409`.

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

`GET /health` (without `/api/v1`) returns `{"status": "ok"}`.
