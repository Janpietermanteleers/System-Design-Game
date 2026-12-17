"""HTTP layer. Thin on purpose: parse the request, call the service, map errors to responses.

Run it:
    uv run uvicorn src.api:create_app --factory --reload

Endpoints (all under /api):
    GET    /health
    GET    /component-types              palette + JSON schema per component
    POST   /designs                      create an empty design         -> 201
    GET    /designs                      list designs (summaries)
    GET    /designs/{id}                 load a design + its analysis
    PUT    /designs/{id}                 save the whole design          -> 200 / 404 / 409 / 422
    POST   /designs/validate             check an unsaved topology      -> 200 / 422

Every error has the same shape, so the frontend needs one error handler:
    {"error": {"code": "...", "message": "...", "issues": [...], "fields": [...]}}
"""

from __future__ import annotations

import os
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.domain import Design, DomainError, Issue, Position, Topology
from src.repository import (
    DesignNotFound,
    InMemoryDesignRepository,
    JsonFileDesignRepository,
    VersionConflict,
)
from src.service import Analysis, ComponentType, DesignService, analyse

# =============================================================================
# Request and response bodies
# =============================================================================
# These are the API's contract. They reuse the domain's Topology/Position/Issue so the
# JSON shape is defined in one place, but they are separate from Design itself: the
# client never sends an id in the body, and never decides the next version.


class CreateDesignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)


class SaveDesignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, description="The version this edit was based on.")
    name: str = Field(min_length=1, max_length=200)
    topology: Topology
    layout: dict[str, Position] = Field(default_factory=dict)


class ValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topology: Topology
    layout: dict[str, Position] = Field(default_factory=dict)


class DesignSummary(BaseModel):
    id: UUID
    name: str
    version: int
    node_count: int


class DesignResponse(BaseModel):
    design: Design
    analysis: Analysis


class FieldError(BaseModel):
    field: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    issues: list[Issue] = []
    fields: list[FieldError] = []
    current_version: int | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


def _respond(design: Design) -> DesignResponse:
    return DesignResponse(design=design, analysis=analyse(design))


# =============================================================================
# Dependencies
# =============================================================================


def get_service(request: Request) -> DesignService:
    return request.app.state.service


Service = Annotated[DesignService, Depends(get_service)]


# =============================================================================
# Routes
# =============================================================================

router = APIRouter(prefix="/api")

ERRORS_404 = {404: {"model": ErrorResponse, "description": "Design not found"}}
ERRORS_409 = {409: {"model": ErrorResponse, "description": "Saved from a stale version"}}
ERRORS_422 = {422: {"model": ErrorResponse, "description": "Invalid design"}}


@router.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/component-types", tags=["catalog"])
def list_component_types(service: Service) -> list[ComponentType]:
    return list(service.component_types())


@router.post(
    "/designs",
    status_code=status.HTTP_201_CREATED,
    tags=["designs"],
    responses=ERRORS_422,
)
def create_design(body: CreateDesignRequest, service: Service) -> DesignResponse:
    return _respond(service.create(body.name))


@router.get("/designs", tags=["designs"])
def list_designs(service: Service) -> list[DesignSummary]:
    return [
        DesignSummary(id=d.id, name=d.name, version=d.version, node_count=len(d.nodes))
        for d in service.list()
    ]


# Declared before /designs/{design_id} so "validate" is never read as an id.
@router.post("/designs/validate", tags=["designs"], responses=ERRORS_422)
def validate_design(body: ValidateRequest, service: Service) -> Analysis:
    return service.validate(body.topology, body.layout)


@router.get("/designs/{design_id}", tags=["designs"], responses=ERRORS_404)
def get_design(design_id: UUID, service: Service) -> DesignResponse:
    return _respond(service.get(design_id))


@router.put(
    "/designs/{design_id}",
    tags=["designs"],
    responses={**ERRORS_404, **ERRORS_409, **ERRORS_422},
)
def save_design(design_id: UUID, body: SaveDesignRequest, service: Service) -> DesignResponse:
    design = service.save(
        design_id,
        expected_version=body.version,
        name=body.name,
        topology=body.topology,
        layout=body.layout,
    )
    return _respond(design)


# =============================================================================
# Error mapping: domain and service exceptions -> HTTP
# =============================================================================


def _error(status_code: int, body: ErrorBody) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(error=body).model_dump(mode="json", exclude_none=True),
    )


async def _on_domain_error(_: Request, exc: DomainError) -> JSONResponse:
    return _error(
        422,
        ErrorBody(code=exc.code, message=exc.message, issues=[exc.to_issue()]),
    )


async def _on_not_found(_: Request, exc: DesignNotFound) -> JSONResponse:
    return _error(404, ErrorBody(code="design_not_found", message=str(exc)))


async def _on_conflict(_: Request, exc: VersionConflict) -> JSONResponse:
    return _error(
        409,
        ErrorBody(code="version_conflict", message=str(exc), current_version=exc.current),
    )


async def _on_request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [
        FieldError(
            # ("body", "topology", "nodes", 0, ...) -> "topology.nodes.0...."
            field=".".join(str(part) for part in err["loc"] if part != "body"),
            message=err["msg"],
        )
        for err in exc.errors()
    ]
    return _error(
        422,
        ErrorBody(code="invalid_request", message="Some fields are invalid.", fields=fields),
    )


# =============================================================================
# App factory
# =============================================================================


def _default_service() -> DesignService:
    """DESIGNS_DIR set -> designs are saved as JSON files there; otherwise kept in memory."""
    folder = os.environ.get("DESIGNS_DIR")
    repository = JsonFileDesignRepository(folder) if folder else InMemoryDesignRepository()
    return DesignService(repository)


def create_app(service: DesignService | None = None) -> FastAPI:
    app = FastAPI(
        title="System Design Emulator",
        version="0.1.0",
        description="Build systems from users and servers, and see how they hold up.",
    )
    app.state.service = service or _default_service()

    app.add_exception_handler(DomainError, _on_domain_error)
    app.add_exception_handler(DesignNotFound, _on_not_found)
    app.add_exception_handler(VersionConflict, _on_conflict)
    app.add_exception_handler(RequestValidationError, _on_request_validation)

    # In development, prefer Vite's proxy (/api -> localhost:8000) over CORS.
    # Set CORS_ORIGINS="http://localhost:5173" only if the frontend calls the API directly.
    origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(router)
    return app
