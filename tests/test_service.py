import base64
import copy
import gzip
import json
import ssl
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from server.app import create_app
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
    app = create_app(tmp_path)
    app.state.store.set("versionConfigs", [])
    network = app.state.store.get("network")
    network["fetchMissingVersionFromUpstream"] = False
    app.state.store.set("network", network)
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
    client.put("/api/settings", json={"fetchMissingVersionFromUpstream": True}).raise_for_status()
    client.post("/api/version-configs", json={"name": "Earlier version", "version": "26.1212.5555",
                                               "config": CONFIG}).raise_for_status()
    upstream_config = copy.deepcopy(CONFIG)
    upstream_config["dynamic_configs"]["202"]["value"]["ratio"] = 0.875
    fetched = []

    async def fetch(record, settings):
        fetched.append((record["decoded"], settings["fetchMissingVersionFromUpstream"]))
        return copy.deepcopy(upstream_config)

    monkeypatch.setattr("server.app.replay", fetch)
    request = {"user": {"locale": "zh-CN", "appVersion": "26.1213.1111"}}
    response = client.post("/v1/initialize", json=request)
    response.raise_for_status()
    assert response.json()["dynamic_configs"]["202"]["value"]["ratio"] == 0.875
    assert response.headers["X-AB-Config-Match"] == "exact"
    assert response.headers["X-AB-Config-Profile"] != "default"
    assert fetched == [(request, True)]

    profile = next(row for row in app.state.store.get("versionConfigs") if row["version"] == "26.1213.1111")
    assert profile["source"] == "upstream"
    assert profile["config"] == upstream_config
    listing = client.get("/api/version-configs").json()
    assert any(row["version"] == "26.1213.1111" for row in listing["items"])
    client_profile = next(row for row in listing["clients"] if row["version"] == "26.1213.1111")
    assert client_profile["profileId"] == profile["id"]
    again = client.post("/v1/initialize", json=request)
    again.raise_for_status()
    assert again.json()["dynamic_configs"]["202"]["value"]["ratio"] == 0.875
    assert len(fetched) == 1


def test_missing_version_upstream_fetch_setting_migrates_existing_network_preferences(tmp_path):
    store = Store(tmp_path)
    network = store.get("network")
    network.pop("fetchMissingVersionFromUpstream")
    store.set("network", network)
    store.db.close()

    reopened = Store(tmp_path)
    assert reopened.get("network")["fetchMissingVersionFromUpstream"] is True
    reopened.db.close()


def test_missing_version_upstream_fetch_can_be_disabled(service, monkeypatch):
    _, client, _ = service
    saved = client.put("/api/settings", json={"fetchMissingVersionFromUpstream": False})
    saved.raise_for_status()
    assert saved.json()["fetchMissingVersionFromUpstream"] is False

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
    assert client.put("/api/settings", json={"fetchMissingVersionFromUpstream": "yes"}).status_code == 400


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
    remote = {"schemaVersion": 1, "version": "next", "rules": [{"section": "feature_gates", "id": "101", "name": "example-gate", "confidence": "confirmed"}]}
    def factory(**kwargs):
        kwargs.pop("proxy", None)
        def handler(request):
            if request.url.path.endswith("/versions"):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=remote)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    assert client.put("/api/settings", json={"githubRepo": "owner/repo", "githubBranch": "main", "githubPath": "rules/catalog.json", "proxy": "", "upstreamIp": ""}).status_code == 200
    assert client.post("/api/rules/check-update", json={}).json()["available"] is True
    assert client.post("/api/rules/check-update", json={"apply": True}).json()["currentVersion"] == "next"
    assert client.get("/api/rules", params={"q": "example-gate"}).json()["items"][0]["name"] == "example-gate"
    assert client.put("/api/settings", json={"githubRepo": "owner/repo", "githubPath": "../secret"}).status_code == 400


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
