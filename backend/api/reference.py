"""Reference data for forms."""

from typing import Annotated

from fastapi import APIRouter, Query

from backend.api.schemas import InspectionType
from database import reference_queries

router = APIRouter(tags=["Reference"])


@router.get("/drone-models", response_model=list[str])
def list_drone_models(inspection_type: Annotated[InspectionType, Query()]):
    """The drone models that may be chosen for an inspection type."""
    return reference_queries.get_drone_models(inspection_type)
