import socket

import httpx

from server import upstream
from test_service import REQUEST, service


def test_replay_reports_refused_proxy_connection_and_saves_details(service):
    _, client, _ = service
    request_id = client.get("/api/requests").json()[0]["id"]
    with socket.socket() as proxy:
        proxy.bind(("127.0.0.1", 0))
        port = proxy.getsockname()[1]
        response = client.post(f"/api/requests/{request_id}/replay", json={
            "proxy": f"http://private-user:private-password@127.0.0.1:{port}",
        })
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["stage"] == "proxy_connect"
    assert detail["connectAddress"] == f"127.0.0.1:{port}"
    assert detail["url"] == "https://ab.chatgpt.com/v1/initialize"
    assert detail["elapsedMs"] >= 0
    assert any(cause.get("errno") or cause.get("winerror") for cause in detail["causes"])
    assert "private-user" not in response.text
    assert "private-password" not in response.text
    record = client.get(f"/api/requests/{request_id}").json()
    assert f"127.0.0.1:{port}" in record["error"]
    assert "private-password" not in record["error"]
    assert record["response"]
    assert client.get("/api/replay-review").json() is None
    assert client.post("/v1/initialize", json=REQUEST).json()["feature_gates"]["101"]["value"] is False


def test_replay_reports_dns_failure(service, monkeypatch):
    def lookup(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(upstream.socket, "getaddrinfo", lookup)
    _, client, _ = service
    request_id = client.get("/api/requests").json()[0]["id"]
    response = client.post(f"/api/requests/{request_id}/replay", json={"proxy": ""})
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["stage"] == "dns"
    assert any(cause["type"] == "gaierror" for cause in detail["causes"])


def test_replay_reports_upstream_http_status(service, monkeypatch):
    actual_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(lambda request: httpx.Response(503)), **kwargs)

    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    _, client, _ = service
    request_id = client.get("/api/requests").json()[0]["id"]
    response = client.post(f"/api/requests/{request_id}/replay", json={"proxy": "http://127.0.0.1:7890"})
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["stage"] == "http_status"
    assert detail["statusCode"] == 503
    assert detail["method"] == "POST"


def test_github_update_uses_saved_proxy_and_reports_connection_failure(service):
    _, client, _ = service
    with socket.socket() as proxy:
        proxy.bind(("127.0.0.1", 0))
        port = proxy.getsockname()[1]
        client.put("/api/settings", json={
            "proxy": f"http://private-user:private-password@127.0.0.1:{port}",
            "githubToken": "github-test-token-secret",
        }).raise_for_status()
        response = client.post("/api/rules/check-update", json={"apply": False})
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["stage"] == "proxy_connect"
    assert detail["connectAddress"] == f"127.0.0.1:{port}"
    assert detail["url"].startswith("https://api.github.com/repos/")
    assert "private-password" not in response.text
    assert "github-test-token-secret" not in response.text
    assert f"127.0.0.1:{port}" in client.get("/api/status").json()["update"]["error"]


def test_replay_invalid_network_setting_returns_details(service):
    _, client, _ = service
    request_id = client.get("/api/requests").json()[0]["id"]
    response = client.post(f"/api/requests/{request_id}/replay", json={"proxy": 123})
    assert response.status_code == 502
    assert "proxy 必须为字符串" in response.json()["detail"]["message"]
