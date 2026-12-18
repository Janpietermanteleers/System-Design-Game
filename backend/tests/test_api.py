"""HTTP tests. They check status codes and response shapes; the rules are tested elsewhere."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from src.api import create_app
from src.repository import InMemoryDesignRepository
from src.service import DesignService


@pytest.fixture
def client():
    # A fresh app with an empty in-memory store for every test.
    app = create_app(DesignService(InMemoryDesignRepository()))
    with TestClient(app) as c:
        yield c


def create(client, name: str = "demo") -> dict:
    response = client.post("/api/designs", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["design"]


def topology(rps: float = 40, workers: int = 4) -> dict:
    return {
        "nodes": [
            {"id": "u1", "kind": "users", "config": {"requests_per_second": rps}},
            {
                "id": "s1",
                "kind": "server",
                "config": {"workers": workers, "service_time_ms": 50},
            },
        ],
        "edges": [{"id": "e1", "source": "u1", "target": "s1"}],
    }


def save(client, design_id: str, version: int, topo: dict | None = None, **extra):
    body = {
        "version": version,
        "name": extra.pop("name", "demo"),
        "topology": topo if topo is not None else topology(),
        "layout": extra.pop("layout", {"u1": {"x": 0, "y": 0}, "s1": {"x": 200, "y": 0}}),
    }
    return client.put(f"/api/designs/{design_id}", json=body)


# =============================================================================
# Meta and catalog
# =============================================================================


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_component_types_list_users_and_server(client):
    response = client.get("/api/component-types")
    assert response.status_code == 200
    kinds = [t["kind"] for t in response.json()]
    assert kinds == ["users", "server"]


def test_component_types_include_schema_and_defaults(client):
    server_type = client.get("/api/component-types").json()[1]
    assert "workers" in server_type["config_schema"]["properties"]
    assert server_type["default_config"]["workers"] == 4


def test_openapi_schema_is_available(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/designs/{design_id}" in paths


# =============================================================================
# Create, list, get
# =============================================================================


def test_create_returns_201_with_empty_design_and_analysis(client):
    response = client.post("/api/designs", json={"name": "demo"})
    assert response.status_code == 201
    body = response.json()
    assert body["design"]["version"] == 1
    assert body["design"]["topology"] == {"nodes": [], "edges": []}
    assert body["analysis"] == {"issues": [], "servers": {}}


def test_create_without_name_is_rejected(client):
    response = client.post("/api/designs", json={"name": ""})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["fields"][0]["field"] == "name"


def test_create_with_unknown_field_is_rejected(client):
    response = client.post("/api/designs", json={"name": "x", "id": str(uuid.uuid4())})
    assert response.status_code == 422


def test_list_returns_summaries(client):
    design = create(client, "demo")
    save(client, design["id"], 1)
    assert client.get("/api/designs").json() == [
        {"id": design["id"], "name": "demo", "version": 2, "node_count": 2}
    ]


def test_get_returns_design_with_analysis(client):
    design = create(client)
    save(client, design["id"], 1)
    body = client.get(f"/api/designs/{design['id']}").json()
    assert body["design"]["version"] == 2
    assert body["analysis"]["servers"]["s1"] == {
        "incoming_rps": 40.0,
        "capacity_rps": 80.0,
        "utilization": 0.5,
    }


def test_get_unknown_returns_404(client):
    response = client.get(f"/api/designs/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "design_not_found"


def test_get_with_malformed_id_returns_422(client):
    response = client.get("/api/designs/not-a-uuid")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


# =============================================================================
# Save
# =============================================================================


def test_save_returns_new_version(client):
    design = create(client)
    response = save(client, design["id"], 1)
    assert response.status_code == 200
    assert response.json()["design"]["version"] == 2


def test_save_returns_analysis_with_warnings(client):
    design = create(client)
    response = save(client, design["id"], 1, topology(rps=200))
    issues = response.json()["analysis"]["issues"]
    assert [i["code"] for i in issues] == ["server_overloaded"]
    assert issues[0]["node_id"] == "s1"


def test_save_with_stale_version_returns_409_with_current_version(client):
    design = create(client)
    save(client, design["id"], 1)
    response = save(client, design["id"], 1)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "version_conflict"
    assert error["current_version"] == 2


def test_save_unknown_design_returns_404(client):
    assert save(client, str(uuid.uuid4()), 1).status_code == 404


def test_save_with_broken_rule_returns_422_with_issue(client):
    design = create(client)
    topo = topology()
    topo["edges"] = [{"id": "e1", "source": "s1", "target": "u1"}]
    response = save(client, design["id"], 1, topo)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "edge_into_users"
    assert error["issues"][0]["edge_id"] == "e1"
    assert error["issues"][0]["severity"] == "error"


def test_rejected_save_does_not_change_the_design(client):
    design = create(client)
    topo = topology()
    topo["edges"] = [{"id": "e1", "source": "s1", "target": "s1"}]
    save(client, design["id"], 1, topo)
    assert client.get(f"/api/designs/{design['id']}").json()["design"]["version"] == 1


def test_save_with_invalid_field_returns_422_with_field_path(client):
    design = create(client)
    response = save(client, design["id"], 1, topology(workers=0))
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert any("workers" in f["field"] for f in error["fields"])


def test_save_with_unknown_kind_returns_422(client):
    design = create(client)
    topo = topology()
    topo["nodes"].append({"id": "x1", "kind": "spaceship", "config": {}})
    assert save(client, design["id"], 1, topo).status_code == 422


def test_save_with_layout_for_unknown_node_returns_422(client):
    design = create(client)
    response = save(client, design["id"], 1, layout={"ghost": {"x": 0, "y": 0}})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "layout_unknown_node"


def test_save_without_version_returns_422(client):
    design = create(client)
    response = client.put(
        f"/api/designs/{design['id']}", json={"name": "demo", "topology": topology()}
    )
    assert response.status_code == 422


@pytest.mark.parametrize("service_time_ms", [1e-320, 1e308])
def test_save_with_unusable_service_time_is_rejected_and_can_be_retried(client, service_time_ms):
    # 1e-320 makes capacity infinite; 1e308 makes utilization infinite. Neither can be
    # sent as JSON, so the save must be refused *before* anything is stored.
    design = create(client)
    topo = topology(rps=100_000)
    topo["nodes"][1]["config"]["service_time_ms"] = service_time_ms
    response = save(client, design["id"], 1, topo)
    assert response.status_code == 422
    assert client.get(f"/api/designs/{design['id']}").json()["design"]["version"] == 1
    # The client retries with the version it had: no 409, because nothing was stored.
    retry = save(client, design["id"], 1)
    assert retry.status_code == 200, retry.text
    assert retry.json()["design"]["version"] == 2


@pytest.mark.parametrize("token", ["Infinity", "-Infinity", "NaN"])
@pytest.mark.parametrize("field", ["service_time_ms", "requests_per_second", "x"])
def test_save_with_non_finite_number_in_raw_json_is_rejected(client, token, field):
    # json= can't send Infinity/NaN, so write the body by hand, like a careless client might.
    design = create(client)
    body = {
        "version": 1,
        "name": "demo",
        "topology": topology(),
        "layout": {"s1": {"x": 0, "y": 0}},
    }
    placeholder = "__NOT_A_NUMBER__"
    if field == "service_time_ms":
        body["topology"]["nodes"][1]["config"]["service_time_ms"] = placeholder
    elif field == "requests_per_second":
        body["topology"]["nodes"][0]["config"]["requests_per_second"] = placeholder
    else:
        body["layout"]["s1"]["x"] = placeholder
    text = json.dumps(body).replace(f'"{placeholder}"', token)
    response = client.put(
        f"/api/designs/{design['id']}",
        content=text,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422, response.text
    assert client.get(f"/api/designs/{design['id']}").json()["design"]["version"] == 1


@pytest.mark.parametrize(
    ("workers", "service_time_ms", "users_nodes"),
    [(1024, 0.001, 1), (1, 3_600_000, 50)],
    ids=["fastest", "slowest_under_heaviest_load"],
)
def test_extreme_but_valid_design_saves_and_loads(client, workers, service_time_ms, users_nodes):
    design = create(client)
    crowd = [
        {"id": f"u{i}", "kind": "users", "config": {"requests_per_second": 100_000}}
        for i in range(users_nodes)
    ]
    server = {
        "id": "s1",
        "kind": "server",
        "config": {"workers": workers, "service_time_ms": service_time_ms},
    }
    topo = {
        "nodes": [*crowd, server],
        "edges": [{"id": f"e{i}", "source": u["id"], "target": "s1"} for i, u in enumerate(crowd)],
    }
    saved = save(client, design["id"], 1, topo, layout={})
    assert saved.status_code == 200, saved.text
    loaded = client.get(f"/api/designs/{design['id']}")
    assert loaded.status_code == 200
    assert loaded.json() == saved.json()
    metrics = loaded.json()["analysis"]["servers"]["s1"]
    assert all(isinstance(v, float) for v in metrics.values()), metrics  # no nulls


def test_saved_design_round_trips(client):
    design = create(client)
    saved = save(client, design["id"], 1, name="renamed").json()["design"]
    loaded = client.get(f"/api/designs/{design['id']}").json()["design"]
    assert loaded == saved
    assert loaded["name"] == "renamed"


# =============================================================================
# Validate
# =============================================================================


def test_validate_returns_analysis_without_saving(client):
    response = client.post("/api/designs/validate", json={"topology": topology(rps=80)})
    assert response.status_code == 200
    assert response.json()["servers"]["s1"]["utilization"] == 1.0
    assert client.get("/api/designs").json() == []


def test_validate_returns_warnings(client):
    topo = {"nodes": [topology()["nodes"][0]], "edges": []}
    response = client.post("/api/designs/validate", json={"topology": topo})
    assert [i["code"] for i in response.json()["issues"]] == ["users_not_connected"]


def test_validate_with_broken_rule_returns_422(client):
    topo = topology()
    topo["edges"] = [{"id": "e1", "source": "u1", "target": "ghost"}]
    response = client.post("/api/designs/validate", json={"topology": topo})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_node"


def test_validate_is_not_mistaken_for_a_design_id(client):
    # GET on /designs/validate must not reach get_design with id="validate".
    response = client.get("/api/designs/validate")
    assert response.status_code in (405, 422)
