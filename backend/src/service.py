"""Use cases: what the app can do with designs. No HTTP in here; the API layer maps to it.

The service owns two things the domain deliberately doesn't:
    - creating ids and bumping the version on save
    - turning a design into an Analysis (warnings + numbers) for the frontend
"""

from __future__ import annotations

import uuid
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from src.domain import (
    Design,
    DomainError,
    Issue,
    Position,
    ServerConfig,
    Topology,
    UsersConfig,
    capacity,
    traffic,
    utilization,
)
from src.repository import DesignRepository, VersionConflict

# =============================================================================
# Component catalog: what the palette shows and how the settings forms are built
# =============================================================================


class ComponentType(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["users", "server"]
    label: str
    description: str
    default_config: dict
    config_schema: dict


COMPONENT_TYPES: tuple[ComponentType, ...] = (
    ComponentType(
        kind="users",
        label="Users",
        description="People using your system. They send requests at a steady rate.",
        default_config=UsersConfig(requests_per_second=10).model_dump(),
        config_schema=UsersConfig.model_json_schema(),
    ),
    ComponentType(
        kind="server",
        label="Server",
        description=(
            "Handles requests. Each worker handles one request at a time, "
            "and each request takes the service time."
        ),
        default_config=ServerConfig(workers=4, service_time_ms=50).model_dump(),
        config_schema=ServerConfig.model_json_schema(),
    ),
)


# =============================================================================
# Analysis: what the frontend shows on top of the canvas
# =============================================================================


class ServerMetrics(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    incoming_rps: float
    capacity_rps: float
    utilization: float


class Analysis(BaseModel):
    # Refuse inf/NaN: Pydantic would otherwise send them to the client as null.
    model_config = ConfigDict(allow_inf_nan=False)

    issues: list[Issue]
    servers: dict[str, ServerMetrics]


class DesignWithAnalysis(BaseModel):
    """A stored design together with the analysis computed from that same design."""

    design: Design
    analysis: Analysis


def analyse(design: Design) -> Analysis:
    incoming = traffic(design)
    load = utilization(design)
    servers = {
        node.id: ServerMetrics(
            incoming_rps=incoming[node.id],
            capacity_rps=capacity(node.config),
            utilization=load[node.id],
        )
        for node in design.nodes
        if node.kind == "server"
    }
    return Analysis(issues=design.issues(), servers=servers)


def checked_analysis(design: Design) -> Analysis:
    """`analyse`, but a failure becomes DomainError("analysis_unavailable").

    The domain limits should keep every number finite. This is the safety net in case
    they don't: a design whose analysis can't be computed or sent is refused, not stored.
    Pydantic's ValidationError (e.g. an infinite metric) is a ValueError.
    """
    try:
        return analyse(design)
    except (ArithmeticError, ValueError) as exc:
        raise DomainError(
            "analysis_unavailable",
            "This design's numbers can't be calculated. "
            "Check the servers' service times and the users' request rates.",
        ) from exc


# =============================================================================
# Service
# =============================================================================


class DesignService:
    def __init__(self, repository: DesignRepository) -> None:
        self._repository = repository

    def component_types(self) -> tuple[ComponentType, ...]:
        return COMPONENT_TYPES

    def create(self, name: str) -> DesignWithAnalysis:
        design = Design(id=uuid.uuid4(), name=name, version=1)
        analysis = checked_analysis(design)  # before storing: a failure stores nothing
        self._repository.add(design)
        return DesignWithAnalysis(design=design, analysis=analysis)

    def get(self, design_id: UUID) -> Design:
        return self._repository.get(design_id)

    def open(self, design_id: UUID) -> DesignWithAnalysis:
        """Load a design with its analysis. Raises DesignNotFound or DomainError."""
        design = self._repository.get(design_id)
        return DesignWithAnalysis(design=design, analysis=checked_analysis(design))

    def list(self) -> list[Design]:
        return sorted(self._repository.list(), key=lambda d: d.name.lower())

    def save(
        self,
        design_id: UUID,
        *,
        expected_version: int,
        name: str,
        topology: Topology,
        layout: dict[str, Position],
    ) -> DesignWithAnalysis:
        """Replace a design's content. Raises DesignNotFound, VersionConflict or DomainError.

        The order matters, so that a refused save never changes what's stored:
            1. version check     - a stale copy is reported before any rule errors
            2. build the Design  - runs every domain rule
            3. checked_analysis  - a design whose analysis can't be sent is refused
            4. repository.replace, as the last step: nothing that can fail comes after it
        If anything before step 4 fails, the stored design and its version are unchanged,
        so the client can fix the problem and retry with the same version.
        """
        stored = self._repository.get(design_id)  # raises DesignNotFound
        if stored.version != expected_version:
            # Report a stale save before any rule errors: the client is editing an old copy.
            raise VersionConflict(design_id, expected_version, stored.version)
        updated = Design(
            id=design_id,
            name=name,
            version=expected_version + 1,
            topology=topology,
            layout=layout,
        )
        analysis = checked_analysis(updated)
        self._repository.replace(updated, expected_version=expected_version)
        return DesignWithAnalysis(design=updated, analysis=analysis)

    def validate(self, topology: Topology, layout: dict[str, Position]) -> Analysis:
        """Check an unsaved topology. Raises DomainError if a rule is broken."""
        draft = Design(id=uuid.uuid4(), name="draft", topology=topology, layout=layout)
        return checked_analysis(draft)
