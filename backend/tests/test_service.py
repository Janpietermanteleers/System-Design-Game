"""Tests for the service and both repositories. No HTTP involved."""

import threading
import uuid

import pytest

from src.domain import (
    DomainError,
    Edge,
    Position,
    ServerConfig,
    ServerNode,
    Topology,
    UsersConfig,
    UsersNode,
)
from src.repository import (
    DesignNotFound,
    InMemoryDesignRepository,
    JsonFileDesignRepository,
    VersionConflict,
)
from src.service import COMPONENT_TYPES, DesignService, analyse

# =============================================================================
# Helpers
# =============================================================================


def users(id: str, rps: float = 10) -> UsersNode:
    return UsersNode(id=id, config=UsersConfig(requests_per_second=rps))


def server(id: str, workers: int = 4, service_time_ms: float = 50) -> ServerNode:
    return ServerNode(id=id, config=ServerConfig(workers=workers, service_time_ms=service_time_ms))


def edge(source: str, target: str) -> Edge:
    return Edge(id=f"{source}->{target}", source=source, target=target)


def small_topology(rps: float = 40) -> Topology:
    return Topology(nodes=(users("u1", rps=rps), server("s1")), edges=(edge("u1", "s1"),))


@pytest.fixture(params=["memory", "json"])
def repository(request, tmp_path):
    """Every repository test runs against both implementations."""
    if request.param == "memory":
        return InMemoryDesignRepository()
    return JsonFileDesignRepository(tmp_path / "designs")


@pytest.fixture
def service(repository):
    return DesignService(repository)


# =============================================================================
# Repositories
# =============================================================================


class TestRepository:
    def test_get_unknown_raises_not_found(self, repository):
        with pytest.raises(DesignNotFound):
            repository.get(uuid.uuid4())

    def test_stored_design_is_a_copy(self, service, repository):
        design = service.create("demo")
        loaded = repository.get(design.id)
        loaded.add_node(users("u1"))  # changing the loaded copy...
        assert repository.get(design.id).nodes == ()  # ...doesn't change what's stored

    def test_replace_with_stale_version_is_rejected(self, service, repository):
        design = service.create("demo")
        with pytest.raises(VersionConflict) as err:
            repository.replace(design, expected_version=7)
        assert err.value.current == 1

    def test_replace_unknown_raises_not_found(self, service, repository):
        design = service.create("demo")
        other = design.model_copy(update={"id": uuid.uuid4()})
        with pytest.raises(DesignNotFound):
            repository.replace(other, expected_version=1)

    def test_adding_the_same_id_twice_is_rejected(self, service, repository):
        design = service.create("demo")
        with pytest.raises(ValueError):
            repository.add(design)


class TestJsonFileRepository:
    def test_designs_survive_a_new_repository_instance(self, tmp_path):
        folder = tmp_path / "designs"
        first = DesignService(JsonFileDesignRepository(folder))
        design = first.create("persisted")
        first.save(
            design.id,
            expected_version=1,
            name="persisted",
            topology=small_topology(),
            layout={"u1": Position(x=1, y=2)},
        )
        reopened = DesignService(JsonFileDesignRepository(folder))
        loaded = reopened.get(design.id)
        assert loaded.version == 2
        assert loaded.position("u1") == Position(x=1, y=2)

    def test_leaves_no_temp_files_behind(self, tmp_path):
        folder = tmp_path / "designs"
        service = DesignService(JsonFileDesignRepository(folder))
        design = service.create("x")
        service.save(design.id, expected_version=1, name="x", topology=small_topology(), layout={})
        assert sorted(p.suffix for p in folder.iterdir()) == [".json"]


# =============================================================================
# Service
# =============================================================================


class TestCreateAndRead:
    def test_create_starts_empty_at_version_1(self, service):
        design = service.create("demo")
        assert design.version == 1
        assert design.name == "demo"
        assert design.nodes == ()

    def test_create_gives_unique_ids(self, service):
        assert service.create("a").id != service.create("b").id

    def test_created_design_can_be_read_back(self, service):
        design = service.create("demo")
        assert service.get(design.id) == design

    def test_get_unknown_raises_not_found(self, service):
        with pytest.raises(DesignNotFound):
            service.get(uuid.uuid4())

    def test_list_is_sorted_by_name(self, service):
        for name in ["beta", "Alpha", "gamma"]:
            service.create(name)
        assert [d.name for d in service.list()] == ["Alpha", "beta", "gamma"]

    def test_list_of_empty_service(self, service):
        assert service.list() == []


class TestSave:
    def test_save_with_current_version_increments_version(self, service):
        design = service.create("demo")
        saved = service.save(
            design.id, expected_version=1, name="demo", topology=small_topology(), layout={}
        )
        assert saved.version == 2
        assert service.get(design.id).version == 2

    def test_save_stores_topology_layout_and_name(self, service):
        design = service.create("demo")
        service.save(
            design.id,
            expected_version=1,
            name="renamed",
            topology=small_topology(),
            layout={"s1": Position(x=200, y=0)},
        )
        stored = service.get(design.id)
        assert stored.name == "renamed"
        assert [n.id for n in stored.nodes] == ["u1", "s1"]
        assert stored.position("s1") == Position(x=200, y=0)

    def test_consecutive_saves_keep_counting(self, service):
        design = service.create("demo")
        for version in (1, 2, 3):
            service.save(
                design.id, expected_version=version, name="demo", topology=Topology(), layout={}
            )
        assert service.get(design.id).version == 4

    def test_save_with_stale_version_raises_conflict(self, service):
        design = service.create("demo")
        service.save(design.id, expected_version=1, name="demo", topology=Topology(), layout={})
        with pytest.raises(VersionConflict) as err:
            service.save(design.id, expected_version=1, name="demo", topology=Topology(), layout={})
        assert (err.value.expected, err.value.current) == (1, 2)

    def test_conflict_does_not_change_stored_design(self, service):
        design = service.create("demo")
        service.save(
            design.id, expected_version=1, name="first", topology=small_topology(), layout={}
        )
        with pytest.raises(VersionConflict):
            service.save(
                design.id, expected_version=1, name="second", topology=Topology(), layout={}
            )
        assert service.get(design.id).name == "first"

    def test_save_with_invalid_topology_is_rejected_and_not_stored(self, service):
        design = service.create("demo")
        bad = Topology(nodes=(server("s1"),), edges=(edge("s1", "s1"),))
        with pytest.raises(DomainError) as err:
            service.save(design.id, expected_version=1, name="demo", topology=bad, layout={})
        assert err.value.code == "self_loop"
        assert service.get(design.id).version == 1

    def test_stale_version_is_reported_before_rule_errors(self, service):
        design = service.create("demo")
        service.save(design.id, expected_version=1, name="demo", topology=Topology(), layout={})
        bad = Topology(nodes=(server("s1"),), edges=(edge("s1", "s1"),))
        with pytest.raises(VersionConflict):
            service.save(design.id, expected_version=1, name="demo", topology=bad, layout={})

    def test_save_with_layout_for_unknown_node_is_rejected(self, service):
        design = service.create("demo")
        with pytest.raises(DomainError) as err:
            service.save(
                design.id,
                expected_version=1,
                name="demo",
                topology=Topology(),
                layout={"ghost": Position(x=0, y=0)},
            )
        assert err.value.code == "layout_unknown_node"

    def test_save_unknown_design_raises_not_found(self, service):
        with pytest.raises(DesignNotFound):
            service.save(uuid.uuid4(), expected_version=1, name="x", topology=Topology(), layout={})

    def test_only_one_of_two_simultaneous_saves_wins(self):
        service = DesignService(InMemoryDesignRepository())
        design = service.create("race")
        results: list[str] = []
        barrier = threading.Barrier(2)

        def attempt(name: str) -> None:
            barrier.wait()
            try:
                service.save(
                    design.id, expected_version=1, name=name, topology=Topology(), layout={}
                )
                results.append("saved")
            except VersionConflict:
                results.append("conflict")

        threads = [threading.Thread(target=attempt, args=(n,)) for n in ("a", "b")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(results) == ["conflict", "saved"]
        assert service.get(design.id).version == 2


class TestValidate:
    def test_valid_topology_returns_metrics(self, service):
        analysis = service.validate(small_topology(rps=40), {})
        metrics = analysis.servers["s1"]
        assert metrics.incoming_rps == 40
        assert metrics.capacity_rps == 80
        assert metrics.utilization == 0.5
        assert analysis.issues == []

    def test_returns_warnings(self, service):
        analysis = service.validate(Topology(nodes=(users("u1"),)), {})
        assert [i.code for i in analysis.issues] == ["users_not_connected"]

    def test_overload_shows_up_as_warning(self, service):
        analysis = service.validate(small_topology(rps=200), {})
        assert [i.code for i in analysis.issues] == ["server_overloaded"]
        assert analysis.servers["s1"].utilization == 2.5

    def test_broken_rule_raises(self, service):
        bad = Topology(nodes=(users("u1"), users("u2")), edges=(edge("u1", "u2"),))
        with pytest.raises(DomainError) as err:
            service.validate(bad, {})
        assert err.value.code == "edge_into_users"

    def test_validate_stores_nothing(self, service):
        service.validate(small_topology(), {})
        assert service.list() == []


class TestCatalog:
    def test_has_users_and_server(self, service):
        assert [t.kind for t in service.component_types()] == ["users", "server"]

    def test_default_configs_are_valid(self):
        by_kind = {t.kind: t for t in COMPONENT_TYPES}
        UsersConfig.model_validate(by_kind["users"].default_config)
        ServerConfig.model_validate(by_kind["server"].default_config)

    def test_schemas_describe_the_settings(self):
        by_kind = {t.kind: t for t in COMPONENT_TYPES}
        assert "requests_per_second" in by_kind["users"].config_schema["properties"]
        assert "workers" in by_kind["server"].config_schema["properties"]

    def test_analyse_empty_design(self, service):
        analysis = analyse(service.create("x"))
        assert analysis.issues == []
        assert analysis.servers == {}
