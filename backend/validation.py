"""Checks shared by the inspection types."""

import re

from backend.errors import ValidationError
from database import reference_queries

REPORT_NAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}"


def check_report_name(report_name):
    """The name may become a folder or file name, so nothing else may get through."""
    if not report_name or not re.fullmatch(REPORT_NAME_PATTERN, report_name):
        raise ValidationError(
            "The report name may only contain letters, digits, '_' and '-', "
            "and must start with a letter or digit (at most 100 characters)."
        )


def check_drone_model(inspection_type, drone_model):
    allowed = reference_queries.get_drone_models(inspection_type)
    if drone_model not in allowed:
        raise ValidationError(
            f"Please choose one of these drone models: {', '.join(allowed)}."
        )
