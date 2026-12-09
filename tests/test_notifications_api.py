"""Notification endpoints, with a fake database."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend import notification_service
from backend.api.main import app

URL = "/api/v1/notifications"

client = TestClient(app)


class FakeNotificationQueries:
    def __init__(self):
        self.rows = [
            {
                "id": i,
                "report_id": i,
                "inspection_type": "solar" if i % 2 else "row",
                "report_name": f"r{i}",
                "status": "Failed" if i == 3 else "Completed",
                "message": "Check the images." if i == 3 else None,
                "created_at": datetime(2026, 1, 1, 0, i),
                "is_read": False,
            }
            for i in (1, 2, 3)
        ]

    def get_recent(self, limit):
        return sorted(self.rows, key=lambda r: -r["id"])[:limit]

    def count_unread(self):
        return sum(not r["is_read"] for r in self.rows)

    def mark_read(self, up_to_id):
        for row in self.rows:
            if row["id"] <= up_to_id:
                row["is_read"] = True


@pytest.fixture(autouse=True)
def db(monkeypatch):
    db = FakeNotificationQueries()
    monkeypatch.setattr(notification_service, "queries", db)
    return db


def test_list_newest_first():
    body = client.get(URL, params={"limit": 2}).json()

    assert body["unread"] == 3
    assert [item["id"] for item in body["items"]] == [3, 2]
    assert body["items"][0]["message"] == "Check the images."
    assert body["items"][0]["created_at"] == "2026-01-01T00:03:00"


def test_mark_read_leaves_newer_ones_unread():
    assert client.post(f"{URL}/read", json={"up_to_id": 2}).status_code == 204

    body = client.get(URL).json()
    assert body["unread"] == 1
    assert [item["is_read"] for item in body["items"]] == [False, True, True]


@pytest.mark.parametrize("limit", [0, 101])
def test_limit_is_checked(limit):
    response = client.get(URL, params={"limit": limit})
    assert (response.status_code, response.json()["code"]) == (422, "invalid_request")
