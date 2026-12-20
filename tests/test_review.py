import copy

import httpx

from server.app import create_app
from server.comparison import differences
from server import upstream
from test_service import CONFIG, REQUEST, service


def stage(client, monkeypatch, cloud):
    async def fake(record, network):
        return copy.deepcopy(cloud)
    monkeypatch.setattr("server.app.replay", fake)
    request_id = client.get("/api/requests").json()[0]["id"]
    response = client.post(f"/api/requests/{request_id}/replay", json={})
    response.raise_for_status()
    return response.json()["review"]


def accept(client, review, default="local", choices=None):
    return client.post("/api/replay-review", json={"reviewId": review["id"], "revision": review["revision"],
                                                "defaultChoice": default, "choices": choices or []})


def test_replay_diff_is_temporary_and_not_persisted(service, monkeypatch, tmp_path):
    app, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    cloud["dynamic_configs"]["202"]["value"]["nested"]["enabled"] = True
    cloud["layer_configs"]["303"] = {"value": {"memories": True}}
    cloud["time"] = 12346
    review = stage(client, monkeypatch, cloud)
    assert review["summary"] == {"added": 1, "removed": 0, "changed": 2}
    gate = next(row for row in review["items"] if row["id"] == "101")
    assert gate["changes"][0]["path"] == ["value"]
    assert gate["localDocument"]["value"] is False
    assert gate["cloudDocument"]["value"] is True
    assert gate["descriptions"]['["value"]']
    assert client.post("/v1/initialize", json=REQUEST).json()["feature_gates"]["101"]["value"] is False
    second = create_app(tmp_path)
    assert second.state.store.get("pendingReplay") is None
    second.state.store.db.close()
    accept(client, review).raise_for_status()
    assert app.state.store.get("config") == CONFIG


def test_leaving_review_discards_pending_diff(service, monkeypatch):
    _, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    review = stage(client, monkeypatch, cloud)
    client.request("DELETE", "/api/replay-review").raise_for_status()
    assert accept(client, review, "cloud").status_code == 409


def test_discarding_outdated_review_keeps_current_diff(service, monkeypatch):
    _, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    review = stage(client, monkeypatch, cloud)
    client.request("DELETE", "/api/replay-review?reviewId=outdated").raise_for_status()
    accept(client, review, "cloud").raise_for_status()


def test_mixed_choices_preserve_local_overrides_and_apply_cloud_values(service, monkeypatch):
    app, client, _ = service
    for section, rule_id, path, value in [("feature_gates", "101", [], True), ("dynamic_configs", "202", ["ratio"], 0.75)]:
        client.put("/api/overrides", json={"section": section, "id": rule_id, "path": path, "value": value}).raise_for_status()
    cloud = copy.deepcopy(CONFIG)
    cloud["dynamic_configs"]["202"]["value"] = {"ratio": "automatic", "new": True}
    cloud["time"] = 12350
    review = stage(client, monkeypatch, cloud)
    accept(client, review, choices=[{"section": "dynamic_configs", "id": "202", "choice": "cloud"}]).raise_for_status()
    result = client.get("/api/config").json()
    assert result["feature_gates"]["101"]["value"] is True
    assert result["dynamic_configs"]["202"]["value"] == cloud["dynamic_configs"]["202"]["value"]
    assert [(row["section"], row["id"]) for row in app.state.store.overrides()] == [("feature_gates", "101")]


def test_cloud_choice_applies_additions_deletions_and_clears_overrides(service, monkeypatch):
    app, client, _ = service
    client.put("/api/overrides", json={"section": "feature_gates", "id": "101", "path": [], "value": True}).raise_for_status()
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"] = {}
    cloud["dynamic_configs"] = {}
    cloud["layer_configs"]["303"] = {"value": {"memories": True}}
    review = stage(client, monkeypatch, cloud)
    assert review["summary"] == {"added": 1, "removed": 2, "changed": 0}
    accept(client, review, "cloud").raise_for_status()
    assert app.state.store.get("config") == cloud
    assert app.state.store.overrides() == []


def test_stale_and_invalid_reviews_are_rejected(service, monkeypatch):
    app, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    review = stage(client, monkeypatch, cloud)
    client.put("/api/overrides", json={"section": "dynamic_configs", "id": "202", "path": ["ratio"], "value": 0.75}).raise_for_status()
    assert accept(client, review, "cloud").status_code == 409
    review = stage(client, monkeypatch, cloud)
    assert accept(client, review, choices=[{"section": "feature_gates", "id": "unknown", "choice": "cloud"}]).status_code == 400
    choice = {"section": "feature_gates", "id": "101", "choice": "cloud"}
    assert accept(client, review, choices=[choice, choice]).status_code == 400
    replacement = stage(client, monkeypatch, cloud)
    assert accept(client, review).status_code == 409
    accept(client, replacement).raise_for_status()
    assert accept(client, replacement).status_code == 409


def test_name_format_changes_require_one_source(service, monkeypatch):
    _, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["hash_used"] = "none"
    cloud["feature_gates"] = {"named": {"value": True}}
    review = stage(client, monkeypatch, cloud)
    assert review["requiresFullChoice"] is True
    assert accept(client, review, choices=[{"section": "feature_gates", "id": "named", "choice": "cloud"}]).status_code == 400
    accept(client, review, "cloud").raise_for_status()
    assert client.get("/api/config").json()["hash_used"] == "none"


def test_time_only_update_can_be_applied_without_content_changes(service, monkeypatch):
    app, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["time"] += 1
    review = stage(client, monkeypatch, cloud)
    assert review["items"] == []
    accept(client, review, "cloud").raise_for_status()
    assert app.state.store.get("config")["time"] == cloud["time"]


def test_failed_replay_keeps_previous_review(service, monkeypatch):
    app, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    review = stage(client, monkeypatch, cloud)
    async def failed(record, network):
        raise ValueError("temporary upstream failure")
    monkeypatch.setattr("server.app.replay", failed)
    assert client.post(f"/api/requests/{review['requestId']}/replay", json={}).status_code == 502
    assert accept(client, review).status_code == 200
    assert app.state.store.get("config") == CONFIG


def test_json_editor_validates_saves_and_restores(service):
    _, client, _ = service
    endpoint = "/api/rules/dynamic_configs/202/json"
    current = client.get(endpoint).json()
    assert current["descriptions"]['["value","ratio"]'] == "此字段的具体作用尚未解析。"
    document = copy.deepcopy(current["document"])
    document["value"]["nested"]["enabled"] = True
    saved = client.put(endpoint, json={"document": document, "revision": current["revision"]})
    saved.raise_for_status()
    assert client.post("/v1/initialize", json=REQUEST).json()["dynamic_configs"]["202"]["value"]["nested"]["enabled"] is True
    assert client.put(endpoint, json={"document": document, "revision": current["revision"]}).status_code == 409
    current = saved.json()
    invalid = copy.deepcopy(current["document"])
    invalid["rule_id"] = "changed"
    assert client.put(endpoint, json={"document": invalid, "revision": current["revision"]}).status_code == 400
    invalid = copy.deepcopy(current["document"])
    invalid["value"]["ratio"] = True
    assert client.put(endpoint, json={"document": invalid, "revision": current["revision"]}).status_code == 400
    restored = client.request("DELETE", endpoint, json={"revision": current["revision"]})
    restored.raise_for_status()
    assert restored.json()["document"]["value"]["nested"]["enabled"] is False
    assert client.get("/api/rules/unknown/202/json").status_code == 404


def test_client_catalog_descriptions_reach_editor_and_replay_diff(service, monkeypatch):
    app, client, _ = service
    config = copy.deepcopy(CONFIG)
    config["layer_configs"]["3902942138"] = {"name": "3902942138", "value": {
        "memories": True, "codex_dream_memory": True, "feature_overrides": {"write_stdin_approval": False}}}
    app.state.store.set("config", config)
    editor = client.get("/api/rules/layer_configs/3902942138/json")
    editor.raise_for_status()
    descriptions = editor.json()["descriptions"]
    assert "显式分配" in descriptions['["value","memories"]']
    assert "标准输入写入审批" in descriptions['["value","feature_overrides","write_stdin_approval"]']
    cloud = copy.deepcopy(config)
    cloud["layer_configs"]["3902942138"]["value"]["memories"] = False
    review = stage(client, monkeypatch, cloud)
    row = next(item for item in review["items"] if item["id"] == "3902942138")
    assert row["name"] == "codex_feature_overrides_exp_layer"
    assert row["descriptions"]['["value","memories"]'] == descriptions['["value","memories"]']
    assert row["changes"][0]["path"] == ["value", "memories"]


def test_github_token_is_masked_preserved_cleared_and_sent_only_to_github(service, monkeypatch):
    app, client, _ = service
    assert client.get("/api/settings").json()["githubRepo"] == "577fkj/ChatGPT-Cloud-Control"
    response = client.put("/api/settings", json={"githubToken": "test-private-token"})
    response.raise_for_status()
    assert response.json()["githubTokenSet"] is True
    assert "test-private-token" not in response.text
    assert "githubToken" not in client.get("/api/settings").json()
    client.put("/api/settings", json={"proxy": "http://127.0.0.1:7890"}).raise_for_status()
    assert app.state.store.get("network")["githubToken"] == "test-private-token"
    seen = []
    actual_client = httpx.AsyncClient
    def handler(request):
        seen.append(request)
        if request.url.host == "api.github.com" and request.url.path.endswith("/versions"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"schemaVersion": 1, "version": "token-test", "rules": []}
                              if request.url.host == "api.github.com" else CONFIG)
    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    client.post("/api/rules/check-update", json={}).raise_for_status()
    request = next(row for row in seen if row.url.path.endswith("/catalog.json"))
    assert request.url.host == "api.github.com"
    assert request.url.path == "/repos/577fkj/ChatGPT-Cloud-Control/contents/rules/catalog.json"
    assert request.headers["authorization"] == "Bearer test-private-token"
    assert all(row.headers["authorization"] == "Bearer test-private-token"
               for row in seen if row.url.host == "api.github.com")
    request_id = client.get("/api/requests").json()[0]["id"]
    client.post(f"/api/requests/{request_id}/replay", json={}).raise_for_status()
    assert seen[-1].url.host == "ab.chatgpt.com"
    assert "authorization" not in seen[-1].headers
    client.put("/api/settings", json={"clearGitHubToken": True}).raise_for_status()
    assert app.state.store.get("network")["githubToken"] == ""
    assert client.get("/api/settings").json()["githubTokenSet"] is False


def test_nested_array_type_differences_are_visible():
    assert differences({"items": [True]}, {"items": [1]})[0]["path"] == ["items", "0"]
