"""Notifications: reports that have Completed or Failed."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from backend import notification_service
from backend.api.schemas import MarkRead, Notifications

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=Notifications)
def list_notifications(limit: Annotated[int, Query(ge=1, le=100)] = 20):
    """The latest notifications and the number of unread ones.

    There are no user accounts: read or unread is the same for everyone.
    """
    return notification_service.list_notifications(limit)


@router.post("/read", status_code=204)
def mark_read(body: MarkRead):
    """Mark the notifications the user has seen as read."""
    notification_service.mark_read(body.up_to_id)
    return Response(status_code=204)
