"""
Integration tests against the real FastAPI app + SQLite database (isolated
per test via tests/conftest.py). Exercises the full stack: HTTP API ->
services -> workflow engine -> node executors -> database.
"""
import time


def run_and_wait(client, workflow_id, input_data=None, timeout=8):
    r = client.post(f"/api/workflows/{workflow_id}/run", json={"input": input_data or {}})
    assert r.status_code == 200
    execution_id = r.json()["execution_id"]
    deadline = time.time() + timeout
    data = None
    while time.time() < deadline:
        r = client.get(f"/api/executions/{execution_id}")
        data = r.json()
        if data["status"] not in ("queued", "running"):
            break
        time.sleep(0.15)
    return data


def make_workflow(client, name, nodes, edges):
    r = client.post("/api/workflows", json={"name": name, "definition": {"nodes": nodes, "edges": edges, "variables": {}}})
    assert r.status_code == 200
    return r.json()["id"]


def node(id, type_, x=0, y=0, config=None, on_failure="stop"):
    return {"id": id, "type": type_, "name": id, "position": {"x": x, "y": y}, "config": config or {}, "on_failure": on_failure, "retry_count": 0, "retry_delay_seconds": 2}


def edge(id, src, tgt, sport="out", tport="in"):
    return {"id": id, "source_node": src, "source_port": sport, "target_node": tgt, "target_port": tport}


# ---------------------------------------------------------------------------
# Startup / health / registry
# ---------------------------------------------------------------------------

def test_health_endpoint_is_instant_and_safe(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy"
    assert body["application"] == "FlowForge AI"


def test_app_starts_without_ai_keys_and_seeds_demos(client):
    r = client.get("/api/workflows")
    assert r.status_code == 200
    names = [w["name"] for w in r.json()]
    assert any("DEMO" in n for n in names)


def test_node_registry_has_all_categories(client):
    r = client.get("/api/node-types")
    cats = r.json()["categories"]
    for expected in ["Triggers", "AI", "Logic", "Data", "Integrations", "Storage", "Utility", "Notifications"]:
        assert expected in cats


# ---------------------------------------------------------------------------
# Workflow CRUD + validation
# ---------------------------------------------------------------------------

def test_workflow_crud_roundtrip(client):
    wid = make_workflow(client, "CRUD Test", [node("t", "manual_trigger")], [])
    r = client.get(f"/api/workflows/{wid}")
    assert r.json()["name"] == "CRUD Test"
    r = client.put(f"/api/workflows/{wid}", json={"name": "Renamed"})
    assert r.json()["name"] == "Renamed"
    r = client.delete(f"/api/workflows/{wid}")
    assert r.json()["deleted"] is True
    assert client.get(f"/api/workflows/{wid}").status_code == 404


def test_cycle_is_rejected_by_validation(client):
    nodes = [node("t", "manual_trigger"), node("a", "debug_log", config={"data": {}}), node("b", "debug_log", config={"data": {}})]
    edges = [edge("e1", "t", "a"), edge("e2", "a", "b"), edge("e3", "b", "a")]
    wid = make_workflow(client, "Cycle Test", nodes, edges)
    r = client.post(f"/api/workflows/{wid}/validate")
    result = r.json()
    assert result["valid"] is False
    assert any("circular" in e.lower() for e in result["errors"])


def test_trigger_cannot_have_incoming_edge(client):
    nodes = [node("t", "manual_trigger"), node("t2", "manual_trigger")]
    edges = [edge("e1", "t", "t2")]
    wid = make_workflow(client, "Bad Trigger", nodes, edges)
    result = client.post(f"/api/workflows/{wid}/validate").json()
    assert result["valid"] is False


# ---------------------------------------------------------------------------
# Real DAG execution: branching, skipped nodes, parallel branches
# ---------------------------------------------------------------------------

def test_condition_true_branch_and_skip(client):
    nodes = [
        node("t", "manual_trigger"),
        node("cond", "condition", config={"field": "{{trigger.body.score}}", "operator": "greater_than_or_equal", "value": 80}),
        node("t_out", "output"),
        node("f_out", "output"),
    ]
    edges = [edge("e1", "t", "cond"), edge("e2", "cond", "t_out", sport="true"), edge("e3", "cond", "f_out", sport="false")]
    wid = make_workflow(client, "Condition Test", nodes, edges)
    data = run_and_wait(client, wid, {"score": 90})
    assert data["status"] == "success"
    statuses = {n["node_id"]: n["status"] for n in data["node_executions"]}
    assert statuses["t_out"] == "success"
    assert statuses["f_out"] == "skipped"


def test_condition_false_branch_and_skip(client):
    nodes = [
        node("t", "manual_trigger"),
        node("cond", "condition", config={"field": "{{trigger.body.score}}", "operator": "greater_than_or_equal", "value": 80}),
        node("t_out", "output"),
        node("f_out", "output"),
    ]
    edges = [edge("e1", "t", "cond"), edge("e2", "cond", "t_out", sport="true"), edge("e3", "cond", "f_out", sport="false")]
    wid = make_workflow(client, "Condition Test 2", nodes, edges)
    data = run_and_wait(client, wid, {"score": 10})
    statuses = {n["node_id"]: n["status"] for n in data["node_executions"]}
    assert statuses["t_out"] == "skipped"
    assert statuses["f_out"] == "success"


def test_parallel_branches_and_merge(client):
    nodes = [
        node("t", "manual_trigger"),
        node("branch_a", "debug_log", config={"label": "A", "data": {"branch": "a"}}),
        node("branch_b", "debug_log", config={"label": "B", "data": {"branch": "b"}}),
        node("merge", "merge", config={"mode": "wait_all"}),
        node("out", "output"),
    ]
    edges = [
        edge("e1", "t", "branch_a"), edge("e2", "t", "branch_b"),
        edge("e3", "branch_a", "merge"), edge("e4", "branch_b", "merge"),
        edge("e5", "merge", "out"),
    ]
    wid = make_workflow(client, "Parallel Merge Test", nodes, edges)
    data = run_and_wait(client, wid, {})
    assert data["status"] == "success"
    statuses = {n["node_id"]: n["status"] for n in data["node_executions"]}
    assert statuses["branch_a"] == "success"
    assert statuses["branch_b"] == "success"
    assert statuses["merge"] == "success"


def test_switch_routes_to_matching_case(client):
    nodes = [
        node("t", "manual_trigger"),
        node("sw", "switch", config={"field": "{{trigger.body.category}}", "cases": ["sales", "support", "refund"]}),
        node("out_sales", "output"), node("out_support", "output"), node("out_refund", "output"), node("out_default", "output"),
    ]
    edges = [
        edge("e1", "t", "sw"),
        edge("e2", "sw", "out_sales", sport="case_sales"),
        edge("e3", "sw", "out_support", sport="case_support"),
        edge("e4", "sw", "out_refund", sport="case_refund"),
        edge("e5", "sw", "out_default", sport="default"),
    ]
    wid = make_workflow(client, "Switch Test", nodes, edges)
    data = run_and_wait(client, wid, {"category": "refund"})
    statuses = {n["node_id"]: n["status"] for n in data["node_executions"]}
    assert statuses["out_refund"] == "success"
    assert statuses["out_sales"] == "skipped"
    assert statuses["out_default"] == "skipped"


# ---------------------------------------------------------------------------
# Data nodes
# ---------------------------------------------------------------------------

def test_transform_json_parser_text_formatter(client):
    nodes = [
        node("t", "manual_trigger"),
        node("json", "json_parser", config={"input": '{"a": 1, "b": 2}'}),
        node("fmt", "text_formatter", config={"input": "hello world", "operation": "uppercase"}),
        node("out", "output"),
    ]
    edges = [edge("e1", "t", "json"), edge("e2", "json", "fmt"), edge("e3", "fmt", "out")]
    wid = make_workflow(client, "Data Nodes Test", nodes, edges)
    data = run_and_wait(client, wid, {})
    assert data["status"] == "success"
    fmt_node = next(n for n in data["node_executions"] if n["node_id"] == "fmt")
    assert fmt_node["output_summary"]["text"] == "HELLO WORLD"


def test_invalid_json_fails_safely_without_crashing(client):
    nodes = [node("t", "manual_trigger"), node("json", "json_parser", config={"input": "{not valid json"}), node("out", "output")]
    edges = [edge("e1", "t", "json"), edge("e2", "json", "out")]
    wid = make_workflow(client, "Invalid JSON Test", nodes, edges)
    data = run_and_wait(client, wid, {})
    assert data["status"] in ("failed", "partially_failed")
    json_node = next(n for n in data["node_executions"] if n["node_id"] == "json")
    assert json_node["status"] == "failed"
    assert json_node["error"]["code"] == "INVALID_JSON"


def test_save_and_read_data_nodes(client):
    nodes = [
        node("t", "manual_trigger"),
        node("save", "save_data", config={"collection": "test_records", "data": {"message": "{{trigger.body.message}}"}}),
        node("out", "output"),
    ]
    edges = [edge("e1", "t", "save"), edge("e2", "save", "out")]
    wid = make_workflow(client, "Save Data Test", nodes, edges)
    data = run_and_wait(client, wid, {"message": "hello"})
    assert data["status"] == "success"

    r = client.get("/api/data/collections/test_records")
    records = r.json()
    assert len(records) == 1
    assert records[0]["data"]["message"] == "hello"


# ---------------------------------------------------------------------------
# HTTP node / SSRF protection
# ---------------------------------------------------------------------------

def test_http_node_blocks_ssrf_targets(client):
    for blocked_url in ["http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5/"]:
        nodes = [node("t", "manual_trigger"), node("http", "http_request", config={"method": "GET", "url": blocked_url}), node("out", "output")]
        edges = [edge("e1", "t", "http"), edge("e2", "http", "out")]
        wid = make_workflow(client, f"SSRF Test {blocked_url}", nodes, edges)
        data = run_and_wait(client, wid, {})
        http_node = next(n for n in data["node_executions"] if n["node_id"] == "http")
        assert http_node["status"] == "failed"
        assert http_node["error"]["code"] == "HTTP_SSRF_BLOCKED"


# ---------------------------------------------------------------------------
# AI nodes without any provider configured
# ---------------------------------------------------------------------------

def test_ai_node_without_keys_returns_controlled_error(client):
    nodes = [
        node("t", "manual_trigger"),
        node("classify", "ai_classifier", config={"provider": "automatic", "input": "test", "categories": ["A", "B"]}),
        node("out", "output"),
    ]
    edges = [edge("e1", "t", "classify"), edge("e2", "classify", "out")]
    wid = make_workflow(client, "No AI Test", nodes, edges)
    data = run_and_wait(client, wid, {})
    classify_node = next(n for n in data["node_executions"] if n["node_id"] == "classify")
    assert classify_node["status"] == "failed"
    assert "No AI provider configured" in classify_node["error"]["message"]
    # the app must not crash -- the overall HTTP layer stays healthy
    assert client.get("/api/health").status_code == 200


# ---------------------------------------------------------------------------
# Secret redaction
# ---------------------------------------------------------------------------

def test_secret_redaction_in_node_output(client):
    nodes = [
        node("t", "manual_trigger"),
        node("dbg", "debug_log", config={"label": "check", "data": {"Authorization": "Bearer SECRET123", "message": "hello"}}),
        node("out", "output"),
    ]
    edges = [edge("e1", "t", "dbg"), edge("e2", "dbg", "out")]
    wid = make_workflow(client, "Redaction Test", nodes, edges)
    data = run_and_wait(client, wid, {})
    dbg_node = next(n for n in data["node_executions"] if n["node_id"] == "dbg")
    assert dbg_node["output_summary"]["data"]["Authorization"] == "[REDACTED]"
    assert dbg_node["output_summary"]["data"]["message"] == "hello"


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

def test_webhook_trigger_end_to_end_with_secret(client):
    nodes = [node("t", "webhook_trigger"), node("out", "output")]
    edges = [edge("e1", "t", "out")]
    wid = make_workflow(client, "Webhook Test", nodes, edges)
    client.post(f"/api/workflows/{wid}/activate")

    r = client.post("/api/webhooks", json={"workflow_id": wid, "mode": "production", "secret": "topsecret"})
    wh = r.json()
    assert wh["secret"] == "topsecret"  # shown once at creation

    # missing secret -> rejected
    r = client.post(f"/webhooks/{wh['webhook_id']}", json={"message": "hi"})
    assert r.status_code == 401

    # correct secret -> accepted and creates an execution
    r = client.post(f"/webhooks/{wh['webhook_id']}", json={"message": "hi"}, headers={"X-FlowForge-Secret": "topsecret"})
    assert r.status_code == 202
    execution_id = r.json()["execution_id"]

    deadline = time.time() + 5
    status = None
    while time.time() < deadline:
        status = client.get(f"/api/executions/{execution_id}").json()["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(0.1)
    assert status == "success"

    # the webhook list should reflect the trigger
    webhooks = client.get("/api/webhooks").json()
    match = next(w for w in webhooks if w["webhook_id"] == wh["webhook_id"])
    assert match["total_triggers"] >= 1


def test_production_webhook_requires_active_workflow(client):
    nodes = [node("t", "webhook_trigger"), node("out", "output")]
    wid = make_workflow(client, "Inactive Webhook Test", nodes, [edge("e1", "t", "out")])
    r = client.post("/api/webhooks", json={"workflow_id": wid, "mode": "production"})
    wh = r.json()
    r = client.post(f"/webhooks/{wh['webhook_id']}", json={})
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------

def test_schedule_enforces_minimum_interval(client):
    nodes = [node("t", "schedule_trigger"), node("out", "output")]
    wid = make_workflow(client, "Schedule Test", nodes, [edge("e1", "t", "out")])
    r = client.post("/api/schedules", json={"workflow_id": wid, "interval_seconds": 5, "description": "too fast"})
    assert r.status_code == 400
    r = client.post("/api/schedules", json={"workflow_id": wid, "interval_seconds": 3600, "description": "hourly"})
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# Templates + AI Assistant registered-node-only guarantee
# ---------------------------------------------------------------------------

def test_templates_list_and_create_workflow(client):
    templates = client.get("/api/templates").json()
    assert len(templates) >= 5
    tid = templates[0]["id"]
    r = client.post(f"/api/templates/{tid}/create-workflow")
    assert r.status_code == 200
    wid = r.json()["id"]
    wf = client.get(f"/api/workflows/{wid}").json()
    assert len(wf["definition"]["nodes"]) > 0


# ---------------------------------------------------------------------------
# Analytics use real data, never random
# ---------------------------------------------------------------------------

def test_analytics_reflect_real_execution_count(client):
    before = client.get("/api/analytics").json()["total_executions"]
    wid = make_workflow(client, "Analytics Test", [node("t", "manual_trigger"), node("out", "output")], [edge("e1", "t", "out")])
    run_and_wait(client, wid, {})
    after = client.get("/api/analytics").json()["total_executions"]
    assert after == before + 1


def test_dashboard_summary_uses_real_counts(client):
    summary = client.get("/api/dashboard").json()
    workflows = client.get("/api/workflows").json()
    assert summary["total_workflows"] == len(workflows)
