import httpx

from server import upstream
from test_service import service, REQUEST


def test_failed_replay_keeps_last_successful_config(service, monkeypatch):
    app, client, _ = service
    actual_client = httpx.AsyncClient
    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(lambda request: httpx.Response(503)), **kwargs)
    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    request_id = client.get("/api/requests").json()[0]["id"]
    response = client.post(f"/api/requests/{request_id}/replay", json={"proxy": "http://127.0.0.1:7890"})
    assert response.status_code == 502
    row = client.get("/api/requests").json()[0]
    assert row["hasResponse"] == 1
    assert row["error"]
    assert client.post("/v1/initialize", json=REQUEST).json()["feature_gates"]["101"]["value"] is False


def test_incompatible_override_is_ignored_after_cloud_update(service):
    app, client, _ = service
    client.put("/api/overrides", json={"section": "dynamic_configs", "id": "202", "path": ["ratio"], "value": 0.75}).raise_for_status()
    config = app.state.store.get("config")
    config["dynamic_configs"]["202"]["value"]["ratio"] = "automatic"
    app.state.store.set("config", config)
    assert client.post("/v1/initialize", json=REQUEST).json()["dynamic_configs"]["202"]["value"]["ratio"] == "automatic"


def test_client_with_newer_cache_receives_local_values(service):
    _, client, _ = service
    client.put("/api/overrides", json={"section": "feature_gates", "id": "101", "path": [], "value": True}).raise_for_status()
    response = client.post("/v1/initialize", json={**REQUEST, "sinceTime": 99999}).json()
    assert response["time"] >= 99999
    assert response["feature_gates"]["101"]["value"] is True
