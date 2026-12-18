"""Tests for src/domain.py, in the same order as the module's sections."""

import json
import math
import uuid

import pytest
from pydantic import ValidationError

from src.domain import (
    MAX_SERVICE_TIME_MS,
    MIN_SERVICE_TIME_MS,
    Design,
    DomainError,
    Edge,
    Issue,
    Position,
    ServerConfig,
    ServerNode,
    Topology,
    UsersConfig,
    UsersNode,
    capacity,
    traffic,
    utilization,
)

# =============================================================================
# Helpers
# =============================================================================
# Node and edge ids are short and fixed ("u1", "s1") so failures are easy to read.
# Only the design's own id is random, because no test cares about it.


def users(id: str, rps: float = 10) -> UsersNode:
    return UsersNode(id=id, config=UsersConfig(requests_per_second=rps))


def server(id: str, workers: int = 4, service_time_ms: float = 50) -> ServerNode:
    return ServerNode(id=id, config=ServerConfig(workers=workers, service_time_ms=service_time_ms))


def edge(source: str, target: str, id: str | None = None) -> Edge:
    return Edge(id=id or f"{source}->{target}", source=source, target=target)


def at(x: float = 0, y: float = 0) -> Position:
    return Position(x=x, y=y)


def empty_design() -> Design:
    return Design(id=uuid.uuid4(), name="test design")


def design_with(*nodes, edges=()) -> Design:
    """Build a design by replaying editor actions, so every rule is applied."""
    design = empty_design()
    for i, node in enumerate(nodes):
        design.add_node(node, at(x=i * 100))
    for e in edges:
        design.connect(e)
    return design


def codes(issues: list[Issue]) -> set[str]:
    return {i.code for i in issues}


# =============================================================================
# Configs
# =============================================================================


class TestUsersConfig:
    def test_has_default_label(self):
        assert UsersConfig(requests_per_second=10).label == "Users"

    def test_accepts_fractional_rps(self):
        assert UsersConfig(requests_per_second=0.5).requests_per_second == 0.5

    def test_accepts_the_maximum_rps(self):
        assert UsersConfig(requests_per_second=100_000).requests_per_second == 100_000

    @pytest.mark.parametrize("rps", [0, -5, 100_001])
    def test_rps_out_of_range_is_rejected(self, rps):
        with pytest.raises(ValidationError):
            UsersConfig(requests_per_second=rps)

    def test_rps_is_required(self):
        with pytest.raises(ValidationError):
            UsersConfig()

    def test_unknown_fields_are_rejected(self):
        # Catches typos like "request_per_second" coming from the frontend.
        with pytest.raises(ValidationError):
            UsersConfig(requests_per_second=10, request_per_second=20)

    def test_is_immutable(self):
        config = UsersConfig(requests_per_second=10)
        with pytest.raises(ValidationError):
            config.requests_per_second = 20


class TestServerConfig:
    def test_defaults(self):
        config = ServerConfig(workers=4, service_time_ms=50)
        assert config.label == "Server"
        assert config.queue_limit == 100

    @pytest.mark.parametrize("workers", [0, -1, 1025])
    def test_workers_out_of_range_is_rejected(self, workers):
        with pytest.raises(ValidationError):
            ServerConfig(workers=workers, service_time_ms=50)

    @pytest.mark.parametrize("workers", [1, 1024])
    def test_workers_boundaries_are_accepted(self, workers):
        assert ServerConfig(workers=workers, service_time_ms=50).workers == workers

    def test_workers_must_be_whole_number(self):
        with pytest.raises(ValidationError):
            ServerConfig(workers=2.5, service_time_ms=50)

    @pytest.mark.parametrize("service_time_ms", [0, -10])
    def test_service_time_must_be_positive(self, service_time_ms):
        with pytest.raises(ValidationError):
            ServerConfig(workers=4, service_time_ms=service_time_ms)

    @pytest.mark.parametrize("service_time_ms", [1e-320, 0.0009, 3_600_001, 1e308])
    def test_service_time_out_of_range_is_rejected(self, service_time_ms):
        # 1e-320 would make capacity infinite, 1e308 would make utilization infinite.
        with pytest.raises(ValidationError):
            ServerConfig(workers=4, service_time_ms=service_time_ms)

    @pytest.mark.parametrize("service_time_ms", [0.001, 3_600_000])
    def test_service_time_boundaries_are_accepted(self, service_time_ms):
        config = ServerConfig(workers=4, service_time_ms=service_time_ms)
        assert config.service_time_ms == service_time_ms

    def test_service_time_limits_are_exported(self):
        assert (MIN_SERVICE_TIME_MS, MAX_SERVICE_TIME_MS) == (0.001, 3_600_000)

    def test_negative_queue_limit_is_rejected(self):
        with pytest.raises(ValidationError):
            ServerConfig(workers=4, service_time_ms=50, queue_limit=-1)

    def test_queue_limit_of_zero_is_allowed(self):
        # Zero means: no waiting line, reject when all workers are busy.
        assert ServerConfig(workers=4, service_time_ms=50, queue_limit=0).queue_limit == 0


NON_FINITE = [math.inf, -math.inf, math.nan]


class TestNonFiniteNumbersAreRejected:
    """inf and NaN can't be sent as JSON, so no model may hold them."""

    @pytest.mark.parametrize("value", NON_FINITE)
    def test_service_time(self, value):
        with pytest.raises(ValidationError):
            ServerConfig(workers=4, service_time_ms=value)

    @pytest.mark.parametrize("value", NON_FINITE)
    def test_requests_per_second(self, value):
        with pytest.raises(ValidationError):
            UsersConfig(requests_per_second=value)

    @pytest.mark.parametrize("value", NON_FINITE)
    @pytest.mark.parametrize("axis", ["x", "y"])
    def test_position(self, value, axis):
        coords = {"x": 0.0, "y": 0.0, axis: value}
        with pytest.raises(ValidationError):
            Position(**coords)

    @pytest.mark.parametrize("token", ["Infinity", "-Infinity", "NaN"])
    def test_service_time_in_json_text(self, token):
        text = json.dumps(valid_data()).replace(
            '"service_time_ms": 50', f'"service_time_ms": {token}'
        )
        assert token in text
        with pytest.raises(ValidationError):
            Design.model_validate_json(text)

    @pytest.mark.parametrize("token", ["Infinity", "-Infinity", "NaN"])
    def test_position_in_json_text(self, token):
        text = json.dumps(valid_data()).replace('"x": 200', f'"x": {token}')
        assert token in text
        with pytest.raises(ValidationError):
            Design.model_validate_json(text)


# =============================================================================
# Nodes, edges, positions
# =============================================================================


class TestNodesAndEdges:
    def test_users_node_kind_is_users(self):
        assert users("u1").kind == "users"

    def test_server_node_kind_is_server(self):
        assert server("s1").kind == "server"

    def test_node_with_empty_id_is_rejected(self):
        with pytest.raises(ValidationError):
            UsersNode(id="", config=UsersConfig(requests_per_second=10))

    def test_users_node_with_server_config_is_rejected(self):
        with pytest.raises(ValidationError):
            UsersNode(id="u1", config=ServerConfig(workers=1, service_time_ms=10))

    def test_edge_with_empty_id_is_rejected(self):
        with pytest.raises(ValidationError):
            Edge(id="", source="u1", target="s1")

    def test_position_accepts_negative_coordinates(self):
        # The canvas can be panned anywhere.
        assert Position(x=-250, y=-10.5).x == -250


# =============================================================================
# Design: creating and reading
# =============================================================================


class TestDesignBasics:
    def test_new_design_is_empty(self):
        design = empty_design()
        assert design.nodes == ()
        assert design.edges == ()
        assert design.layout == {}

    def test_new_design_starts_at_version_1(self):
        assert empty_design().version == 1

    def test_design_needs_a_name(self):
        with pytest.raises(ValidationError):
            Design(id=uuid.uuid4(), name="")

    def test_design_id_accepts_a_uuid_string(self):
        design = Design(id=str(uuid.uuid4()), name="x")
        assert isinstance(design.id, uuid.UUID)

    def test_design_id_must_be_a_uuid(self):
        with pytest.raises(ValidationError):
            Design(id="not-a-uuid", name="x")

    def test_reading_an_unknown_node_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().node("nope")
        assert err.value.code == "unknown_node"
        assert err.value.node_id == "nope"

    def test_reading_an_unknown_edge_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().edge("nope")
        assert err.value.code == "unknown_edge"

    def test_edge_can_be_read_by_id(self):
        design = design_with(users("u1"), server("s1"), edges=[edge("u1", "s1", id="e1")])
        assert design.edge("e1").target == "s1"


class TestDesignIsProtected:
    """Nobody can bypass the rules by changing the design's fields directly."""

    def test_nodes_cannot_be_appended_to(self):
        design = design_with(users("u1"))
        with pytest.raises(AttributeError):
            design.nodes.append(server("s1"))

    def test_topology_cannot_be_replaced(self):
        design = empty_design()
        with pytest.raises(ValidationError):
            design.topology = Topology(nodes=(users("u1"),))

    def test_layout_cannot_be_replaced(self):
        design = empty_design()
        with pytest.raises(ValidationError):
            design.layout = {"ghost": at()}

    def test_version_cannot_be_changed_directly(self):
        design = empty_design()
        with pytest.raises(ValidationError):
            design.version = 2


# =============================================================================
# Design: adding nodes
# =============================================================================


class TestAddNode:
    def test_added_node_is_in_the_design(self):
        design = empty_design()
        design.add_node(users("u1"))
        assert design.node("u1").kind == "users"

    def test_nodes_keep_insertion_order(self):
        design = design_with(users("u1"), server("s1"), server("s2"))
        assert [n.id for n in design.nodes] == ["u1", "s1", "s2"]

    def test_added_node_gets_its_position(self):
        design = empty_design()
        design.add_node(server("s1"), at(120, 40))
        assert design.position("s1") == Position(x=120, y=40)

    def test_node_without_position_is_allowed(self):
        design = empty_design()
        design.add_node(server("s1"))
        assert design.position("s1") is None

    def test_duplicate_node_id_is_rejected(self):
        design = design_with(users("u1"))
        with pytest.raises(DomainError) as err:
            design.add_node(server("u1"))
        assert err.value.code == "duplicate_node_id"
        assert err.value.node_id == "u1"

    def test_rejected_node_leaves_design_unchanged(self):
        design = design_with(users("u1"))
        before = design.model_dump()
        with pytest.raises(DomainError):
            design.add_node(server("u1"), at(999, 999))
        assert design.model_dump() == before

    def test_adding_does_not_change_the_version(self):
        # Bumping the version on save is the service layer's job, not the domain's.
        design = empty_design()
        design.add_node(users("u1"))
        assert design.version == 1


# =============================================================================
# Design: moving nodes
# =============================================================================


class TestMoveNode:
    def test_moving_a_node_updates_its_position(self):
        design = design_with(server("s1"))
        design.move_node("s1", at(300, 200))
        assert design.position("s1") == Position(x=300, y=200)

    def test_moving_a_node_without_position_gives_it_one(self):
        design = empty_design()
        design.add_node(server("s1"))
        design.move_node("s1", at(5, 5))
        assert design.position("s1") == Position(x=5, y=5)

    def test_moving_does_not_affect_other_nodes(self):
        design = empty_design()
        design.add_node(users("u1"), at(0, 0))
        design.add_node(server("s1"), at(100, 0))
        design.move_node("s1", at(500, 500))
        assert design.position("u1") == Position(x=0, y=0)

    def test_moving_an_unknown_node_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().move_node("ghost", at())
        assert err.value.code == "unknown_node"

    def test_position_of_unknown_node_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().position("ghost")
        assert err.value.code == "unknown_node"


# =============================================================================
# Design: connecting
# =============================================================================


class TestConnect:
    def test_users_can_connect_to_server(self):
        design = design_with(users("u1"), server("s1"))
        design.connect(edge("u1", "s1", id="e1"))
        assert [e.id for e in design.edges] == ["e1"]

    def test_users_can_connect_to_several_servers(self):
        design = design_with(users("u1"), server("s1"), server("s2"))
        design.connect(edge("u1", "s1"))
        design.connect(edge("u1", "s2"))
        assert len(design.edges) == 2

    def test_several_users_can_connect_to_one_server(self):
        design = design_with(users("u1"), users("u2"), server("s1"))
        design.connect(edge("u1", "s1"))
        design.connect(edge("u2", "s1"))
        assert len(design.edges) == 2

    @pytest.mark.parametrize(("source", "target"), [("ghost", "s1"), ("u1", "ghost")])
    def test_connecting_to_unknown_node_is_rejected(self, source, target):
        design = design_with(users("u1"), server("s1"))
        with pytest.raises(DomainError) as err:
            design.connect(edge(source, target, id="e1"))
        assert err.value.code == "unknown_node"
        assert err.value.node_id == "ghost"
        assert err.value.edge_id == "e1"

    def test_edge_into_users_is_rejected(self):
        design = design_with(users("u1"), users("u2"))
        with pytest.raises(DomainError) as err:
            design.connect(edge("u1", "u2"))
        assert err.value.code == "edge_into_users"

    def test_edge_from_server_into_users_is_rejected(self):
        design = design_with(users("u1"), server("s1"))
        with pytest.raises(DomainError) as err:
            design.connect(edge("s1", "u1"))
        assert err.value.code == "edge_into_users"

    def test_edge_out_of_server_is_rejected(self):
        design = design_with(server("s1"), server("s2"))
        with pytest.raises(DomainError) as err:
            design.connect(edge("s1", "s2"))
        assert err.value.code == "edge_out_of_server"

    def test_self_loop_is_rejected(self):
        design = design_with(server("s1"))
        with pytest.raises(DomainError) as err:
            design.connect(edge("s1", "s1"))
        assert err.value.code == "self_loop"

    def test_duplicate_edge_is_rejected(self):
        design = design_with(users("u1"), server("s1"), edges=[edge("u1", "s1", id="e1")])
        with pytest.raises(DomainError) as err:
            design.connect(edge("u1", "s1", id="e2"))
        assert err.value.code == "duplicate_edge"

    def test_duplicate_edge_id_is_rejected(self):
        design = design_with(
            users("u1"), server("s1"), server("s2"), edges=[edge("u1", "s1", id="e1")]
        )
        with pytest.raises(DomainError) as err:
            design.connect(edge("u1", "s2", id="e1"))
        assert err.value.code == "duplicate_edge_id"

    def test_rejected_edge_is_not_added(self):
        design = design_with(users("u1"), users("u2"))
        with pytest.raises(DomainError):
            design.connect(edge("u1", "u2"))
        assert design.edges == ()


# =============================================================================
# Design: removing
# =============================================================================


class TestRemove:
    def test_removing_a_node_removes_it(self):
        design = design_with(users("u1"), server("s1"))
        design.remove_node("s1")
        assert [n.id for n in design.nodes] == ["u1"]

    def test_removing_a_node_also_removes_its_edges(self):
        design = design_with(
            users("u1"), server("s1"), server("s2"), edges=[edge("u1", "s1"), edge("u1", "s2")]
        )
        design.remove_node("s1")
        assert [(e.source, e.target) for e in design.edges] == [("u1", "s2")]

    def test_removing_users_removes_all_their_outgoing_edges(self):
        design = design_with(
            users("u1"), server("s1"), server("s2"), edges=[edge("u1", "s1"), edge("u1", "s2")]
        )
        design.remove_node("u1")
        assert design.edges == ()

    def test_removing_a_node_also_removes_its_position(self):
        design = design_with(users("u1"), server("s1"))
        design.remove_node("s1")
        assert "s1" not in design.layout

    def test_removing_an_unknown_node_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().remove_node("ghost")
        assert err.value.code == "unknown_node"

    def test_removed_node_id_can_be_reused(self):
        design = design_with(server("s1"))
        design.remove_node("s1")
        design.add_node(server("s1"))
        assert design.node("s1").kind == "server"

    def test_removing_an_edge_keeps_the_nodes(self):
        design = design_with(users("u1"), server("s1"), edges=[edge("u1", "s1", id="e1")])
        design.remove_edge("e1")
        assert design.edges == ()
        assert len(design.nodes) == 2

    def test_removing_an_unknown_edge_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().remove_edge("ghost")
        assert err.value.code == "unknown_edge"


# =============================================================================
# Design: updating config and name
# =============================================================================


class TestUpdate:
    def test_update_config_replaces_server_settings(self):
        design = design_with(server("s1", workers=4))
        design.update_config("s1", ServerConfig(workers=8, service_time_ms=20))
        assert design.node("s1").config.workers == 8
        assert design.node("s1").config.service_time_ms == 20

    def test_update_config_replaces_users_settings(self):
        design = design_with(users("u1", rps=10))
        design.update_config("u1", UsersConfig(requests_per_second=500))
        assert design.node("u1").config.requests_per_second == 500

    def test_update_config_keeps_edges_position_and_order(self):
        design = design_with(users("u1"), server("s1"), server("s2"), edges=[edge("u1", "s1")])
        position = design.position("s1")
        design.update_config("s1", ServerConfig(workers=8, service_time_ms=20))
        assert len(design.edges) == 1
        assert design.position("s1") == position
        assert [n.id for n in design.nodes] == ["u1", "s1", "s2"]

    def test_users_config_on_a_server_node_is_rejected(self):
        design = design_with(server("s1"))
        with pytest.raises(DomainError) as err:
            design.update_config("s1", UsersConfig(requests_per_second=10))
        assert err.value.code == "config_kind_mismatch"
        assert err.value.node_id == "s1"

    def test_server_config_on_a_users_node_is_rejected(self):
        design = design_with(users("u1"))
        with pytest.raises(DomainError) as err:
            design.update_config("u1", ServerConfig(workers=1, service_time_ms=10))
        assert err.value.code == "config_kind_mismatch"

    def test_rejected_config_update_leaves_node_unchanged(self):
        design = design_with(server("s1", workers=4))
        with pytest.raises(DomainError):
            design.update_config("s1", UsersConfig(requests_per_second=10))
        assert design.node("s1").config.workers == 4

    def test_updating_config_of_unknown_node_is_rejected(self):
        with pytest.raises(DomainError) as err:
            empty_design().update_config("ghost", UsersConfig(requests_per_second=10))
        assert err.value.code == "unknown_node"

    def test_rename(self):
        design = empty_design()
        design.rename("Checkout service")
        assert design.name == "Checkout service"

    @pytest.mark.parametrize("name", ["", "   "])
    def test_rename_to_blank_is_rejected(self, name):
        design = empty_design()
        with pytest.raises(DomainError) as err:
            design.rename(name)
        assert err.value.code == "empty_name"
        assert design.name == "test design"


# =============================================================================
# DomainError
# =============================================================================


class TestDomainError:
    def test_carries_a_readable_message(self):
        design = design_with(users("u1"))
        with pytest.raises(DomainError) as err:
            design.add_node(server("u1"))
        assert "u1" in err.value.message
        assert str(err.value) == err.value.message

    def test_converts_to_an_error_issue(self):
        error = DomainError("self_loop", "No loops.", node_id="s1", edge_id="e1")
        issue = error.to_issue()
        assert issue == Issue(
            severity="error", code="self_loop", message="No loops.", node_id="s1", edge_id="e1"
        )


# =============================================================================
# Warnings
# =============================================================================


class TestIssues:
    def test_empty_design_has_no_issues(self):
        assert empty_design().issues() == []

    def test_valid_connected_design_has_no_issues(self):
        design = design_with(users("u1"), server("s1"), edges=[edge("u1", "s1")])
        assert design.issues() == []

    def test_unconnected_users_gives_warning(self):
        design = design_with(users("u1"))
        [issue] = design.issues()
        assert (issue.code, issue.node_id, issue.severity) == (
            "users_not_connected",
            "u1",
            "warning",
        )

    def test_server_without_traffic_gives_warning(self):
        design = design_with(server("s1"))
        [issue] = design.issues()
        assert (issue.code, issue.node_id, issue.severity) == ("server_no_traffic", "s1", "warning")

    def test_one_warning_per_problem_node(self):
        design = design_with(users("u1"), users("u2"), server("s1"), server("s2"))
        assert sorted((i.code, i.node_id) for i in design.issues()) == [
            ("server_no_traffic", "s1"),
            ("server_no_traffic", "s2"),
            ("users_not_connected", "u1"),
            ("users_not_connected", "u2"),
        ]

    def test_only_the_unconnected_server_is_flagged(self):
        design = design_with(users("u1"), server("s1"), server("s2"), edges=[edge("u1", "s1")])
        assert [(i.code, i.node_id) for i in design.issues()] == [("server_no_traffic", "s2")]

    def test_overloaded_server_gives_warning(self):
        # capacity = 4 * 1000 / 50 = 80 rps; 100 rps is too much.
        design = design_with(users("u1", rps=100), server("s1"), edges=[edge("u1", "s1")])
        [issue] = design.issues()
        assert (issue.code, issue.node_id) == ("server_overloaded", "s1")
        assert "125%" in issue.message

    def test_server_exactly_at_capacity_is_not_flagged(self):
        design = design_with(users("u1", rps=80), server("s1"), edges=[edge("u1", "s1")])
        assert design.issues() == []

    def test_overload_warning_disappears_after_adding_workers(self):
        design = design_with(users("u1", rps=100), server("s1"), edges=[edge("u1", "s1")])
        design.update_config("s1", ServerConfig(workers=8, service_time_ms=50))
        assert design.issues() == []

    def test_warnings_disappear_after_connecting(self):
        design = design_with(users("u1"), server("s1"))
        assert codes(design.issues()) == {"users_not_connected", "server_no_traffic"}
        design.connect(edge("u1", "s1"))
        assert design.issues() == []

    def test_warnings_come_back_after_removing_the_edge(self):
        design = design_with(users("u1"), server("s1"), edges=[edge("u1", "s1", id="e1")])
        design.remove_edge("e1")
        assert codes(design.issues()) == {"users_not_connected", "server_no_traffic"}

    def test_every_issue_has_a_message_that_uses_the_label(self):
        design = design_with(users("u1"), server("s1"))
        messages = [i.message for i in design.issues()]
        assert all(messages)
        assert any("Users" in m for m in messages)
        assert any("Server" in m for m in messages)

    def test_issues_never_contain_errors(self):
        # Errors are prevented by the rules, so issues() only ever holds warnings.
        design = design_with(
            users("u1", rps=500), server("s1"), server("s2"), edges=[edge("u1", "s1")]
        )
        assert all(i.severity == "warning" for i in design.issues())


# =============================================================================
# Metrics
# =============================================================================


class TestCapacity:
    def test_is_workers_divided_by_service_time(self):
        assert capacity(ServerConfig(workers=4, service_time_ms=50)) == 80

    def test_one_worker_at_1ms_handles_1000_rps(self):
        assert capacity(ServerConfig(workers=1, service_time_ms=1)) == 1000

    def test_non_whole_result(self):
        result = capacity(ServerConfig(workers=1, service_time_ms=30))
        assert result == pytest.approx(33.333, rel=1e-3)

    def test_does_not_suffer_from_float_rounding(self):
        # 7 / (35 / 1000) gives 199.99999999999997; 7 * 1000 / 35 gives exactly 200.0.
        assert capacity(ServerConfig(workers=7, service_time_ms=35)) == 200

    def test_queue_limit_does_not_change_capacity(self):
        small = ServerConfig(workers=4, service_time_ms=50, queue_limit=0)
        large = ServerConfig(workers=4, service_time_ms=50, queue_limit=10_000)
        assert capacity(small) == capacity(large)


class TestTraffic:
    def test_empty_design_has_no_traffic(self):
        assert traffic(empty_design()) == {}

    def test_server_receives_all_traffic_from_single_users_node(self):
        design = design_with(users("u1", rps=100), server("s1"), edges=[edge("u1", "s1")])
        assert traffic(design) == {"s1": 100}

    def test_users_traffic_is_split_evenly_across_two_servers(self):
        design = design_with(
            users("u1", rps=100),
            server("s1"),
            server("s2"),
            edges=[edge("u1", "s1"), edge("u1", "s2")],
        )
        assert traffic(design) == {"s1": 50, "s2": 50}

    def test_users_traffic_split_across_three_servers(self):
        design = design_with(
            users("u1", rps=90),
            server("s1"),
            server("s2"),
            server("s3"),
            edges=[edge("u1", "s1"), edge("u1", "s2"), edge("u1", "s3")],
        )
        assert traffic(design) == pytest.approx({"s1": 30, "s2": 30, "s3": 30})

    def test_server_receives_traffic_from_multiple_users_nodes(self):
        design = design_with(
            users("u1", rps=30),
            users("u2", rps=70),
            server("s1"),
            edges=[edge("u1", "s1"), edge("u2", "s1")],
        )
        assert traffic(design) == {"s1": 100}

    def test_unconnected_server_receives_zero_traffic(self):
        design = design_with(
            users("u1", rps=100), server("s1"), server("s2"), edges=[edge("u1", "s1")]
        )
        assert traffic(design) == {"s1": 100, "s2": 0}

    def test_unconnected_users_send_no_traffic(self):
        design = design_with(users("u1", rps=100), server("s1"))
        assert traffic(design) == {"s1": 0}

    def test_only_servers_are_reported(self):
        design = design_with(users("u1", rps=100), server("s1"), edges=[edge("u1", "s1")])
        assert "u1" not in traffic(design)

    def test_follows_config_updates(self):
        design = design_with(users("u1", rps=100), server("s1"), edges=[edge("u1", "s1")])
        design.update_config("u1", UsersConfig(requests_per_second=250))
        assert traffic(design) == {"s1": 250}


class TestUtilization:
    def test_is_incoming_traffic_divided_by_capacity(self):
        # capacity = 4 * 1000 / 50 = 80 rps
        design = design_with(users("u1", rps=80), server("s1"), edges=[edge("u1", "s1")])
        assert utilization(design) == {"s1": 1.0}

    def test_half_loaded_server(self):
        design = design_with(users("u1", rps=40), server("s1"), edges=[edge("u1", "s1")])
        assert utilization(design) == {"s1": 0.5}

    def test_overloaded_server_is_above_one(self):
        design = design_with(users("u1", rps=160), server("s1"), edges=[edge("u1", "s1")])
        assert utilization(design) == {"s1": 2.0}

    def test_idle_server_is_zero(self):
        assert utilization(design_with(server("s1"))) == {"s1": 0.0}

    def test_adding_a_second_server_halves_utilization(self):
        one = design_with(users("u1", rps=80), server("s1"), edges=[edge("u1", "s1")])
        two = design_with(
            users("u1", rps=80),
            server("s1"),
            server("s2"),
            edges=[edge("u1", "s1"), edge("u1", "s2")],
        )
        assert utilization(two)["s1"] == utilization(one)["s1"] / 2

    def test_different_servers_have_different_utilization(self):
        design = design_with(
            users("u1", rps=80),
            server("s1", workers=4),
            server("s2", workers=1),
            edges=[edge("u1", "s1"), edge("u1", "s2")],
        )
        # each gets 40 rps; s1 capacity 80, s2 capacity 20
        assert utilization(design) == {"s1": 0.5, "s2": 2.0}


class TestExtremeValidDesignsStayFinite:
    """The limits together keep every metric finite. Check the two corners."""

    def assert_finite_and_dumpable(self, design: Design) -> None:
        metrics = {
            "capacity": {n.id: capacity(n.config) for n in design.nodes if n.kind == "server"},
            "traffic": traffic(design),
            "utilization": utilization(design),
        }
        for numbers in metrics.values():
            assert all(math.isfinite(v) for v in numbers.values()), numbers
        json.dumps({"design": design.model_dump(mode="json"), "metrics": metrics}, allow_nan=False)

    def test_fastest_largest_server(self):
        design = design_with(
            users("u1", rps=100_000),
            server("s1", workers=1024, service_time_ms=0.001),
            edges=[edge("u1", "s1")],
        )
        assert capacity(design.node("s1").config) == pytest.approx(1.024e9)
        self.assert_finite_and_dumpable(design)

    def test_slowest_smallest_server_under_heaviest_load(self):
        crowd = [users(f"u{i}", rps=100_000) for i in range(50)]
        design = design_with(
            *crowd,
            server("s1", workers=1, service_time_ms=3_600_000),
            edges=[edge(u.id, "s1") for u in crowd],
        )
        assert traffic(design) == {"s1": 5_000_000}
        assert utilization(design)["s1"] == pytest.approx(1.8e10)
        self.assert_finite_and_dumpable(design)


# =============================================================================
# Saving and loading
# =============================================================================


def sample_design() -> Design:
    design = empty_design()
    design.add_node(users("u1", rps=120), at(0, 0))
    design.add_node(server("s1", workers=4, service_time_ms=50), at(200, -50))
    design.add_node(server("s2", workers=2, service_time_ms=25), at(200, 50))
    design.connect(edge("u1", "s1", id="e1"))
    design.connect(edge("u1", "s2", id="e2"))
    return design


def valid_data() -> dict:
    return {
        "id": str(uuid.uuid4()),
        "name": "loaded",
        "version": 3,
        "topology": {
            "nodes": [
                {"id": "u1", "kind": "users", "config": {"requests_per_second": 10}},
                {"id": "s1", "kind": "server", "config": {"workers": 4, "service_time_ms": 50}},
            ],
            "edges": [{"id": "e1", "source": "u1", "target": "s1"}],
        },
        "layout": {"u1": {"x": 0, "y": 0}, "s1": {"x": 200, "y": 0}},
    }


class TestSerialization:
    def test_dump_is_json_serializable(self):
        json.dumps(sample_design().model_dump(mode="json"))

    def test_dump_includes_kind_and_config(self):
        first = sample_design().model_dump(mode="json")["topology"]["nodes"][0]
        assert first == {
            "id": "u1",
            "kind": "users",
            "config": {"label": "Users", "requests_per_second": 120},
        }

    def test_round_trip_through_json(self):
        original = sample_design()
        text = json.dumps(original.model_dump(mode="json"))
        loaded = Design.model_validate(json.loads(text))
        assert loaded == original

    def test_round_trip_with_model_dump_json(self):
        original = sample_design()
        assert Design.model_validate_json(original.model_dump_json()) == original

    def test_valid_data_loads(self):
        design = Design.model_validate(valid_data())
        assert design.version == 3
        assert design.node("s1").config.workers == 4
        assert design.position("s1") == Position(x=200, y=0)

    def test_loaded_design_is_editable(self):
        design = Design.model_validate(valid_data())
        design.add_node(server("s2"))
        design.connect(edge("u1", "s2"))
        assert len(design.edges) == 2

    def test_loaded_design_computes_metrics(self):
        assert utilization(Design.model_validate(valid_data())) == {"s1": 0.125}


class TestLoadingEnforcesTheSameRules:
    """Loading JSON must not be a back door around the rules that editor actions enforce."""

    def test_edge_into_users_is_rejected(self):
        data = valid_data()
        data["topology"]["edges"] = [{"id": "e1", "source": "s1", "target": "u1"}]
        with pytest.raises(DomainError) as err:
            Design.model_validate(data)
        assert err.value.code == "edge_into_users"

    def test_edge_to_unknown_node_is_rejected(self):
        data = valid_data()
        data["topology"]["edges"] = [{"id": "e1", "source": "u1", "target": "ghost"}]
        with pytest.raises(DomainError) as err:
            Design.model_validate(data)
        assert err.value.code == "unknown_node"

    def test_duplicate_node_ids_are_rejected(self):
        data = valid_data()
        data["topology"]["nodes"].append(
            {"id": "u1", "kind": "users", "config": {"requests_per_second": 5}}
        )
        with pytest.raises(DomainError) as err:
            Design.model_validate(data)
        assert err.value.code == "duplicate_node_id"

    def test_duplicate_edge_is_rejected(self):
        data = valid_data()
        data["topology"]["edges"].append({"id": "e2", "source": "u1", "target": "s1"})
        with pytest.raises(DomainError) as err:
            Design.model_validate(data)
        assert err.value.code == "duplicate_edge"

    def test_self_loop_is_rejected(self):
        data = valid_data()
        data["topology"]["edges"] = [{"id": "e1", "source": "s1", "target": "s1"}]
        with pytest.raises(DomainError) as err:
            Design.model_validate(data)
        assert err.value.code == "self_loop"

    def test_position_for_unknown_node_is_rejected(self):
        data = valid_data()
        data["layout"]["ghost"] = {"x": 1, "y": 1}
        with pytest.raises(DomainError) as err:
            Design.model_validate(data)
        assert err.value.code == "layout_unknown_node"

    def test_creating_a_design_directly_is_checked_too(self):
        bad = Topology(nodes=(users("u1"),), edges=(edge("u1", "u1"),))
        with pytest.raises(DomainError) as err:
            Design(id=uuid.uuid4(), name="x", topology=bad)
        assert err.value.code == "self_loop"


class TestLoadingRejectsBadShapes:
    """Shape problems are Pydantic's job and raise ValidationError, not DomainError."""

    def test_invalid_rps(self):
        data = valid_data()
        data["topology"]["nodes"][0]["config"]["requests_per_second"] = -5
        with pytest.raises(ValidationError):
            Design.model_validate(data)

    def test_unknown_node_kind(self):
        data = valid_data()
        data["topology"]["nodes"].append({"id": "x1", "kind": "spaceship", "config": {}})
        with pytest.raises(ValidationError):
            Design.model_validate(data)

    def test_wrong_config_for_kind(self):
        data = valid_data()
        data["topology"]["nodes"][1]["config"] = {"requests_per_second": 10}
        with pytest.raises(ValidationError):
            Design.model_validate(data)

    def test_missing_edge_field(self):
        data = valid_data()
        data["topology"]["edges"] = [{"id": "e1", "source": "u1"}]
        with pytest.raises(ValidationError):
            Design.model_validate(data)

    def test_unknown_top_level_field(self):
        data = valid_data()
        data["colour"] = "blue"
        with pytest.raises(ValidationError):
            Design.model_validate(data)

    def test_version_zero(self):
        data = valid_data()
        data["version"] = 0
        with pytest.raises(ValidationError):
            Design.model_validate(data)
