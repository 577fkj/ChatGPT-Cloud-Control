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
from server.version_rules import read_version_profiles, validate_version_file, write_version_profiles
from test_service import CONFIG, REQUEST, service
from test_versions import add_profile
from test_review import accept


def test_migration_preserves_global_overrides_requests_and_pending_review(tmp_path):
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
        profile = next(row for row in profiles if row["version"] == "26.1212.5555")
        assert len([row for row in profiles if row["version"] == "26.1212.5555"]) == 1
        assert profile["version"] == "26.1212.5555"
        assert profile["config"] == CONFIG
        assert profile["overrides"][0]["value"] is True
        assert app.state.store.get("pendingReplay")["profileId"] == profile["id"]
        result = client.post("/v1/initialize", json=REQUEST)
        assert result.headers["X-AB-Config-Profile"] == profile["id"]
        assert result.json()["feature_gates"]["101"]["value"] is True
        assert app.state.store.request(request_id)["response"] == CONFIG
    second = create_app(tmp_path)
    assert len([row for row in second.state.store.get("versionConfigs", [])
                if row["version"] == "26.1212.5555"]) == 1
    second.state.store.db.close()


def test_migration_preserves_existing_exact_version_configuration(tmp_path):
    store = Store(tmp_path)
    store.set("config", CONFIG)
    existing = {"id": "existing", "name": "Existing", "version": "26.1212.5555.0", "enabled": True,
                "revision": 4, "minVersion": "", "maxVersion": "", "config": CONFIG}
    store.set("versionConfigs", [existing])
    store.migrate_version_rules("26.1212.5555")
    profiles = store.get("versionConfigs")
    assert profiles[0] == existing
    assert profiles[1]["enabled"] is False
    assert profiles[1]["config"] == CONFIG
    assert select_profile(profiles, "26.1212.5555")["id"] == "existing"
    store.db.close()


def test_version_files_validate_filename_and_round_trip(tmp_path):
    document = {"schemaVersion": 1, "name": "Version 26.10", "enabled": True,
                "version": "26.10", "config": CONFIG}
    validated = validate_version_file(document, "26.10")
    assert validated["version"] == "26.10"
    assert validated["config"] == CONFIG
    with pytest.raises(ValueError):
        validate_version_file(document, "26.11")
    write_version_profiles(tmp_path, [validated])
    loaded = read_version_profiles(tmp_path, "rules")
    assert len(loaded) == 1
    assert loaded[0]["source"] == "rules"
    assert loaded[0]["config"] == CONFIG


def test_bundled_current_version_uses_exact_profile_and_sse_timeout(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        response = client.post("/v1/initialize", json={"user": {"appVersion": "26.1218.91558"}})
        response.raise_for_status()
        assert response.headers["X-AB-Config-Match"] == "exact"
        assert response.json()["dynamic_configs"]["3608673692"]["value"]["sse_initial_open_timeout_ms"] == 60000


def test_store_syncs_managed_versions_and_preserves_manual_profiles(tmp_path):
    store = Store(tmp_path)
    manual = {"id": "manual", "name": "Manual", "enabled": True, "version": "26.10",
              "minVersion": "", "maxVersion": "", "revision": 4, "config": CONFIG}
    store.set("versionConfigs", [manual])
    incoming = {**manual, "name": "GitHub", "source": "github", "config": copy.deepcopy(CONFIG)}
    incoming["config"]["feature_gates"]["101"]["value"] = True
    assert store.sync_version_configs([incoming]) == {"added": 0, "updated": 0}
    assert store.get("versionConfigs")[0] == manual

    store.set("versionConfigs", [{**manual, "source": "github"}])
    result = store.sync_version_configs([incoming])
    updated = store.get("versionConfigs")[0]
    assert result == {"added": 0, "updated": 1}
    assert updated["revision"] == 5
    assert updated["config"]["feature_gates"]["101"]["value"] is True
    store.db.close()


def test_github_update_saves_and_activates_version_file(service, monkeypatch):
    app, client, _ = service
    catalog = {"schemaVersion": 1, "version": "next", "rules": []}
    profile = {"name": "Version 26.20", "enabled": True, "version": "26.20", "minVersion": "",
               "maxVersion": "", "config": CONFIG, "overrides": [], "source": "github"}

    async def fetch_catalog(settings):
        return catalog

    async def fetch_profiles(settings):
        return [profile]

    monkeypatch.setattr("server.app.github_catalog", fetch_catalog)
    monkeypatch.setattr("server.app.github_version_configs", fetch_profiles)
    response = client.post("/api/rules/check-update", json={"apply": True})
    response.raise_for_status()
    assert response.json()["syncedVersionConfigs"] == 1
    assert (app.state.store.directory / "version-rules" / "26.20.json").is_file()
    initialized = client.post("/v1/initialize", json={"user": {"appVersion": "26.20"}})
    initialized.raise_for_status()
    assert initialized.headers["X-AB-Config-Match"] == "exact"
    assert initialized.headers["X-AB-Config-Profile"] == client.get("/api/version-configs").json()["items"][0]["id"]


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
    app.state.store.set("catalog", {"schemaVersion": 1, "version": "test", "rules": [
        {"section": "feature_gates", "id": "101", "confidence": "source", "title": "Feature"}]})
    args = {"profileId": first["id"], "parsed": True, "limit": 1}
    page = client.get("/api/rules", params=args).json()
    assert page["total"] == 1 and page["items"][0]["id"] == "101"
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
    app.state.store.replay_result(request_id, response=CONFIG, stage=False)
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
