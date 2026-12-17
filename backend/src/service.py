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
    incoming_rps: float
    capacity_rps: float
    utilization: float


class Analysis(BaseModel):
    issues: list[Issue]
    servers: dict[str, ServerMetrics]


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


# =============================================================================
# Service
# =============================================================================


class DesignService:
    def __init__(self, repository: DesignRepository) -> None:
        self._repository = repository

    def component_types(self) -> tuple[ComponentType, ...]:
        return COMPONENT_TYPES

    def create(self, name: str) -> Design:
        design = Design(id=uuid.uuid4(), name=name, version=1)
        self._repository.add(design)
        return design

    def get(self, design_id: UUID) -> Design:
        return self._repository.get(design_id)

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
    ) -> Design:
        """Replace a design's content. Raises DesignNotFound, VersionConflict or DomainError.

        Building the new Design runs every domain rule, so an invalid design is never stored.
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
        self._repository.replace(updated, expected_version=expected_version)
        return updated

    def validate(self, topology: Topology, layout: dict[str, Position]) -> Analysis:
        """Check an unsaved topology. Raises DomainError if a rule is broken."""
        draft = Design(id=uuid.uuid4(), name="draft", topology=topology, layout=layout)
        return analyse(draft)
