import asyncio

import httpx

from server import upstream
from test_service import CONFIG


def test_github_version_configs_loads_raw_version_files(monkeypatch):
    actual_client = httpx.AsyncClient
    document = {"schemaVersion": 1, "name": "Version 26.20", "enabled": True,
                "version": "26.20", "config": CONFIG}
    seen = []

    def handler(request):
        seen.append(request)
        assert request.headers["authorization"] == "Bearer private-token"
        if request.url.path.endswith("/versions"):
            assert request.headers["accept"] == "application/vnd.github+json"
            return httpx.Response(200, json=[{"name": "26.20.json", "type": "file"}])
        assert request.url.path.endswith("/versions/26.20.json")
        assert request.headers["accept"] == "application/vnd.github.raw+json"
        return httpx.Response(200, json=document)

    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    settings = {"proxy": "", "upstreamIp": "", "githubRepo": "owner/repo", "githubBranch": "main",
                "githubPath": "rules/catalog.json", "githubToken": "private-token"}
    profiles = asyncio.run(upstream.github_version_configs(settings))

    assert len(seen) == 2
    assert len(profiles) == 1
    assert profiles[0]["version"] == "26.20"
    assert profiles[0]["config"] == CONFIG
    assert profiles[0]["source"] == "github"


def test_missing_github_version_directory_is_empty(monkeypatch):
    actual_client = httpx.AsyncClient

    def handler(request):
        return httpx.Response(404)

    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return actual_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(upstream.httpx, "AsyncClient", factory)
    settings = {"proxy": "", "upstreamIp": "", "githubRepo": "owner/repo", "githubBranch": "main",
                "githubPath": "rules/catalog.json", "githubToken": ""}
    assert asyncio.run(upstream.github_version_configs(settings)) == []
