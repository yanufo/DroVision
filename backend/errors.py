"""Errors raised by the backend. Their messages are safe to show to users.

code is part of the API: clients may rely on it, so do not change it.
"""


class ReportError(Exception):
    """Base class for expected report errors.

    field names the request field or dataset the error is about, e.g.
    "report_name" or "thermal_ir", so that a UI can show it next to that
    input. None if it is about the request as a whole.
    """

    code = "report_error"

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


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
