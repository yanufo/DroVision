"""The HTTP API, and the only way into the backend.

Run with: uvicorn backend.api.main:app --port 8000

Endpoints only translate between HTTP and the services. They are plain `def`
functions because database and file access block; FastAPI runs them in a
thread pool.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend import errors, status_sync
from backend.api import notifications, reference, row, solar
from backend.api.schemas import ErrorResponse
from database.migrate import run_migrations

logging.basicConfig(level=logging.INFO)

# Logs several lines for every connection otherwise.
logging.getLogger("mysql.connector").setLevel(logging.WARNING)

# The application's version, shown in the UI (from GET /health) and the API docs.
VERSION = "0.2.0"

STATUS_CODES = {
    errors.ValidationError: 400,
    errors.NotFoundError: 404,
    errors.DuplicateReportError: 409,
    errors.ReportStateError: 409,
    errors.PipelineError: 502,
    errors.InsufficientStorageError: 507,
}


@asynccontextmanager
async def lifespan(app):
    run_migrations()
    status_sync.start()
    yield


app = FastAPI(
    title="DroVision API",
    version=VERSION,
    description="Submit drone inspections, follow their processing and read the reports.",
    lifespan=lifespan,
    responses={422: {"model": ErrorResponse, "description": "Invalid parameters"}},
)


def error_response(status_code, code, detail, field=None):
    content = {"code": code, "detail": detail}
    if field is not None:
        content["field"] = field
    return JSONResponse(status_code=status_code, content=content)


@app.exception_handler(errors.ReportError)
def handle_report_error(request, error):
    return error_response(
        STATUS_CODES[type(error)], error.code, str(error), error.field
    )


@app.exception_handler(RequestValidationError)
def handle_invalid_request(request, error):
    # ("body", "uav_id") -> "uav_id"
    detail = "; ".join(
        ".".join(str(part) for part in item["loc"][1:]) + f": {item['msg']}"
        for item in error.errors()
    )
    return error_response(422, "invalid_request", detail)


@app.exception_handler(HTTPException)
def handle_http_error(request, error):
    code = "not_found" if error.status_code == 404 else "http_error"
    return error_response(error.status_code, code, str(error.detail))


@app.exception_handler(Exception)
def handle_unexpected_error(request, error):
    # Starlette also logs the traceback.
    return error_response(500, "internal_error", "Something went wrong on the server.")


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "version": VERSION}


app.include_router(row.router, prefix="/api/v1")
app.include_router(solar.router, prefix="/api/v1")
app.include_router(reference.router, prefix="/api/v1")
app.include_router(notifications.router, prefix="/api/v1")
