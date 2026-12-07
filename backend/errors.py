"""Errors raised by the backend. Their messages are safe to show to users."""


class ReportError(Exception):
    """Base class for expected report errors."""


class ValidationError(ReportError):
    """The submitted report information is incomplete."""


class DuplicateReportError(ReportError):
    """A report with the same filename already exists."""
