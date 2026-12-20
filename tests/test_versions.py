import copy
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.store import Store
from server.versions import client_version, parse_version, select_profile, version_key
from test_review import accept
from test_service import CONFIG, REQUEST, service


def add_profile(client, **value):
    response = client.post("/api/version-configs", json={"name": "Version configuration", "config": CONFIG, **value})
    response.raise_for_status()
    return response.json()


def test_first_start_does_not_generate_default_config_and_restart_keeps_edits(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "capture.har").write_text("invalid HAR", encoding="utf-8")
    app = create_app(tmp_path / "data")
    assert app.state.store.get("config") is None
    assert app.state.store.get("versionConfigs", []) == []
    with TestClient(app) as client:
        app.state.store.set("config", CONFIG)
    second = create_app(tmp_path / "data")
    assert second.state.store.get("config") == CONFIG
    second.state.store.db.close()


def test_exact_version_overrides_inclusive_range_and_uses_nearest(service):
    _, client, _ = service
    ranged = copy.deepcopy(CONFIG)
    ranged["feature_gates"]["101"]["value"] = True
    range_profile = add_profile(client, minVersion="26.9", maxVersion="26.11", config=ranged)
    exact = add_profile(client, version="26.10.0")
    for version, profile, enabled in [
        ("26.9", range_profile, True), ("26.11", range_profile, True),
        ("26.10", exact, False), ("26.12", range_profile, True),
    ]:
        response = client.post("/v1/initialize", json={"user": {"appVersion": version}})
        response.raise_for_status()
        assert response.headers["X-AB-Config-Profile"] == profile["id"]
        assert response.headers["X-AB-Client-Version"] == version
        assert response.json()["feature_gates"]["101"]["value"] is enabled
    listing = client.get("/api/version-configs").json()
    assert listing["items"][0]["id"] == exact["id"]
    assert [row["version"] for row in listing["clients"]] == ["26.1212.5555", "26.12", "26.11", "26.10", "26.9"]
    disabled = client.put(f"/api/version-configs/{exact['id']}", json={**exact, "enabled": False})
    disabled.raise_for_status()
    assert client.post("/v1/initialize", json={"user": {"appVersion": "26.10"}}).headers["X-AB-Config-Profile"] == range_profile["id"]


def test_version_validation_and_revision_conflicts(service):
    _, client, _ = service
    exact = add_profile(client, version="26.10")
    invalid = [
        {"version": "26.10.0"}, {"version": "latest"}, {"version": "26", "minVersion": "25"},
        {"minVersion": "27", "maxVersion": "26"}, {"version": "30", "enabled": 1}, {},
    ]
    for value in invalid:
        assert client.post("/api/version-configs", json={"name": "Test", **value}).status_code == 400
    add_profile(client, version="26.10.0", enabled=False)
    add_profile(client, minVersion="27", maxVersion="29")
    assert client.post("/api/version-configs", json={"name": "Overlap", "minVersion": "29", "maxVersion": "30"}).status_code == 400
    saved = client.put(f"/api/version-configs/{exact['id']}", json={**exact, "name": "Updated"})
    saved.raise_for_status()
    assert client.put(f"/api/version-configs/{exact['id']}", json=exact).status_code == 409
    assert client.request("DELETE", f"/api/version-configs/{exact['id']}", json={"revision": exact["revision"]}).status_code == 409
    assert client.request("DELETE", f"/api/version-configs/{exact['id']}", json={"revision": saved.json()["revision"]}).status_code == 200


def test_patch_client_version_uses_patch_profile_then_major_profile(service):
    _, client, _ = service
    major_config = copy.deepcopy(CONFIG)
    major_config["feature_gates"]["101"]["value"] = True
    patch_config = copy.deepcopy(CONFIG)
    patch_config["feature_gates"]["101"]["value"] = False
    major = add_profile(client, version="26.12", config=major_config)
    patch = add_profile(client, version="26.12.4", config=patch_config)

    exact = client.post("/v1/initialize", json={"user": {"appVersion": "26.12.4"}})
    exact.raise_for_status()
    assert exact.headers["X-AB-Config-Profile"] == patch["id"]
    assert exact.headers["X-AB-Config-Match"] == "exact"

    client.put("/api/settings", json={"matchPatch": False}).raise_for_status()
    fallback = client.post("/v1/initialize", json={"user": {"appVersion": "26.12.4"}})
    fallback.raise_for_status()
    assert fallback.headers["X-AB-Config-Profile"] == major["id"]
    assert fallback.headers["X-AB-Config-Match"] == "base"
    assert fallback.json()["feature_gates"]["101"]["value"] is True


def test_upstream_patch_fetch_runs_before_major_profile_fallback(service, monkeypatch):
    app, client, _ = service
    major = add_profile(client, version="26.12")
    app.state.fetch_missing_version = True
    calls = []

    async def fetch(record, settings):
        calls.append(record)
        return copy.deepcopy(CONFIG)

    monkeypatch.setattr("server.app.replay", fetch)
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.12.4"}})
    response.raise_for_status()
    assert len(calls) == 1
    assert response.headers["X-AB-Config-Match"] == "exact"
    assert response.headers["X-AB-Config-Profile"] != major["id"]
    assert any(profile["version"] == "26.12.4" for profile in app.state.store.get("versionConfigs"))


def test_open_version_ranges_and_metadata_fallback():
    profiles = [
        {"id": "before", "enabled": True, "version": "", "minVersion": "", "maxVersion": "26.9"},
        {"id": "after", "enabled": True, "version": "", "minVersion": "26.10", "maxVersion": ""},
    ]
    assert select_profile(profiles, "1")["id"] == "before"
    assert select_profile(profiles, "99.0")["id"] == "after"
    assert select_profile(profiles, None) is None
    assert client_version({"user": {}, "statsigMetadata": {"appVersion": "26.10"}}) == "26.10"
    assert client_version({"user": {"appVersion": "invalid"}}) is None
    assert version_key("026.10.0") == "26.10"
    with pytest.raises(ValueError):
        parse_version("1.2.3.4.5.6.7")


def test_per_version_retention_numeric_order_and_response_persistence(service, tmp_path):
    app, client, _ = service
    profile = add_profile(client, version="26.10")
    for index in range(12):
        for version in ("26.9", "26.10", "26.10.0"):
            client.post("/v1/initialize", json={"user": {"appVersion": version, "custom": {"index": index}}}).raise_for_status()
    client.post("/v1/initialize", json={"user": {}}).raise_for_status()
    versions = client.get("/api/request-versions").json()["items"]
    assert [row["version"] for row in versions] == ["26.1212.5555", "26.10", "26.9", "unknown"]
    assert [row["count"] for row in versions] == [1, 10, 10, 1]
    rows = client.get("/api/requests?version=26.10.0").json()
    assert len(rows) == 10 and all(row["clientVersion"] == "26.10" for row in rows)
    detail = client.get(f"/api/requests/{rows[0]['id']}").json()
    assert detail["response"] == client.get(f"/api/version-configs/{profile['id']}").json()["config"]
    assert detail["replayResponse"] is None
    assert client.put("/api/request-retention", json={"perVersion": 3}).status_code == 200
    assert len(client.get("/api/requests?version=26.10").json()) == 3
    assert len(client.get("/api/requests?version=26.9").json()) == 3
    for count in (0, True, 1001, "10"):
        assert client.put("/api/request-retention", json={"perVersion": count}).status_code == 400
    second = create_app(tmp_path)
    assert second.state.store.get("requestRetention") == 3
    assert len(second.state.store.requests("26.10")) == 3
    assert second.state.store.get("versionConfigs")[0]["id"] == profile["id"]
    assert second.state.store.request(detail["id"])["response"] == detail["response"]
    second.state.store.db.close()


def test_delete_request_record_updates_version_history(service):
    _, client, _ = service
    original_id = client.get("/api/requests").json()[0]["id"]
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.10"}})
    response.raise_for_status()
    retained_id = int(response.headers["X-AB-Request-ID"])

    deleted = client.delete(f"/api/requests/{original_id}")

    assert deleted.status_code == 200
    assert client.get(f"/api/requests/{original_id}").status_code == 404
    assert [row["version"] for row in client.get("/api/request-versions").json()["items"]] == ["26.10"]
    assert [row["id"] for row in client.get("/api/requests?version=26.10").json()] == [retained_id]
    assert client.delete(f"/api/requests/{original_id}").status_code == 404


def test_delete_client_version_removes_all_requests_for_that_version(service):
    _, client, _ = service
    version = REQUEST["user"]["appVersion"]
    first = client.get("/api/requests").json()[0]["id"]
    second = client.post("/v1/initialize", json={"user": {"appVersion": version}})
    second.raise_for_status()
    other = client.post("/v1/initialize", json={"user": {"appVersion": "26.12"}})
    other.raise_for_status()

    deleted = client.delete(f"/api/request-versions/{version}")

    assert deleted.status_code == 200
    assert deleted.json() == {"removed": 2}
    assert client.get(f"/api/requests/{first}").status_code == 404
    assert client.get(f"/api/requests/{second.headers['X-AB-Request-ID']}").status_code == 404
    assert [row["version"] for row in client.get("/api/request-versions").json()["items"]] == ["26.12"]


def test_old_request_database_migrates_versions(tmp_path):
    with sqlite3.connect(tmp_path / "state.sqlite3") as db:
        db.execute("CREATE TABLE requests (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, source TEXT, url TEXT, headers TEXT, body BLOB, decoded TEXT, encoding TEXT, response TEXT, error TEXT)")
        db.execute("INSERT INTO requests(created,source,url,headers,body,decoded,encoding,response) VALUES(0,'client','url','{}',?,?,'json',?)",
                   (b"{}", json.dumps(REQUEST), json.dumps(CONFIG)))
    store = Store(tmp_path)
    assert store.request_versions()[0]["version"] == "26.1212.5555"
    assert store.request(1)["response"] == CONFIG
    assert store.request(1)["replayResponse"] is None
    store.db.close()


def test_replay_replaces_only_matching_profile_and_keeps_original_response(service, monkeypatch):
    app, client, _ = service
    profile = add_profile(client, version=REQUEST["user"]["appVersion"])
    response = client.post("/v1/initialize", json=REQUEST)
    request_id = response.headers["X-AB-Request-ID"]
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    cloud["dynamic_configs"]["202"]["value"]["ratio"] = 0.8
    async def fetch(record, network):
        return copy.deepcopy(cloud)
    monkeypatch.setattr("server.app.replay", fetch)
    review = client.post(f"/api/requests/{request_id}/replay", json={"mode": "replace"}).json()["review"]
    assert review["profileId"] == profile["id"]
    assert review["summary"]["changed"] == 2
    assert app.state.store.request(int(request_id))["response"] == response.json()
    assert app.state.store.request(int(request_id))["replayResponse"] == cloud
    accept(client, review, choices=[{"section": "feature_gates", "id": "101", "choice": "cloud"}]).raise_for_status()
    result = client.post("/v1/initialize", json=REQUEST).json()
    assert result["feature_gates"]["101"]["value"] is True
    assert result["dynamic_configs"]["202"]["value"]["ratio"] == 0.5
    assert app.state.store.get("config") == CONFIG


def test_replay_add_preserves_global_and_pending_review_and_validates_duplicates(service, monkeypatch):
    app, client, _ = service
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    async def fetch(record, network):
        return copy.deepcopy(cloud)
    monkeypatch.setattr("server.app.replay", fetch)
    request_id = client.get("/api/requests").json()[0]["id"]
    endpoint = f"/api/requests/{request_id}/replay"
    pending = client.post(endpoint, json={"mode": "replace"}).json()["review"]
    added = client.post(endpoint, json={"mode": "add", "version": "26.10", "name": "Cloud 26.10"})
    added.raise_for_status()
    assert added.json()["review"] is None
    assert client.get(f"/api/version-configs/{added.json()['created']['id']}").json()["config"] == cloud
    assert accept(client, pending).status_code == 200
    assert app.state.store.get("config") == CONFIG
    assert client.post(endpoint, json={"mode": "add", "version": "26.10.0"}).status_code == 400
    assert client.post(endpoint, json={"mode": "add", "version": "26.10", "enabled": False}).status_code == 200
    assert client.post(endpoint, json={"mode": "invalid"}).status_code == 400


def test_profile_review_revision_and_deletion(service, monkeypatch):
    _, client, _ = service
    profile = add_profile(client, version=REQUEST["user"]["appVersion"])
    async def fetch(record, network):
        return copy.deepcopy(CONFIG)
    monkeypatch.setattr("server.app.replay", fetch)
    request_id = client.get("/api/requests").json()[0]["id"]
    review = client.post(f"/api/requests/{request_id}/replay", json={}).json()["review"]
    updated = client.put(f"/api/version-configs/{profile['id']}", json={**profile, "name": "Changed"}).json()
    assert accept(client, review, "cloud").status_code == 409
    client.request("DELETE", f"/api/version-configs/{profile['id']}", json={"revision": updated["revision"]}).raise_for_status()
    assert accept(client, review, "cloud").status_code == 409
