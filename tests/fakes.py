"""In-memory stand-ins for database/solar_queries.py and the Airflow API."""

from datetime import datetime


class FakeSolarQueries:
    def __init__(self):
        self.rows = {}

    def create_report(self, **values):
        if any(r["report_name"] == values["report_name"] for r in self.rows.values()):
            return None
        report_id = len(self.rows) + 1
        self.rows[report_id] = {
            "id": report_id,
            "status": "Uploading",
            "error_message": None,
            "pipeline_run_id": None,
            "triggered_at": None,
            "output_path": None,
            "created_at": datetime(2026, 1, 1),
            "updated_at": datetime(2026, 1, 1),
            **values,
        }
        return report_id

    def name_taken(self, report_name, exclude_id=None):
        return any(r["report_name"] == report_name
                   for i, r in self.rows.items() if i != exclude_id)

    def get_report(self, report_id):
        row = self.rows.get(report_id)
        return dict(row) if row else None

    def get_reports(self, statuses=None, **filters):
        self.last_filters = filters
        return [dict(r) for r in self.rows.values()
                if not statuses or r["status"] in statuses]

    def get_statuses(self, report_ids):
        return [{"id": i, "status": self.rows[i]["status"]}
                for i in report_ids if i in self.rows]

    def update_details(self, report_id, **values):
        if any(r["report_name"] == values["report_name"]
               for i, r in self.rows.items() if i != report_id):
            return None
        row = self.rows[report_id]
        if row["status"] != "Failed":
            return False
        row.update(values)
        return True

    def claim_for_processing(self, report_id, run_id, triggered_at):
        row = self.rows[report_id]
        if row["status"] not in ("Uploading", "Failed"):
            return False
        row.update(status="Queued", pipeline_run_id=run_id, triggered_at=triggered_at,
                   error_message=None, output_path=None)
        return True

    def update_status(self, report_id, run_id, status, error_message=None, output_path=None):
        row = self.rows[report_id]
        if row["pipeline_run_id"] == run_id and row["status"] in ("Queued", "Processing"):
            row.update(status=status, error_message=error_message, output_path=output_path)

    def delete_unsubmitted(self, report_id):
        if self.rows[report_id]["status"] != "Uploading":
            return False
        del self.rows[report_id]
        return True

    def delete_report(self, report_id):
        self.rows.pop(report_id, None)


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self.ok = status_code < 400
        self.body = body

    def json(self):
        return self.body

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


def jpeg_bytes(position=None, taken=None):
    """A tiny real JPEG, with EXIF GPS (lat, lon) and capture time if given."""
    import io

    from PIL import Image

    exif = Image.Exif()
    if position is not None:
        def dms(value):
            value = abs(value)
            degrees = int(value)
            minutes = int((value - degrees) * 60)
            return (degrees, minutes, round((value - degrees - minutes / 60) * 3600, 4))

        lat, lon = position
        exif.get_ifd(0x8825).update({
            1: "S" if lat < 0 else "N", 2: dms(lat),
            3: "W" if lon < 0 else "E", 4: dms(lon),
        })
    if taken is not None:
        exif.get_ifd(0x8769)[36867] = taken.strftime("%Y:%m:%d %H:%M:%S")

    data = io.BytesIO()
    Image.new("RGB", (8, 8)).save(data, "JPEG", exif=exif)
    return data.getvalue()
