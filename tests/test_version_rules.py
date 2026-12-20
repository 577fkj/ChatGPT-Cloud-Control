import base64
import copy
import gzip
import json

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.protocol import read_har
from server.store import Store
from server.versions import profile_match, select_profile
from test_service import CONFIG, REQUEST, service
from test_versions import add_profile
from test_review import accept


def test_migration_preserves_global_overrides_and_requests(tmp_path):
    store = Store(tmp_path)
    store.set("config", CONFIG)
    store.override({"section": "feature_gates", "id": "101", "path": [], "value": True})
    request_id = store.capture(url="https://ab.chatgpt.com/v1/initialize", headers={}, body=json.dumps(REQUEST).encode(),
                               decoded=REQUEST, encoding="json", response=CONFIG)
    store.replay_result(request_id, response=CONFIG)
    store.db.close()
    app = create_app(tmp_path)
    with TestClient(app) as client:
        profiles = app.state.store.get("versionConfigs")
        profile = next(row for row in profiles if row["version"] == "26.1218.91558")
        assert len([row for row in profiles if row["version"] == "26.1218.91558"]) == 1
        assert profile["version"] == "26.1218.91558"
        assert profile["config"] == CONFIG
        assert profile["overrides"][0]["value"] is True
        result = client.post("/v1/initialize", json=REQUEST)
        assert result.headers["X-AB-Config-Profile"] == profile["id"]
        assert result.json()["feature_gates"]["101"]["value"] is True
        assert app.state.store.request(request_id)["response"] == CONFIG
    second = create_app(tmp_path)
    assert len([row for row in second.state.store.get("versionConfigs", [])
                if row["version"] == "26.1218.91558"]) == 1
    second.state.store.db.close()


def test_migration_preserves_existing_exact_version_configuration(tmp_path):
    store = Store(tmp_path)
    store.set("config", CONFIG)
    existing = {"id": "existing", "name": "Existing", "version": "26.1218.91558.0", "enabled": True,
                "revision": 4, "minVersion": "", "maxVersion": "", "config": CONFIG}
    store.set("versionConfigs", [existing])
    store.migrate_version_rules("26.1218.91558")
    profiles = store.get("versionConfigs")
    assert profiles[0] == existing
    assert profiles[1]["enabled"] is False
    assert profiles[1]["config"] == CONFIG
    assert select_profile(profiles, "26.1212.5555")["id"] == "existing"
    store.db.close()


def test_nearest_versions_ranges_ties_and_disabled_profiles():
    def exact(version, enabled=True):
        return {"id": version, "enabled": enabled, "version": version}
    profiles = [exact("26.9"), exact("26.11"), exact("26.10", False)]
    assert select_profile(profiles, "26.10")["id"] == "26.11"
    assert select_profile(profiles, "26.8")["id"] == "26.9"
    assert select_profile(profiles, "26.12")["id"] == "26.11"
    assert profile_match(select_profile(profiles, "26.10"), "26.10") == "nearest"
    assert select_profile([exact("1", False)], "2") is None
    assert select_profile(profiles, None) is None
    ranged = [{"id": "older", "enabled": True, "version": "", "minVersion": "26.5", "maxVersion": "26.9"},
              {"id": "newer", "enabled": True, "version": "", "minVersion": "26.11", "maxVersion": "26.15"}]
    assert select_profile(ranged, "26.10")["id"] == "newer"
    assert select_profile(ranged, "26.9.99")["id"] == "older"
    assert select_profile(ranged, "25")["id"] == "older"
    assert select_profile(ranged, "27")["id"] == "newer"
    assert profile_match(select_profile(ranged, "26.11"), "26.11") == "range"
    assert select_profile([exact("26.11"), *ranged], "26.10")["id"] == "26.11"


def test_patch_profiles_precede_major_version_fallback():
    def exact(version):
        return {"id": version, "enabled": True, "version": version}

    major = exact("26.12")
    patch = exact("26.12.4")
    assert select_profile([major, patch], "26.12.4") is patch
    assert select_profile([major], "26.12.4") is major
    assert profile_match(major, "26.12.4") == "base"
    assert select_profile([major, patch], "26.12.4", match_patch=False) is major
    assert profile_match(major, "26.12.4", match_patch=False) == "base"


def test_nearest_request_replay_targets_same_configuration(service, monkeypatch):
    _, client, _ = service
    profile = add_profile(client, version="26.10")
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.12"}})
    assert response.headers["X-AB-Config-Profile"] == profile["id"]
    assert response.headers["X-AB-Config-Match"] == "nearest"
    cloud = copy.deepcopy(CONFIG)
    cloud["feature_gates"]["101"]["value"] = True
    async def fetch(record, network):
        return cloud
    monkeypatch.setattr("server.app.replay", fetch)
    review = client.post(f"/api/requests/{response.headers['X-AB-Request-ID']}/replay", json={}).json()["review"]
    assert review["profileId"] == profile["id"]
    accept(client, review, "cloud").raise_for_status()
    assert client.post("/v1/initialize", json={"user": {"appVersion": "26.12"}}).json()["feature_gates"]["101"]["value"] is True
    clients = client.get("/api/version-configs").json()["clients"]
    assert next(row for row in clients if row["version"] == "26.12")["matchType"] == "nearest"


def test_scoped_overrides_filtering_and_restore_are_isolated(service):
    app, client, _ = service
    first = add_profile(client, version="26.10")
    second = add_profile(client, version="26.11")
    args = {"profileId": first["id"], "limit": 1}
    page = client.get("/api/rules", params=args).json()
    assert page["total"] == 2 and page["items"][0]["id"] == "101"
    edit = {"profileId": first["id"], "revision": page["revision"], "section": "feature_gates", "id": "101", "path": [], "value": True}
    client.put("/api/overrides", json=edit).raise_for_status()
    assert client.put("/api/overrides", json=edit).status_code == 409
    assert client.get("/api/config", params={"profileId": first["id"]}).json()["feature_gates"]["101"]["value"] is True
    assert client.get("/api/config", params={"profileId": second["id"]}).json()["feature_gates"]["101"]["value"] is False
    assert app.state.store.get("config") == CONFIG
    modified = client.get("/api/rules", params={**args, "overridden": True}).json()
    assert modified["total"] == 1
    client.request("DELETE", "/api/overrides", json={**edit, "revision": modified["revision"]}).raise_for_status()
    assert client.get("/api/rules", params={**args, "overridden": True}).json()["total"] == 0
    assert client.get("/api/rules", params={"profileId": "missing"}).status_code == 404
    assert client.get("/api/rules", params={"limit": 201}).status_code == 400


def test_whole_json_edit_descriptions_revision_and_restart(service, tmp_path):
    _, client, _ = service
    profile = add_profile(client, version="26.10")
    initial = client.get("/api/config/json", params={"profileId": profile["id"]}).json()
    assert initial["descriptions"]['["dynamic_configs","202","value","nested","enabled"]'] == "控制此配置是否启用。"
    document = copy.deepcopy(initial["document"])
    document["dynamic_configs"]["202"]["value"]["memories"] = True
    document["layer_configs"]["303"] = {"value": {"enabled": True}}
    edit = {"profileId": profile["id"], "revision": initial["revision"], "document": document}
    saved = client.put("/api/config/json", json=edit)
    saved.raise_for_status()
    assert saved.json()["document"] == document
    assert client.put("/api/config/json", json=edit).status_code == 409
    assert client.put("/api/config/json", json={**edit, "document": {"feature_gates": {}}}).status_code == 400
    export = client.get("/api/rules/export", params={"profileId": profile["id"]}).json()
    assert any(row["id"] == "303" for row in export["rules"])
    second = create_app(tmp_path)
    assert next(row for row in second.state.store.get("versionConfigs") if row["id"] == profile["id"])["config"] == document
    second.state.store.db.close()


def test_profile_replay_clears_only_selected_rule_overrides(service, monkeypatch):
    _, client, _ = service
    profile = add_profile(client, version="26.10")
    for revision, section, rule_id, path, value in [(1, "feature_gates", "101", [], True), (2, "dynamic_configs", "202", ["ratio"], 0.7)]:
        client.put("/api/overrides", json={"profileId": profile["id"], "revision": revision, "section": section, "id": rule_id,
                                           "path": path, "value": value}).raise_for_status()
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.10"}})
    cloud = copy.deepcopy(CONFIG)
    cloud["dynamic_configs"]["202"]["value"]["ratio"] = 0.9
    async def fetch(record, network):
        return cloud
    monkeypatch.setattr("server.app.replay", fetch)
    review = client.post(f"/api/requests/{response.headers['X-AB-Request-ID']}/replay", json={}).json()["review"]
    accept(client, review, choices=[{"section": "dynamic_configs", "id": "202", "choice": "cloud"}]).raise_for_status()
    current = client.get("/api/config", params={"profileId": profile["id"]}).json()
    assert current["feature_gates"]["101"]["value"] is True
    assert current["dynamic_configs"]["202"]["value"]["ratio"] == 0.9
    assert len(client.get(f"/api/version-configs/{profile['id']}").json()["overrides"]) == 1


def test_export_har_round_trip_preserves_gzip_body_response_and_replay(service):
    app, client, _ = service
    raw = gzip.compress(base64.b64encode(json.dumps(REQUEST).encode())[::-1])
    response = client.post("/v1/initialize?k=test&se=1", content=raw, headers={"content-encoding": "gzip"})
    response.raise_for_status()
    request_id = int(response.headers["X-AB-Request-ID"])
    app.state.store.replay_result(request_id, response=CONFIG)
    exported = client.get("/api/requests/export-har", params={"version": "26.1212.5555.0"})
    exported.raise_for_status()
    assert "client-requests.har" in exported.headers["content-disposition"]
    archive = exported.json()
    assert archive["log"]["version"] == "1.2"
    assert archive["log"]["entries"][0]["_replayResponse"] == CONFIG
    records = read_har(exported.content)
    assert records[0]["body"] == raw
    assert records[0]["decoded"] == REQUEST
    assert records[0]["response"] == response.json()
    assert client.get("/api/requests/export-har?version=99").json()["log"]["entries"] == []
    assert client.get("/api/requests/export-har", headers={"authorization": ""}).status_code == 401
