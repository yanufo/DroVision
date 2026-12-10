"""Checks that combine upload_rules.py with the database's reference data."""

from backend import upload_rules
from database import reference_queries


def drone_model_problems(inspection_type, drone_model):
    allowed = reference_queries.get_drone_models(inspection_type)
    return upload_rules.drone_model_problems(drone_model, allowed)


def check_report_name(report_name):
    """The name may become a folder or file name, so nothing else may get through."""
    upload_rules.raise_first(upload_rules.report_name_problems(report_name))


def check_drone_model(inspection_type, drone_model):
    upload_rules.raise_first(drone_model_problems(inspection_type, drone_model))
