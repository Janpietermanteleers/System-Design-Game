"""Domain model for the system design emulator: users, servers and the design that connects them.

Layout of this module:
    1. Errors and issues   - how rule violations and warnings are reported
    2. Configs             - what the player can set on each component
    3. Nodes, edges, layout
    4. Topology            - the graph itself (immutable)
    5. Graph rules         - the ONE place where structural rules live
    6. Design              - the aggregate: the only way to change a topology
    7. Metrics             - numbers derived from a design (capacity, traffic, utilization)

Design decisions:
    - Every model is immutable (frozen). A change never edits an object in place; it builds
      a new topology, checks it, and only then stores it. A rejected change leaves the design
      exactly as it was.
    - All structural rules live in `check_topology`. Editor actions (add_node, connect, ...)
      and loading from JSON (model_validate) both go through it, so the rules can't drift apart.
    - Field-level problems (negative req/s, unknown kind) raise Pydantic's ValidationError.
      Graph problems (edge to a missing node, self-loop) raise DomainError with a stable code.
    - Warnings are not errors: a design with an unconnected server is allowed and can be saved,
      `Design.issues()` just reports it so the canvas can show it.
    - The domain never changes `version`. Bumping it on save is the service layer's job.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

# =============================================================================
# 1. Errors and issues
# =============================================================================

Severity = Literal["error", "warning"]


class Issue(BaseModel):
    """A problem with a design, in a shape the frontend can pin to a node or edge."""

    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    severity: Severity
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None


class DomainError(Exception):
    """A rule of the domain was broken. `code` is stable and meant for machines and tests."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        node_id: str | None = None,
        edge_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.node_id = node_id
        self.edge_id = edge_id

    def to_issue(self) -> Issue:
        return Issue(
            severity="error",
            code=self.code,
            message=self.message,
            node_id=self.node_id,
            edge_id=self.edge_id,
        )

    def __repr__(self) -> str:
        return f"DomainError(code={self.code!r}, message={self.message!r})"


# =============================================================================
# 2. Configs: what the player can set
# =============================================================================

MAX_RPS = 100_000
MAX_WORKERS = 1024
# Service time limits: 1 microsecond up to 1 hour per request. Together with the other
# limits (workers 1 to MAX_WORKERS = 1024, requests_per_second at most MAX_RPS = 100,000),
# they keep capacity and utilization finite, so an analysis can always be sent as JSON:
#   largest capacity    = 1024 workers * 1000 / 0.001 ms   ~ 1e9 req/s
#   smallest capacity   = 1 worker * 1000 / 3,600,000 ms   ~ 2.8e-4 req/s
#   largest utilization = (users nodes * 100,000) / 2.8e-4  ~ users nodes * 3.6e8
# Without them, 1e-320 ms makes capacity infinite and 1e308 ms makes utilization infinite.
MIN_SERVICE_TIME_MS = 0.001
MAX_SERVICE_TIME_MS = 3_600_000


class UsersConfig(BaseModel):
    """A population of users sending requests at a steady rate."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    label: str = "Users"
    requests_per_second: float = Field(gt=0, le=MAX_RPS)


class ServerConfig(BaseModel):
    """A server with a fixed number of workers. Each worker handles one request at a time."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    label: str = "Server"
    workers: int = Field(ge=1, le=MAX_WORKERS)
    service_time_ms: float = Field(ge=MIN_SERVICE_TIME_MS, le=MAX_SERVICE_TIME_MS)
    queue_limit: int = Field(default=100, ge=0)


Config = UsersConfig | ServerConfig


# =============================================================================
# 3. Nodes, edges, layout
# =============================================================================

NodeId = Annotated[str, Field(min_length=1)]


class UsersNode(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    id: NodeId
    kind: Literal["users"] = "users"
    config: UsersConfig


class ServerNode(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    id: NodeId
    kind: Literal["server"] = "server"
    config: ServerConfig


# The discriminator makes Pydantic pick the right class from "kind" when loading JSON.
Node = Annotated[UsersNode | ServerNode, Field(discriminator="kind")]

CONFIG_FOR_KIND: dict[str, type[BaseModel]] = {
    "users": UsersConfig,
    "server": ServerConfig,
}


class Edge(BaseModel):
    """A connection: `source` sends requests to `target`."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    id: Annotated[str, Field(min_length=1)]
    source: NodeId
    target: NodeId


class Position(BaseModel):
    """Where a node sits on the canvas. A UI concern, kept apart from the topology."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    x: float
    y: float


# =============================================================================
# 4. Topology: the graph
# =============================================================================


class Topology(BaseModel):
    """Nodes and edges. Tuples, not lists, so nobody can append to it from outside."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    nodes: tuple[Node, ...] = ()
    edges: tuple[Edge, ...] = ()

    def find_node(self, node_id: str) -> UsersNode | ServerNode | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def outgoing(self, node_id: str) -> tuple[Edge, ...]:
        return tuple(e for e in self.edges if e.source == node_id)

    def incoming(self, node_id: str) -> tuple[Edge, ...]:
        return tuple(e for e in self.edges if e.target == node_id)


# =============================================================================
# 5. Graph rules: the one place where structural rules live
# =============================================================================


def check_topology(topology: Topology) -> None:
    """Raise DomainError for the first broken rule. Returns None when the graph is valid."""
    nodes_by_id: dict[str, UsersNode | ServerNode] = {}
    for node in topology.nodes:
        if node.id in nodes_by_id:
            raise DomainError(
                "duplicate_node_id",
                f"There is already a node with id '{node.id}'.",
                node_id=node.id,
            )
        nodes_by_id[node.id] = node

    seen_edge_ids: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    for edge in topology.edges:
        _check_edge(edge, nodes_by_id, seen_edge_ids, seen_pairs)
        seen_edge_ids.add(edge.id)
        seen_pairs.add((edge.source, edge.target))


def _check_edge(
    edge: Edge,
    nodes_by_id: dict[str, UsersNode | ServerNode],
    seen_edge_ids: set[str],
    seen_pairs: set[tuple[str, str]],
) -> None:
    for end in (edge.source, edge.target):
        if end not in nodes_by_id:
            raise DomainError(
                "unknown_node",
                f"Edge '{edge.id}' points to node '{end}', which doesn't exist.",
                node_id=end,
                edge_id=edge.id,
            )
    if edge.id in seen_edge_ids:
        raise DomainError(
            "duplicate_edge_id",
            f"There is already an edge with id '{edge.id}'.",
            edge_id=edge.id,
        )
    if edge.source == edge.target:
        raise DomainError(
            "self_loop",
            "A node can't send requests to itself.",
            node_id=edge.source,
            edge_id=edge.id,
        )
    if nodes_by_id[edge.target].kind == "users":
        raise DomainError(
            "edge_into_users",
            "Users send requests; they can't receive them.",
            node_id=edge.target,
            edge_id=edge.id,
        )
    if nodes_by_id[edge.source].kind == "server":
        raise DomainError(
            "edge_out_of_server",
            "Servers can't send requests onwards yet.",
            node_id=edge.source,
            edge_id=edge.id,
        )
    if (edge.source, edge.target) in seen_pairs:
        raise DomainError(
            "duplicate_edge",
            f"'{edge.source}' is already connected to '{edge.target}'.",
            edge_id=edge.id,
        )


def check_layout(layout: dict[str, Position], topology: Topology) -> None:
    """A position may only exist for a node that exists. Nodes without a position are fine."""
    node_ids = {n.id for n in topology.nodes}
    for node_id in layout:
        if node_id not in node_ids:
            raise DomainError(
                "layout_unknown_node",
                f"The layout has a position for node '{node_id}', which doesn't exist.",
                node_id=node_id,
            )


# =============================================================================
# 6. Design: the aggregate
# =============================================================================


class Design(BaseModel):
    """A player's design. Change it only through its methods; each one keeps it valid.

    Loading from JSON:  Design.model_validate(data)   (runs every rule)
    Saving to JSON:     design.model_dump(mode="json")
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    id: UUID
    name: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    topology: Topology = Field(default_factory=Topology)
    layout: dict[str, Position] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _enforce_rules(self) -> Design:
        check_topology(self.topology)
        check_layout(self.layout, self.topology)
        return self

    # --- reading ---------------------------------------------------------

    @property
    def nodes(self) -> tuple[UsersNode | ServerNode, ...]:
        return self.topology.nodes

    @property
    def edges(self) -> tuple[Edge, ...]:
        return self.topology.edges

    def node(self, node_id: str) -> UsersNode | ServerNode:
        node = self.topology.find_node(node_id)
        if node is None:
            raise DomainError("unknown_node", f"There is no node '{node_id}'.", node_id=node_id)
        return node

    def position(self, node_id: str) -> Position | None:
        self.node(node_id)  # raises for unknown nodes
        return self.layout.get(node_id)

    def edge(self, edge_id: str) -> Edge:
        edge = next((e for e in self.edges if e.id == edge_id), None)
        if edge is None:
            raise DomainError("unknown_edge", f"There is no edge '{edge_id}'.", edge_id=edge_id)
        return edge

    # --- changing --------------------------------------------------------

    def add_node(self, node: UsersNode | ServerNode, position: Position | None = None) -> None:
        topology = self.topology.model_copy(update={"nodes": (*self.nodes, node)})
        layout = {**self.layout, node.id: position} if position is not None else self.layout
        self._commit(topology, layout)

    def move_node(self, node_id: str, position: Position) -> None:
        self.node(node_id)
        self._commit(self.topology, {**self.layout, node_id: position})

    def remove_node(self, node_id: str) -> None:
        self.node(node_id)
        topology = Topology(
            nodes=tuple(n for n in self.nodes if n.id != node_id),
            edges=tuple(e for e in self.edges if node_id not in (e.source, e.target)),
        )
        layout = {k: v for k, v in self.layout.items() if k != node_id}
        self._commit(topology, layout)

    def connect(self, edge: Edge) -> None:
        topology = self.topology.model_copy(update={"edges": (*self.edges, edge)})
        self._commit(topology, self.layout)

    def remove_edge(self, edge_id: str) -> None:
        self.edge(edge_id)
        topology = self.topology.model_copy(
            update={"edges": tuple(e for e in self.edges if e.id != edge_id)}
        )
        self._commit(topology, self.layout)

    def update_config(self, node_id: str, config: Config) -> None:
        node = self.node(node_id)
        expected = CONFIG_FOR_KIND[node.kind]
        if not isinstance(config, expected):
            raise DomainError(
                "config_kind_mismatch",
                f"A {node.kind} node needs a {expected.__name__}, not a {type(config).__name__}.",
                node_id=node_id,
            )
        updated = node.model_copy(update={"config": config})
        nodes = tuple(updated if n.id == node_id else n for n in self.nodes)
        self._commit(self.topology.model_copy(update={"nodes": nodes}), self.layout)

    def rename(self, name: str) -> None:
        if not name.strip():
            raise DomainError("empty_name", "A design needs a name.")
        object.__setattr__(self, "name", name)

    def _commit(self, topology: Topology, layout: dict[str, Position]) -> None:
        """The single gate every change passes through: check first, store only if valid.

        The model is frozen so that nobody can assign `design.topology = ...` from outside and
        skip the rules. Inside this one method we deliberately bypass that, after checking.
        """
        check_topology(topology)
        check_layout(layout, topology)
        object.__setattr__(self, "topology", topology)
        object.__setattr__(self, "layout", layout)

    # --- warnings --------------------------------------------------------

    def issues(self) -> list[Issue]:
        """Things that are allowed but probably not intended. Never contains errors."""
        found: list[Issue] = []
        load = utilization(self)
        for node in self.nodes:
            if node.kind == "users" and not self.topology.outgoing(node.id):
                found.append(
                    Issue(
                        severity="warning",
                        code="users_not_connected",
                        message=f"'{node.config.label}' isn't connected; its requests go nowhere.",
                        node_id=node.id,
                    )
                )
            if node.kind == "server":
                if not self.topology.incoming(node.id):
                    found.append(
                        Issue(
                            severity="warning",
                            code="server_no_traffic",
                            message=f"'{node.config.label}' receives no traffic.",
                            node_id=node.id,
                        )
                    )
                elif load[node.id] > 1:
                    found.append(
                        Issue(
                            severity="warning",
                            code="server_overloaded",
                            message=(
                                f"'{node.config.label}' gets more requests than it can handle "
                                f"({load[node.id]:.0%} of capacity)."
                            ),
                            node_id=node.id,
                        )
                    )
        return found


# =============================================================================
# 7. Metrics: numbers derived from a design
# =============================================================================


def capacity(config: ServerConfig) -> float:
    """Maximum throughput in requests per second.

    Multiply before dividing: 7 * 1000 / 35 is exactly 200.0,
    while 7 / (35 / 1000) is 199.99999999999997.
    """
    return config.workers * 1000 / config.service_time_ms


def traffic(design: Design) -> dict[str, float]:
    """Incoming requests per second for every server.

    A users node splits its traffic evenly across all servers it's connected to.
    (A load balancer will make that choice explicit later.)
    """
    incoming = {n.id: 0.0 for n in design.nodes if n.kind == "server"}
    for node in design.nodes:
        if node.kind != "users":
            continue
        targets = design.topology.outgoing(node.id)
        if not targets:
            continue
        share = node.config.requests_per_second / len(targets)
        for edge in targets:
            incoming[edge.target] += share
    return incoming


def utilization(design: Design) -> dict[str, float]:
    """Incoming traffic divided by capacity, per server. 1.0 means exactly at capacity."""
    incoming = traffic(design)
    return {n.id: incoming[n.id] / capacity(n.config) for n in design.nodes if n.kind == "server"}


__all__ = [
    "CONFIG_FOR_KIND",
    "MAX_SERVICE_TIME_MS",
    "MIN_SERVICE_TIME_MS",
    "Config",
    "Design",
    "DomainError",
    "Edge",
    "Issue",
    "Node",
    "Position",
    "ServerConfig",
    "ServerNode",
    "Topology",
    "UsersConfig",
    "UsersNode",
    "capacity",
    "check_layout",
    "check_topology",
    "traffic",
    "utilization",
]
