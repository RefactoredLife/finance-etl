from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
import keyring
from app.common.observability import configure_logging, configure_tracing, render_metrics, set_span_attributes

from app.portfolios import (
    ImportResource,
    RouteError,
    cancel_import,
    create_import,
    get_status,
    healthz,
    list_imports,
)


class FolderImportRequest(BaseModel):
    path: str = Field(..., min_length=1, description="Local folder path on the importer host.")
    recursive: bool = Field(default=False, description="When true, scan subdirectories for PDFs.")


class WebDavImportRequest(BaseModel):
    host: str = Field(..., min_length=1, description="WebDAV base URL, for example https://cloud.example.com/remote.php/webdav")
    user: str = Field(..., min_length=1, description="WebDAV username.")
    password: str = Field(..., min_length=1, description="WebDAV password or app token.")
    path: str = Field(..., min_length=1, description="Remote folder path relative to the WebDAV root.")
    recursive: bool = Field(default=False, description="When true, recursively scan subdirectories for PDFs.")


class CreateImportRequest(BaseModel):
    user: str = Field(..., min_length=1, description="User id associated with the import job.")
    folder: Optional[FolderImportRequest] = None
    webdav: Optional[WebDavImportRequest] = None


class HealthResponse(BaseModel):
    ok: bool
    backend: str


configure_logging()


def _secret_or_env(key: str, default: Optional[str] = None) -> Optional[str]:
    value = keyring.get_password("etl", key)
    if value not in (None, ""):
        return value
    return os.environ.get(key, default)


def _configured_api_token() -> Optional[str]:
    return _secret_or_env("FINANCE_ETL_API_TOKEN")


def _allowed_roots() -> list[Path]:
    raw = (_secret_or_env("IMPORT_ALLOWED_ROOTS", "") or "").strip()
    if not raw:
        return []

    roots: list[Path] = []
    for value in raw.split(","):
        candidate = value.strip()
        if not candidate:
            continue
        roots.append(Path(candidate).expanduser().resolve())
    return roots


def _validate_folder_path(folder_path: str) -> str:
    target = Path(folder_path).expanduser().resolve()
    allowed_roots = _allowed_roots()
    if not allowed_roots:
        return str(target)

    if any(target.is_relative_to(root) for root in allowed_roots):
        return str(target)

    allowed_display = ", ".join(str(root) for root in allowed_roots)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Folder path is outside IMPORT_ALLOWED_ROOTS: {allowed_display}",
    )


def _authorize_request(x_api_token: Optional[str] = Header(default=None)) -> None:
    expected = _configured_api_token()
    if not expected:
        return

    if not x_api_token or not secrets.compare_digest(x_api_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Token",
        )


def create_app() -> FastAPI:
    app = FastAPI(
        title="finance-etl import API",
        version="0.1.0",
        description=(
            "REST API for triggering and monitoring portfolio statement imports. "
            "Imports can be created from uploaded PDF files, a local folder on the importer "
            "host, or directly from a WebDAV source."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_tags=[
            {"name": "system", "description": "Service health and readiness checks."},
            {"name": "imports", "description": "Create, inspect, list, and cancel portfolio import jobs."},
        ],
    )
    configure_tracing(app)

    @app.get(
        "/healthz",
        response_model=HealthResponse,
        tags=["system"],
        summary="Check service health",
        description="Returns a lightweight health response including whether job state is backed by memory or Redis.",
    )
    def healthcheck(_: None = Depends(_authorize_request)) -> dict[str, Any]:
        return healthz()

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Any:
        body, media_type = render_metrics()
        try:
            from fastapi import Response
        except ImportError:  # pragma: no cover - test stubs
            return body.decode("utf-8")
        return Response(content=body, media_type=media_type)

    @app.post(
        "/portfolios/{portfolio_id}/imports",
        response_model=ImportResource,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["imports"],
        summary="Create an import job",
        description=(
            "Create a portfolio import job from exactly one source: a local folder on the importer host "
            "or a remote WebDAV folder. The response includes the created job resource."
        ),
        responses={
            202: {"description": "Import job created."},
            400: {"description": "Invalid request body or source selection."},
            401: {"description": "Missing or invalid X-API-Token."},
            403: {"description": "Local folder path is outside IMPORT_ALLOWED_ROOTS."},
            404: {"description": "Source folder or PDF files not found."},
            502: {"description": "Upstream WebDAV listing or download failed."},
        },
    )
    def create_folder_import(
        portfolio_id: str,
        payload: CreateImportRequest = Body(
            ...,
            examples={
                "folder": {
                    "summary": "Import from local folder",
                    "value": {
                        "user": "alice@example.com",
                        "folder": {
                            "path": "/mnt/webdav/alice/inbox",
                            "recursive": False,
                        },
                    },
                },
                "webdav": {
                    "summary": "Import from WebDAV",
                    "value": {
                        "user": "alice@example.com",
                        "webdav": {
                            "host": "https://cloud.example.com/remote.php/webdav",
                            "user": "alice",
                            "password": "app-password",
                            "path": "/Statements/2026",
                            "recursive": False,
                        },
                    },
                },
            },
        ),
        _: None = Depends(_authorize_request),
    ) -> ImportResource:
        set_span_attributes(portfolio_id=portfolio_id, user_id=payload.user)
        provided_sources = sum(bool(source) for source in (payload.folder, payload.webdav))
        if provided_sources != 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide exactly one source: folder or webdav",
            )

        try:
            if payload.folder:
                return create_import(
                    portfolio_id=portfolio_id,
                    user=payload.user,
                    folder={
                        "path": _validate_folder_path(payload.folder.path),
                        "recursive": payload.folder.recursive,
                    },
                )

            webdav = payload.webdav
            assert webdav is not None
            return create_import(
                portfolio_id=portfolio_id,
                user=payload.user,
                webdav={
                    "host": webdav.host,
                    "user": webdav.user,
                    "password": webdav.password,
                    "path": webdav.path,
                    "recursive": webdav.recursive,
                },
            )
        except RouteError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post(
        "/portfolios/{portfolio_id}/imports/upload",
        response_model=ImportResource,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["imports"],
        summary="Create an import job from uploaded PDF files",
        description=(
            "Upload one or more PDF files directly from a local drive using multipart/form-data. "
            "The response includes the created job resource."
        ),
        responses={
            202: {"description": "Import job created."},
            400: {"description": "No files were uploaded."},
            401: {"description": "Missing or invalid X-API-Token."},
            415: {"description": "One or more uploaded files were not PDFs."},
        },
    )
    def create_uploaded_import(
        portfolio_id: str,
        user: str = Form(..., min_length=1, description="User id associated with the import job."),
        files: list[UploadFile] = File(..., description="One or more PDF files to import."),
        _: None = Depends(_authorize_request),
    ) -> ImportResource:
        set_span_attributes(portfolio_id=portfolio_id, user_id=user)
        try:
            return create_import(
                portfolio_id=portfolio_id,
                user=user,
                pdfs=files,
            )
        except RouteError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.get(
        "/portfolios/{portfolio_id}/imports/{import_id}",
        response_model=ImportResource,
        tags=["imports"],
        summary="Get import status",
        description="Fetch the current state of a single import job.",
    )
    def get_import_status(
        portfolio_id: str,
        import_id: str,
        user: str = Query(..., min_length=1, description="User id associated with the import job."),
        _: None = Depends(_authorize_request),
    ) -> ImportResource:
        set_span_attributes(import_id=import_id, portfolio_id=portfolio_id, user_id=user)
        try:
            return get_status(portfolio_id=portfolio_id, import_id=import_id, user=user)
        except RouteError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.get(
        "/portfolios/{portfolio_id}/imports",
        response_model=list[ImportResource],
        tags=["imports"],
        summary="List import jobs",
        description="List import jobs for a portfolio, optionally filtered by status.",
    )
    def list_portfolio_imports(
        portfolio_id: str,
        user: str = Query(..., min_length=1, description="User id associated with the import jobs."),
        status_filter: Optional[str] = Query(
            default=None,
            alias="status",
            description="Optional status filter: pending, processing, completed, failed, or canceled.",
        ),
        _: None = Depends(_authorize_request),
    ) -> list[ImportResource]:
        set_span_attributes(portfolio_id=portfolio_id, user_id=user, status_filter=status_filter)
        try:
            return list_imports(portfolio_id=portfolio_id, status=status_filter, user=user)
        except RouteError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post(
        "/portfolios/{portfolio_id}/imports/{import_id}/cancel",
        response_model=ImportResource,
        tags=["imports"],
        summary="Cancel an import job",
        description="Mark an import job as canceled. Running multi-file workers stop between files.",
    )
    def cancel_portfolio_import(
        portfolio_id: str,
        import_id: str,
        user: str = Query(..., min_length=1, description="User id associated with the import job."),
        _: None = Depends(_authorize_request),
    ) -> ImportResource:
        set_span_attributes(import_id=import_id, portfolio_id=portfolio_id, user_id=user)
        try:
            return cancel_import(portfolio_id=portfolio_id, import_id=import_id, user=user)
        except RouteError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return app


app = create_app()
