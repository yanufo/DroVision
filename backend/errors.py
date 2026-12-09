"""Errors raised by the backend. Their messages are safe to show to users.

code is part of the API: clients may rely on it, so do not change it.
"""


class ReportError(Exception):
    """Base class for expected report errors."""

    code = "report_error"


class ValidationError(ReportError):
    """The submitted information or files are incomplete or invalid."""

    code = "invalid_request"


class NotFoundError(ReportError):
    """There is no such report or file."""

    code = "not_found"


class DuplicateReportError(ReportError):
    """A report with the same name already exists."""

    code = "duplicate_report"


class ReportStateError(ReportError):
    """The operation is not possible in the report's current status."""

    code = "invalid_state"


class PipelineError(ReportError):
    """Airflow refused a request or could not be reached."""

    code = "pipeline_error"


class InsufficientStorageError(ReportError):
    """There is not enough free disk space to save the uploaded files."""

    code = "insufficient_storage"
