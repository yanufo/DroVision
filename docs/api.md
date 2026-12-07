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
| `Failed` | Solar: see `error_message`; can be submitted again |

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

- JPG, PNG or TIFF; at most 1000 files per request. Small batches are easier to retry.
- Names are kept and must be unique within a dataset. Sending a name again replaces the file, so a failed request can be repeated.

### 3. Submit: `POST /solar/reports/{id}/submit`

```bash
curl -X POST localhost:8000/api/v1/solar/reports/1/submit -H 'Content-Type: application/json' \
     -d '{"expected_files": {"mapping": 2, "thermal_eo": 1, "thermal_ir": 1}}'
```

`202` with the report. `400` if the counts differ from what arrived. Nothing is processed before this request.

After `502` the images are kept and the status is `Failed`. To retry any `Failed` report, submit again; the body may then be `{}`.

### Read

| Request | Result |
|---|---|
| `GET /solar/reports` | List. Filters: `search` (name or site), `drone_model`, `uav_id`, `status`, `date_from`, `date_to`. Sorting: `sort`, `order` |
| `GET /solar/reports/{id}` | One report |
| `GET /solar/reports/statuses?ids=1&ids=2` | `[{"id": 1, "status": "Queued"}]`, for polling |
| `GET /solar/reports/{id}/files/report` | HTML report; `404` until `Completed` |
| `DELETE /solar/reports/{id}` | `204`. Discards an upload that was never submitted, otherwise `409` |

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
curl -F uav_id=15001 -F inspection_datetime=2026-01-02T03:04:05 -F safe_clearance=15 \
     -F video=@flight.mp4 -F srt=@flight.srt localhost:8000/api/v1/row/reports
```

`201 {"id": 1}`. `uav_id` has 1 to 9 digits; `safe_clearance` is 0 to 200 metres. The same UAV, time and clearance again gives `409`.

### Read, download, delete

| Request | Result |
|---|---|
| `GET /row/reports` | List. Filters: `search` (filename), `uav_id`, `status`, `date_from`, `date_to`, `clearance_min`, `clearance_max`. Sorting: `sort`, `order` |
| `GET /row/reports/{id}` | One report |
| `GET /row/reports/statuses?ids=1&ids=2` | Statuses, for polling |
| `GET /row/reports/{id}/files/{kind}` | `report` (HTML), `video` or `debug` (MP4, supports range requests) |
| `POST /row/reports/archive` | ZIP. Body: `{"report_ids": [1, 2], "files": ["video", "report"]}`. Missing files are listed in the `X-Missing-Files` header |
| `DELETE /row/reports/{id}` | `204`. Stops processing and deletes the report **and its files** |

```json
{
  "id": 1,
  "filename": "15001_2026-01-02_030405_15",
  "uav_id": 15001,
  "inspection_datetime": "2026-01-02T03:04:05",
  "safe_clearance_distance": 15,
  "status": "Completed",
  "created_at": "2026-01-02T01:00:00",
  "updated_at": "2026-01-02T01:30:00"
}
```

`sort`: `created` (default), `filename`, `uav_id`, `inspection_datetime`, `safe_clearance_distance`, `status`. Reports from before this version have `created_at: null`.

## Health

`GET /health` (without `/api/v1`) returns `{"status": "ok"}`.
