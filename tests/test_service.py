import asyncio
import base64
import copy
import gzip
import json
import ssl
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from server.app import create_app
from server.presets import load_version_features
from server.protocol import decode_request
from server import upstream
from server.store import Store

REQUEST = {"user": {"locale": "zh-CN", "appVersion": "26.1212.5555", "custom": {"systemName": "Windows"}}}
CONFIG = {"feature_gates": {"101": {"name": "101", "value": False, "rule_id": "default", "version": 1}},
          "dynamic_configs": {"202": {"name": "202", "value": {"ratio": 0.5, "nested": {"enabled": False}, "list": ["a"]}, "rule_id": "default"}},
          "layer_configs": {}, "has_updates": True, "time": 12345, "hash_used": "djb2", "derived_fields": {"locale": "CN"}}


def har():
    return json.dumps({"log": {"entries": [{"request": {"url": "https://ab.chatgpt.com/v1/initialize?k=test&se=1",
        "headers": [{"name": "content-type", "value": "application/json"}],
        "postData": {"text": base64.b64encode(json.dumps(REQUEST).encode())[::-1].decode()}},
        "response": {"status": 200, "content": {"text": json.dumps(CONFIG)}}}]}}).encode()


@pytest.fixture
def service(tmp_path):
    app = create_app(tmp_path, fetch_missing_version=False)
    app.state.store.set("config", CONFIG)
    app.state.store.set("versionRulesMigrated", True)
    app.state.store.set("versionConfigs", [])
    with TestClient(app) as client:
        credentials = client.post("/login", json={"username": "admin", "password": app.state.store.get("admin_password")}).json()["data"]
        client.headers["authorization"] = "Bearer " + credentials["accessToken"]
        client.post("/api/har", content=har()).raise_for_status()
        yield app, client, credentials


def test_har_import_and_request_decoding(service):
    app, client, _ = service
    requests = client.get("/api/requests").json()
    assert len(requests) == 1
    detail = client.get(f"/api/requests/{requests[0]['id']}").json()
    assert detail["decoded"] == REQUEST
    assert detail["encoding"] == "reversed-base64"
    assert client.get("/api/status").json()["counts"]["feature_gates"] == 1


def test_missing_exact_version_fetches_and_saves_upstream_config(service, monkeypatch):
    app, client, _ = service
    app.state.fetch_missing_version = True
    upstream_config = copy.deepcopy(CONFIG)
    upstream_config["dynamic_configs"]["202"]["value"]["ratio"] = 0.875
    fetched = []

    async def fetch(record, settings):
        fetched.append(record["decoded"])
        return copy.deepcopy(upstream_config)

    monkeypatch.setattr("server.app.replay", fetch)
    request = {"user": {"locale": "zh-CN", "appVersion": "26.1213.1111"}}
    response = client.post("/v1/initialize", json=request)
    response.raise_for_status()
    assert response.json()["dynamic_configs"]["202"]["value"]["ratio"] == 0.875
    assert response.headers["X-AB-Config-Match"] == "exact"
    assert response.headers["X-AB-Config-Profile"] != "default"
    assert fetched == [request]

    profile = next(row for row in app.state.store.get("versionConfigs") if row["version"] == "26.1213.1111")
    assert profile["source"] == "upstream"
    assert profile["preset"] is True
    assert profile["config"] == upstream_config
    listing = client.get("/api/version-configs").json()
    assert any(row["version"] == "26.1213.1111" for row in listing["items"])
    client_profile = next(row for row in listing["clients"] if row["version"] == "26.1213.1111")
    assert client_profile["profileId"] == profile["id"]
    again = client.post("/v1/initialize", json=request)
    again.raise_for_status()
    assert again.json()["dynamic_configs"]["202"]["value"]["ratio"] == 0.875
    assert len(fetched) == 1


def test_missing_exact_version_fetches_over_nearest_config(service, monkeypatch):
    app, client, _ = service
    app.state.fetch_missing_version = True
    config = copy.deepcopy(CONFIG)
    config["feature_gates"]["101"]["value"] = True
    client.post("/api/version-configs", json={
        "name": "Earlier version", "version": "26.1212.5555", "config": config}).json()
    upstream_config = copy.deepcopy(CONFIG)
    upstream_config["dynamic_configs"]["202"]["value"]["ratio"] = 0.875
    fetched = []

    async def fetch(record, settings):
        fetched.append(record["decoded"])
        return copy.deepcopy(upstream_config)

    monkeypatch.setattr("server.app.replay", fetch)
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.1213.1111"}})
    response.raise_for_status()
    assert response.headers["X-AB-Config-Match"] == "exact"
    assert response.json()["dynamic_configs"]["202"]["value"]["ratio"] == 0.875
    assert len(fetched) == 1
    profile = next(row for row in app.state.store.get("versionConfigs") if row["version"] == "26.1213.1111")
    assert profile["preset"] is True


def test_missing_exact_version_applies_chatgpt_preset(service, monkeypatch):
    app, client, _ = service
    app.state.fetch_missing_version = True
    upstream_config = copy.deepcopy(CONFIG)
    upstream_config["feature_gates"].update({
        "2929582856": {"name": "2929582856", "value": True},
        "665873859": {"name": "665873859", "value": True},
        "2958834185": {"name": "2958834185", "value": False},
        "3079718369": {"name": "3079718369", "value": False},
        "4263582812": {"name": "4263582812", "value": True},
        "2533914996": {"name": "2533914996", "value": True},
        "218512289": {"name": "218512289", "value": False},
    })
    upstream_config["dynamic_configs"]["202"]["value"].update({
        "telemetry_enabled": True, "debugger_preview_enabled": False, "experiment_enabled": False})

    async def fetch(record, settings):
        return copy.deepcopy(upstream_config)

    monkeypatch.setattr("server.app.replay", fetch)
    request = {"user": {"appVersion": "26.1218.91558"}}
    response = client.post("/v1/initialize", json=request)
    response.raise_for_status()
    result = response.json()
    for rule_id, value in {"2929582856": False, "665873859": False, "2958834185": True, "3079718369": True,
                           "4263582812": False, "2533914996": False, "218512289": True}.items():
        assert result["feature_gates"][rule_id]["value"] is value
    assert result["dynamic_configs"]["202"]["value"]["telemetry_enabled"] is False
    assert result["dynamic_configs"]["202"]["value"]["debugger_preview_enabled"] is True
    assert result["dynamic_configs"]["202"]["value"]["experiment_enabled"] is True
    profile = next(row for row in app.state.store.get("versionConfigs") if row["version"] == "26.1218.91558")
    assert profile["source"] == "upstream"
    assert profile["config"] == upstream_config
    assert profile["config"]["feature_gates"]["665873859"]["value"] is True
    assert profile["revision"] == 1
    again = client.post("/v1/initialize", json=request)
    again.raise_for_status()
    assert again.json() == result


def test_manual_version_config_takes_precedence_over_preset(service, monkeypatch):
    app, client, _ = service
    manual = copy.deepcopy(CONFIG)
    manual["feature_gates"]["665873859"] = {"name": "665873859", "value": True}
    client.post("/api/version-configs", json={
        "name": "Manual", "version": "26.1218.91558", "config": manual}).raise_for_status()

    async def unexpected_fetch(record, settings):
        raise AssertionError("manual version config must take precedence")

    monkeypatch.setattr("server.app.replay", unexpected_fetch)
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.1218.91558"}})
    response.raise_for_status()
    assert response.headers["X-AB-Config-Match"] == "exact"
    assert response.json()["feature_gates"]["665873859"]["value"] is True


def test_version_preset_can_be_enabled_and_disabled(service):
    app, client, _ = service
    raw = copy.deepcopy(CONFIG)
    raw["feature_gates"]["665873859"] = {"name": "665873859", "value": True}
    profile = client.post("/api/version-configs", json={
        "name": "Manual", "version": "26.1218.91558", "config": raw}).json()
    request = {"user": {"appVersion": "26.1218.91558"}}
    assert client.post("/v1/initialize", json=request).json()["feature_gates"]["665873859"]["value"] is True

    enabled = client.put(f"/api/version-configs/{profile['id']}/preset",
                         json={"enabled": True, "revision": profile["revision"]})
    enabled.raise_for_status()
    assert client.post("/v1/initialize", json=request).json()["feature_gates"]["665873859"]["value"] is False

    disabled = client.put(f"/api/version-configs/{profile['id']}/preset",
                          json={"enabled": False, "revision": enabled.json()["revision"]})
    disabled.raise_for_status()
    assert client.post("/v1/initialize", json=request).json()["feature_gates"]["665873859"]["value"] is True
    listing = client.get("/api/version-configs").json()
    assert next(row for row in listing["items"] if row["id"] == profile["id"])["preset"] is False


def test_dynamic_config_preset_group_can_be_created_updated_and_removed(service):
    _, client, _ = service
    version = "26.1218.91558"
    section = "dynamic_configs"
    rule_id = "145031277"
    feature = f"rule:{section}:{rule_id}"
    version_directory = Path(__file__).resolve().parent.parent / "rules" / "versions"
    source_documents = [json.loads(path.read_text(encoding="utf-8-sig")) for path in version_directory.glob("*.json")]
    source_rules = next(document["rules"] for document in source_documents if document["version"] == version)
    loaded_rules = load_version_features(version_directory)[version]
    assert len(loaded_rules) == len(source_rules)
    for source_rule, loaded_rule in zip(source_rules, loaded_rules):
        expected_feature = source_rule["feature"] or f"rule:{source_rule['section']}:{source_rule['id']}"
        assert loaded_rule["feature"] == expected_feature

    source_value = {"enabled": False, "ratio": 0.25}
    preset_value = {"enabled": True, "ratio": 0.75}
    config = copy.deepcopy(CONFIG)
    config[section][rule_id] = {"name": "Codex 记忆与功能覆盖", "value": source_value}
    profile = client.post("/api/version-configs", json={
        "name": "Fallback preset", "version": version, "preset": True, "config": config,
    }).json()
    rules = client.get("/api/rules", params={"profileId": profile["id"], "q": rule_id}).json()["items"]
    assert next(row for row in rules if row["id"] == rule_id)["feature"] == feature

    saved = client.post("/api/preset-groups", json={
        "name": "动态配置", "items": [{"feature": feature, "value": preset_value}],
    })
    saved.raise_for_status()
    group_id = saved.json()["id"]
    summary = client.get("/api/presets").json()
    item = next(
        item
        for group in summary["local"] if group["id"] == group_id
        for item in group["items"] if item["feature"] == feature
    )
    detail = next(row for row in item["versions"] if row["version"] == version)
    assert detail["id"] == rule_id
    assert detail["defaultValue"] == source_value

    configured = client.get("/api/config", params={"profileId": profile["id"]})
    configured.raise_for_status()
    assert configured.json()[section][rule_id]["value"] == preset_value
    initialized = client.post("/v1/initialize", json={"user": {"appVersion": version}})
    initialized.raise_for_status()
    assert initialized.json()[section][rule_id]["value"] == preset_value
    preset_value = {"enabled": False, "ratio": 0.9}
    client.put(f"/api/preset-groups/local/{group_id}/items", json={
        "items": [{"feature": feature, "value": preset_value}],
    }).raise_for_status()
    assert client.get("/api/config", params={"profileId": profile["id"]}).json()[section][rule_id]["value"] == preset_value

    client.delete(f"/api/preset-groups/local/{group_id}").raise_for_status()
    configured = client.get("/api/config", params={"profileId": profile["id"]})
    assert configured.json()[section][rule_id]["value"] == source_value
    initialized = client.post("/v1/initialize", json={"user": {"appVersion": version}})
    assert initialized.json()[section][rule_id]["value"] == source_value
    assert not client.get("/api/presets").json()["local"]
    assert client.post("/api/preset-groups", json={
        "name": "无效值", "items": [{"feature": feature, "value": True}],
    }).status_code == 400


def test_preset_groups_switch_individual_items_and_import_export(service):
    _, client, _ = service
    raw = copy.deepcopy(CONFIG)
    raw["feature_gates"].update({
        "2533914996": {"name": "reporting", "value": True},
        "2106641128": {"name": "experimental_features", "value": False},
        "1240807495": {"name": "debug_skydive_composer", "value": False},
        "665873859": {"name": "ads", "value": False},
    })
    profile = client.post("/api/version-configs", json={
        "name": "Grouped preset", "version": "26.1218.91558", "preset": True, "config": raw,
    }).json()
    summary = client.get("/api/presets").json()
    assert [group["name"] for group in summary["cloud"]] == [
        "禁用上报", "启用测试功能", "禁用更新", "禁用负优化",
    ]
    assert summary["local"] == []

    config_url = "/api/config?profileId=" + profile["id"]
    assert client.get(config_url).json()["feature_gates"]["2533914996"]["value"] is False
    assert client.get(config_url).json()["feature_gates"]["2106641128"]["value"] is True
    client.put("/api/preset-groups/cloud/disable-reporting", json={"enabled": False}).raise_for_status()
    client.put("/api/preset-groups/cloud/enable-testing/items/experimental_features",
               json={"enabled": False}).raise_for_status()
    current = client.get(config_url).json()["feature_gates"]
    assert current["2533914996"]["value"] is True
    assert current["2106641128"]["value"] is False
    assert current["1240807495"]["value"] is True

    created = client.post("/api/preset-groups", json={
        "name": "本地广告设置", "items": [{"feature": "ads", "value": True}],
    })
    created.raise_for_status()
    group = created.json()
    assert client.get(config_url).json()["feature_gates"]["665873859"]["value"] is True
    client.put(f"/api/preset-groups/local/{group['id']}/items", json={
        "items": [{"feature": "reporting", "value": False}],
    }).raise_for_status()
    current = client.get(config_url).json()["feature_gates"]
    assert current["2533914996"]["value"] is False
    assert {item["feature"] for item in client.get("/api/presets").json()["local"][0]["items"]} == {
        "ads", "reporting",
    }
    client.put(f"/api/preset-groups/local/{group['id']}", json={"enabled": False}).raise_for_status()
    current = client.get(config_url).json()["feature_gates"]
    assert current["665873859"]["value"] is False
    assert current["2533914996"]["value"] is True

    exported = client.get("/api/presets/export", params={"source": "local", "group_id": group["id"]})
    exported.raise_for_status()
    assert {item["feature"] for item in exported.json()["groups"][0]["items"]} == {"ads", "reporting"}
    client.delete(f"/api/preset-groups/local/{group['id']}").raise_for_status()
    imported = client.post("/api/presets/import", json={"document": exported.text, "mode": "add"})
    imported.raise_for_status()
    assert imported.json()["imported"] == 1
    assert client.get("/api/presets").json()["local"][0]["name"] == "本地广告设置"
    assert client.post("/api/preset-groups", json={
        "name": "无效条目", "items": [{"feature": "missing", "value": False}],
    }).status_code == 400


@pytest.mark.parametrize("version", ["26.1215.41732", "26.1218.91558"])
def test_boolean_gate_preset_creates_missing_mapped_gate(service, version):
    _, client, _ = service
    raw = copy.deepcopy(CONFIG)
    profile = client.post("/api/version-configs", json={
        "name": "New client", "version": version, "preset": True, "config": raw,
    })
    profile.raise_for_status()
    response = client.post("/v1/initialize", json={"user": {"appVersion": version}})
    response.raise_for_status()
    gate = response.json()["feature_gates"]["codex-app-skydive"]
    assert gate["rule_id"] == "default"
    assert gate["value"] is True


def test_web_request_passthrough_skips_rewrite_and_recording(service, monkeypatch):
    app, client, _ = service
    seen = {}

    async def send(url, headers, body, settings):
        seen.update(url=url, headers=headers, body=body)
        return 202, {"content-type": "text/plain"}, b"upstream-web-response"

    monkeypatch.setattr("server.app.passthrough", send)
    client.put("/api/settings", json={"processWebRequests": False, "proxy": "http://127.0.0.1:7890"}).raise_for_status()
    body = b'{"user":{"appVersion":"26.1212.5555","custom":{"systemName":"Windows"}}}'
    before = len(app.state.store.requests())
    response = client.post(
        "/v1/initialize?k=web&se=1",
        content=body,
        headers={
            "content-type": "application/json",
            "origin": "https://chatgpt.com",
        },
    )

    assert response.status_code == 202
    assert response.content == b"upstream-web-response"
    assert seen["body"] == body
    assert seen["url"] == "https://ab.chatgpt.com/v1/initialize?k=web&se=1"
    assert seen["headers"]["origin"] == "https://chatgpt.com"
    assert seen["headers"]["content-type"] == "application/json"
    assert len(app.state.store.requests()) == before


def test_web_request_processing_toggle_defaults_on_and_is_validated(service):
    _, client, _ = service
    settings = client.get("/api/settings").json()
    assert settings["processWebRequests"] is True
    assert client.put("/api/settings", json={"processWebRequests": False}).json()["processWebRequests"] is False
    assert client.put("/api/settings", json={"processWebRequests": "false"}).status_code == 400


def test_passthrough_preserves_upstream_status_headers_and_content(monkeypatch):
    actual_client = httpx.AsyncClient
    seen = {}

    def handler(request):
        seen["body"] = request.content
        seen["headers"] = dict(request.headers)
        return httpx.Response(418, content=b"upstream-body", headers={"x-upstream": "kept"})

    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    body = b"raw-request-body"
    status, headers, content = asyncio.run(upstream.passthrough(
        "https://ab.chatgpt.com/v1/initialize?k=test",
        {"content-type": "application/json", "origin": "https://chatgpt.com", "host": "local.test"},
        body,
        {"proxy": "", "upstreamIp": "8.8.8.8", "matchPatch": True},
    ))
    assert seen["body"] == body
    assert seen["headers"]["origin"] == "https://chatgpt.com"
    assert seen["headers"]["host"] == "ab.chatgpt.com"
    assert status == 418
    assert headers["x-upstream"] == "kept"
    assert content == b"upstream-body"


def test_disabled_web_processing_keeps_electron_request_on_cloud_path(service):
    app, client, _ = service
    client.put("/api/settings", json={"processWebRequests": False}).raise_for_status()
    before = len(app.state.store.requests())
    response = client.post(
        "/v1/initialize",
        json={"user": {"appVersion": "26.1212.5555", "custom": {"codex_window_type": "electron"}}},
        headers={"origin": "https://chatgpt.com", "sec-fetch-site": "same-origin"},
    )
    response.raise_for_status()
    assert response.json() == CONFIG
    assert len(app.state.store.requests()) == before + 1


@pytest.mark.parametrize("match_patch", [True, False])
def test_older_client_receives_presets_for_stable_ids(service, match_patch):
    _, client, _ = service
    raw = copy.deepcopy(CONFIG)
    raw["feature_gates"].update({
        "3599582195": {"name": "3599582195", "value": False},
        "4263582812": {"name": "4263582812", "value": True},
        "2106641128": {"name": "2106641128", "value": False},
    })
    created = client.post("/api/version-configs", json={
        "name": "Older client", "version": "26.1215.41732", "preset": True, "config": raw,
    })
    created.raise_for_status()
    profile = created.json()
    client.put("/api/settings", json={"matchPatch": match_patch}).raise_for_status()
    response = client.post("/v1/initialize", json={"user": {"appVersion": profile["version"]}})
    response.raise_for_status()
    assert response.headers["X-AB-Config-Profile"] == profile["id"]
    gates = response.json()["feature_gates"]
    assert gates["3599582195"]["value"] is True
    assert gates["4263582812"]["value"] is False
    assert gates["2106641128"]["value"] is True
    assert client.get(f"/api/version-configs/{profile['id']}").json()["config"] == raw


def test_legacy_single_presets_are_discarded(tmp_path):
    store = Store(tmp_path)
    store.set("presets", {"ads": True})
    store.db.close()

    app = create_app(tmp_path, fetch_missing_version=False)

    assert app.state.store.get("presets") is None
    assert app.state.store.get("localPresets")["groups"] == []
    app.state.store.db.close()


def test_concurrent_missing_version_fetches_apply_unmapped_dynamic_preset(service, monkeypatch):
    app, client, _ = service
    version = "26.1218.91558"
    section = "dynamic_configs"
    rule_id = "145031277"
    feature = f"rule:{section}:{rule_id}"
    preset_value = {"enabled": True, "ratio": 0.75}
    client.post("/api/preset-groups", json={
        "name": "并发初始化", "items": [{"feature": feature, "value": preset_value}],
    }).raise_for_status()

    upstream_config = copy.deepcopy(CONFIG)
    upstream_config[section][rule_id] = {
        "name": "Codex 记忆与功能覆盖", "value": {"enabled": False, "ratio": 0.25},
    }
    app.state.fetch_missing_version = True
    async def fetch(record, settings):
        await asyncio.sleep(0)
        return copy.deepcopy(upstream_config)

    monkeypatch.setattr("server.app.replay", fetch)

    async def initialize_concurrently():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as async_client:
            request = {"user": {"appVersion": version}}
            return await asyncio.gather(
                async_client.post("/v1/initialize", json=request),
                async_client.post("/v1/initialize", json=request),
            )

    responses = asyncio.run(initialize_concurrently())
    assert all(response.status_code == 200 for response in responses)
    assert all(response.json()[section][rule_id]["value"] == preset_value for response in responses)
    profiles = [profile for profile in app.state.store.get("versionConfigs") if profile["version"] == version]
    assert len(profiles) == 1
    assert {response.headers["X-AB-Config-Profile"] for response in responses} == {profiles[0]["id"]}


def test_upstream_config_layers_preset_at_read_time(tmp_path):
    app = create_app(tmp_path)
    upstream = copy.deepcopy(CONFIG)
    upstream["feature_gates"]["665873859"] = {"name": "665873859", "value": True}
    manual = copy.deepcopy(upstream)
    app.state.store.set("versionConfigs", [
        {"id": "upstream", "name": "Upstream", "enabled": True, "version": "26.1218.91558",
         "minVersion": "", "maxVersion": "", "revision": 1, "config": upstream, "overrides": [], "source": "upstream"},
        {"id": "manual", "name": "Manual", "enabled": True, "version": "26.10",
         "minVersion": "", "maxVersion": "", "revision": 1, "config": manual, "overrides": []},
    ])
    app.state.store.db.close()

    restarted = create_app(tmp_path)
    profiles = {row["id"]: row for row in restarted.state.store.get("versionConfigs")}
    assert profiles["upstream"]["config"]["feature_gates"]["665873859"]["value"] is True
    assert profiles["upstream"]["revision"] == 1
    with TestClient(restarted) as client:
        upstream_response = client.post("/v1/initialize", json={"user": {"appVersion": "26.1218.91558"}})
        assert upstream_response.json()["feature_gates"]["665873859"]["value"] is False
        manual_response = client.post("/v1/initialize", json={"user": {"appVersion": "26.10"}})
        assert manual_response.json()["feature_gates"]["665873859"]["value"] is True


def test_unchanged_whole_json_save_keeps_upstream_layer(service):
    app, client, _ = service
    raw = copy.deepcopy(CONFIG)
    raw["feature_gates"]["665873859"] = {"name": "665873859", "value": True}
    profile = client.post("/api/version-configs", json={
        "name": "Upstream", "version": "26.1218.91558", "config": raw}).json()
    profiles = app.state.store.get("versionConfigs")
    stored = next(row for row in profiles if row["id"] == profile["id"])
    stored["source"] = "upstream"
    stored["preset"] = True
    app.state.store.set("versionConfigs", profiles)

    document = client.get("/api/config/json", params={"profileId": profile["id"]}).json()
    assert document["document"]["feature_gates"]["665873859"]["value"] is False
    client.put("/api/config/json", json={"profileId": profile["id"], "revision": document["revision"],
                                         "document": document["document"]}).raise_for_status()
    stored = next(row for row in app.state.store.get("versionConfigs") if row["id"] == profile["id"])
    assert stored["source"] == "upstream"
    assert stored["config"] == raw


def test_obsolete_fetch_switch_is_removed_from_network_settings(tmp_path):
    store = Store(tmp_path)
    network = store.get("network")
    network["fetchMissingVersionFromUpstream"] = False
    network["versionPreset"] = "chatgpt"
    store.set("network", network)
    store.db.close()

    reopened = Store(tmp_path)
    assert "fetchMissingVersionFromUpstream" not in reopened.get("network")
    assert "versionPreset" not in reopened.get("network")
    assert reopened.get("network")["matchPatch"] is True
    reopened.db.close()


def test_patch_matching_setting_is_persisted_and_validated(service):
    _, client, _ = service
    assert client.get("/api/settings").json()["matchPatch"] is True
    saved = client.put("/api/settings", json={"matchPatch": False})
    assert saved.status_code == 200
    assert saved.json()["matchPatch"] is False
    assert client.put("/api/settings", json={"matchPatch": "false"}).status_code == 400


def test_default_config_is_used_when_fetching_is_disabled(service, monkeypatch):
    _, client, _ = service
    async def unexpected_fetch(record, settings):
        raise AssertionError("upstream should not be requested")

    monkeypatch.setattr("server.app.replay", unexpected_fetch)
    response = client.post("/v1/initialize", json={"user": {"appVersion": "26.1213.1111"}})
    response.raise_for_status()
    assert response.headers["X-AB-Config-Match"] == "default"
    assert response.json() == CONFIG


def test_gzip_encoding_and_invalid_input():
    decoded, encoding = decode_request(gzip.compress(base64.b64encode(json.dumps(REQUEST).encode())[::-1]), "gzip")
    assert decoded == REQUEST
    assert encoding == "reversed-base64"
    with pytest.raises(ValueError):
        decode_request(b"broken")
    with pytest.raises(ValueError):
        decode_request(b'{"user":[]}')
    latin = base64.b64encode(b'{"user":{"name":"\xe9"}}')[::-1]
    assert decode_request(latin)[0]["user"]["name"] == "é"


def test_last_ten_requests_survive_restart(service, tmp_path):
    app, client, _ = service
    for index in range(12):
        response = client.post("/v1/initialize", json={"user": {"appVersion": "26.1212.5555", "custom": {"requestIndex": index}}})
        assert response.status_code == 200
    rows = client.get("/api/requests").json()
    assert len(rows) == 10
    assert client.get(f"/api/requests/{rows[0]['id']}").json()["decoded"]["user"]["custom"]["requestIndex"] == 11
    assert client.get(f"/api/requests/{rows[-1]['id']}").json()["decoded"]["user"]["custom"]["requestIndex"] == 2
    second = create_app(tmp_path)
    assert len(second.state.store.requests()) == 10
    second.state.store.db.close()


def test_edit_restore_and_nested_parameters(service):
    app, client, _ = service
    edits = [{"section": "feature_gates", "id": "101", "path": [], "value": True},
             {"section": "dynamic_configs", "id": "202", "path": ["ratio"], "value": 0.75},
             {"section": "dynamic_configs", "id": "202", "path": ["nested", "enabled"], "value": True}]
    for edit in edits:
        assert client.put("/api/overrides", json=edit).status_code == 200
    response = client.post("/v1/initialize", json=REQUEST).json()
    assert response["feature_gates"]["101"]["value"] is True
    assert response["dynamic_configs"]["202"]["value"] == {"ratio": 0.75, "nested": {"enabled": True}, "list": ["a"]}
    assert response["derived_fields"] == {"locale": "CN"}
    assert app.state.store.get("config")["feature_gates"]["101"]["value"] is False
    assert client.request("DELETE", "/api/overrides", json=edits[0]).status_code == 200
    assert client.post("/v1/initialize", json=REQUEST).json()["feature_gates"]["101"]["value"] is False


def test_bad_types_and_paths_are_rejected(service):
    _, client, _ = service
    for path, value in [(["ratio"], True), (["missing"], 1), (["nested"], {"new": True})]:
        assert client.put("/api/overrides", json={"section": "dynamic_configs", "id": "202", "path": path, "value": value}).status_code == 400
    assert client.post("/v1/initialize", content=b"invalid").status_code == 400
    assert client.post("/v1/initialize", json={"user": {"custom": []}}).status_code == 400
    assert client.post("/v1/initialize", content=b"invalid", headers={"content-encoding": "gzip"}).status_code == 400
    assert client.post("/api/har", json=[]).status_code == 400
    assert client.put("/api/settings", json={"proxy": 42}).status_code == 400


def test_auth_and_private_key_not_downloadable(service):
    app, client, credentials = service
    assert client.get("/api/status", headers={"authorization": ""}).status_code == 401
    assert client.get("/api/status", headers={"authorization": "Bearer " + credentials["refreshToken"]}).status_code == 401
    assert client.post("/refresh-token", json={"refreshToken": credentials["accessToken"]}).status_code == 401
    assert client.post("/refresh-token", json={"refreshToken": credentials["refreshToken"]}).status_code == 200
    assert client.get("/ca.crt", headers={"authorization": ""}).status_code == 200
    assert client.get("/ca.key").status_code == 404
    assert client.get("/certificates/ca.key").status_code == 404


def test_password_change_is_immediate_and_persists(service, tmp_path):
    app, client, credentials = service
    old = app.state.store.get("admin_password")
    new = "新密码-立即生效-2026"
    response = client.post("/api/password", json={"currentPassword": old, "newPassword": new})
    response.raise_for_status()
    assert response.json() == {"changed": True}
    assert app.state.store.get("admin_password") == new
    assert client.get("/api/status").status_code == 401
    assert client.post("/refresh-token", json={"refreshToken": credentials["refreshToken"]}).status_code == 401
    assert client.post("/login", json={"username": "admin", "password": old}).status_code == 401
    assert client.post("/login", json={"username": "admin", "password": new}).status_code == 200
    second = create_app(tmp_path)
    with TestClient(second) as restarted:
        assert restarted.post("/login", json={"username": "admin", "password": new}).status_code == 200
        assert restarted.post("/login", json={"username": "admin", "password": old}).status_code == 401


def test_password_change_checks_current_password_and_input(service):
    app, client, _ = service
    old = app.state.store.get("admin_password")
    for value in (
        {"currentPassword": "incorrect", "newPassword": "valid-password"},
        {"currentPassword": old, "newPassword": "short"},
        {"currentPassword": old, "newPassword": "a" * 129},
        {"currentPassword": [], "newPassword": "valid-password"},
    ):
        assert client.post("/api/password", json=value).status_code == 400
    assert client.post("/api/password", json={"currentPassword": old, "newPassword": "valid-password"}, headers={"authorization": ""}).status_code == 401
    assert app.state.store.get("admin_password") == old
    assert client.get("/api/status").status_code == 200


def test_replay_preserves_encoded_body_and_proxy(service, monkeypatch):
    app, client, _ = service
    actual_client = httpx.AsyncClient
    seen = {}
    def handler(request):
        seen["body"] = request.content
        seen["url"] = str(request.url)
        return httpx.Response(200, json=CONFIG)
    def factory(**kwargs):
        seen["proxy"] = kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    request_id = client.get("/api/requests").json()[0]["id"]
    original = base64.b64decode(client.get(f"/api/requests/{request_id}").json()["bodyBase64"])
    response = client.post(f"/api/requests/{request_id}/replay", json={"proxy": "http://127.0.0.1:7890"})
    assert response.status_code == 200
    assert seen["proxy"] == "http://127.0.0.1:7890"
    assert seen["body"] == original
    assert seen["url"] == "https://ab.chatgpt.com/v1/initialize?k=test&se=1"


def test_github_update_validation_and_apply(service, monkeypatch):
    app, client, _ = service
    actual_client = httpx.AsyncClient
    remote_presets = {"schemaVersion": 1, "version": "next-presets", "groups": []}
    def factory(**kwargs):
        kwargs.pop("proxy", None)
        def handler(request):
            if request.url.path.endswith("/presets.json"):
                return httpx.Response(200, json=remote_presets)
            return httpx.Response(404)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    assert client.put("/api/settings", json={"githubRepo": "owner/repo", "githubBranch": "main", "proxy": "", "upstreamIp": ""}).status_code == 200
    checked = client.post("/api/presets/check-update", json={})
    assert checked.status_code == 200, checked.text
    assert checked.json()["available"] is True
    response = client.post("/api/presets/check-update", json={"apply": True})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["currentVersion"] == "next-presets"
    assert updated["presetVersion"] == "next-presets"
    assert app.state.store.get("cloudPresets")["version"] == "next-presets"
    assert client.put("/api/settings", json={"githubBranch": "../secret"}).status_code == 400


def test_force_sync_updates_same_version_rules_and_preserves_validated_storage(service, tmp_path, monkeypatch):
    app, client, _ = service
    remote_presets = {"schemaVersion": 1, "version": app.state.store.get("cloudPresets")["version"], "groups": []}
    remote_version = {"schemaVersion": 4, "version": "26.12", "rules": [
        {"section": "feature_gates", "id": "101", "feature": "remote-feature", "name": "Remote rule"},
    ]}
    seen = []
    actual_client = httpx.AsyncClient

    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/presets.json"):
            return httpx.Response(200, json=remote_presets)
        if request.url.path.endswith("/rules/versions"):
            return httpx.Response(200, json=[{"type": "file", "name": "26.12.json"}])
        if request.url.path.endswith("/rules/versions/26.12.json"):
            return httpx.Response(200, json=remote_version)
        return httpx.Response(404)

    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    client.put("/api/settings", json={"githubRepo": "owner/repo", "proxy": "", "upstreamIp": ""}).raise_for_status()

    response = client.post("/api/presets/check-update", json={"apply": False})
    assert response.status_code == 200, response.text
    checked = response.json()
    assert checked["remoteVersion"] == remote_presets["version"]
    assert checked["available"] is True

    synced = client.post("/api/presets/check-update", json={"force": True}).json()
    expected_rules = {"26.12": [{
        "section": "feature_gates", "id": "101", "feature": "remote-feature", "name": "Remote rule",
    }]}
    assert synced["presetVersion"] == remote_presets["version"]
    assert synced["available"] is False
    assert app.state.store.get("cloudPresets") == remote_presets
    assert app.state.store.get("versionFeatures") == expected_rules
    row = client.get("/api/rules", params={"profileId": "default", "section": "feature_gates"}).json()["items"][0]
    assert row["id"] == "101"
    assert row["name"] == "Remote rule"
    assert all(request.headers["cache-control"] == "no-cache" for request in seen[-3:])
    assert all(request.url.params["ref"] == "main" for request in seen)

    restarted = create_app(tmp_path, fetch_missing_version=False)
    with TestClient(restarted) as restarted_client:
        password = restarted.state.store.get("admin_password")
        token = restarted_client.post("/login", json={"username": "admin", "password": password}).json()["data"]["accessToken"]
        rules = restarted_client.get("/api/rules", params={"profileId": "default", "section": "feature_gates"},
                                     headers={"authorization": "Bearer " + token}).json()["items"]
        assert restarted.state.store.get("versionFeatures") == expected_rules
        assert rules[0]["name"] == "Remote rule"

    stored_presets = app.state.store.get("cloudPresets")
    stored_rules = app.state.store.get("versionFeatures")
    remote_version["schemaVersion"] = 3
    failed = client.post("/api/presets/check-update", json={"force": True})
    assert failed.status_code == 502
    assert app.state.store.get("cloudPresets") == stored_presets
    assert app.state.store.get("versionFeatures") == stored_rules


def test_github_update_uses_bundled_presets_when_remote_file_is_missing(service, monkeypatch):
    _, client, _ = service
    actual_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("proxy", None)

        def handler(request):
            if request.url.path.endswith("/presets.json"):
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(404, json={"message": "Not Found"})

        return actual_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    client.put("/api/settings", json={"githubRepo": "owner/repo", "proxy": "", "upstreamIp": ""}).raise_for_status()
    result = client.post("/api/presets/check-update", json={}).json()
    assert result["available"] is False
    assert result["presetVersion"] == "2"
    assert result["remotePresetVersion"] == "2"


def test_tls_validates_ca_and_hostname(service):
    app, _, _ = service
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, lifespan="off",
        ssl_certfile=str(app.state.certificates["cert"]), ssl_keyfile=str(app.state.certificates["key"])))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = time.time() + 5
        while not server.started and time.time() < deadline:
            time.sleep(0.02)
        assert server.started
        context = ssl.create_default_context(cafile=str(app.state.certificates["ca"]))
        with socket.create_connection(("127.0.0.1", port)) as connection:
            with context.wrap_socket(connection, server_hostname="ab.chatgpt.com") as tls:
                tls.sendall(b"GET /health HTTP/1.1\r\nHost: ab.chatgpt.com\r\nConnection: close\r\n\r\n")
                assert b"200 OK" in tls.recv(8192)
        with pytest.raises(ssl.SSLCertVerificationError):
            with socket.create_connection(("127.0.0.1", port)) as connection:
                context.wrap_socket(connection, server_hostname="wrong.example")
    finally:
        server.should_exit = True
        thread.join(timeout=5)
