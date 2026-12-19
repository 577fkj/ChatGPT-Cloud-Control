import base64
import ipaddress
import json
import re
import socket
import ssl
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from .protocol import validate_config, validate_upstream_url
from .network_errors import NetworkDiagnostics, NetworkFailure
from .rules import validate_catalog
from .version_rules import VERSION_FILE, validate_version_file

MAX_RESPONSE = 32 * 1024 * 1024


def validate_network(settings):
    for key in ("proxy", "upstreamIp", "githubRepo", "githubBranch", "githubPath", "githubToken"):
        if key in settings and not isinstance(settings[key], str):
            raise ValueError(f"{key} 必须为字符串")
    fetch_missing_version = settings.get("fetchMissingVersionFromUpstream", True)
    if type(fetch_missing_version) is not bool:
        raise ValueError("fetchMissingVersionFromUpstream 必须为布尔值")
    proxy = settings.get("proxy", "").strip()
    if proxy:
        parsed = urlsplit(proxy)
        if parsed.scheme not in ("http", "https", "socks5", "socks5h") or not parsed.hostname or not parsed.port:
            raise ValueError("代理需要完整地址，例如 http://127.0.0.1:7890")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("代理地址不能包含路径、查询参数或片段")
    address = settings.get("upstreamIp", "").strip()
    if address and not ipaddress.ip_address(address).is_global:
        raise ValueError("上游 IP 必须是公网 IP")
    repo = settings.get("githubRepo", "577fkj/ChatGPT-Cloud-Control").strip()
    if repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("GitHub 仓库格式为 owner/repo")
    branch = settings.get("githubBranch", "main")
    path = settings.get("githubPath", "rules/catalog.json")
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", branch) or ".." in branch.split("/"):
        raise ValueError("GitHub 分支格式无效")
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", path) or ".." in path.split("/") or path.startswith("/"):
        raise ValueError("GitHub 文件路径无效")
    token = settings.get("githubToken", "").strip()
    if len(token) > 512 or any(character.isspace() for character in token):
        raise ValueError("GitHub Token 格式无效")
    return {"proxy": proxy, "upstreamIp": address, "githubRepo": repo,
            "githubBranch": branch, "githubPath": path, "githubToken": token,
            "fetchMissingVersionFromUpstream": fetch_missing_version}


async def read_json(client, method, url, diagnostics=None, allow_not_found=False, **kwargs):
    async with client.stream(method, url, **kwargs) as response:
        if response.status_code != 200:
            if diagnostics:
                diagnostics.stage = "http_status"
                diagnostics.status_code, diagnostics.reason = response.status_code, response.reason_phrase
            if allow_not_found and response.status_code == 404:
                return None
            if response.status_code in (403, 429) and urlsplit(url).hostname == "api.github.com":
                raise ValueError("GitHub 请求受限，请检查 Token 权限或稍后重试")
            if response.status_code == 404 and urlsplit(url).hostname == "api.github.com":
                raise ValueError("GitHub 仓库、分支或文件不可访问，请检查地址和 Token 权限")
            raise ValueError(f"上游返回 HTTP {response.status_code}")
        chunks, size = [], 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_RESPONSE:
                raise ValueError("上游响应超过 32 MiB")
            chunks.append(chunk)
    if diagnostics:
        diagnostics.stage = "json"
    return json.loads(b"".join(chunks))


async def replay(record, settings):
    settings = validate_network(settings)
    url = validate_upstream_url(record["url"])
    proxy = settings["proxy"] or None
    headers = {k: v for k, v in record["headers"].items() if k.lower() in
               ("content-type", "content-encoding", "user-agent", "accept", "authorization", "cookie") or k.lower().startswith("statsig-")}
    body = base64.b64decode(record["bodyBase64"])
    decoded = record["decoded"]
    if decoded.get("deltasResponseRequested"):
        # shortcut: local editing requires complete responses, upgrade if partial updates become necessary.
        decoded = dict(decoded)
        decoded["deltasResponseRequested"] = False
        for key in ("sinceTime", "partialUserMatchSinceTime", "previousDerivedFields", "full_checksum"):
            decoded.pop(key, None)
        body = json.dumps(decoded, separators=(",", ":"), ensure_ascii=True).encode()
        if record["encoding"] == "reversed-base64":
            body = base64.b64encode(body)[::-1]
        headers.pop("content-encoding", None)
    secrets = [value for key, value in headers.items() if key.lower() in ("authorization", "cookie") or key.lower().startswith("statsig-")]
    secrets += [value.removeprefix("Bearer ") for key, value in headers.items() if key.lower() == "authorization"]
    diagnostics = NetworkDiagnostics("POST", url, settings, secrets)
    try:
        async with httpx.AsyncClient(proxy=proxy, trust_env=False, timeout=30, follow_redirects=False,
                                     verify=ssl.create_default_context()) as client:
            address = settings["upstreamIp"]
            if not proxy and not address:
                diagnostics.stage = "dns"
                addresses = socket.getaddrinfo("ab.chatgpt.com", 443, type=socket.SOCK_STREAM)
                if any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
                    diagnostics.url, diagnostics.method = "https://dns.google/resolve", "GET"
                    dns = await read_json(client, "GET", diagnostics.url, diagnostics=diagnostics,
                                          params={"name": "ab.chatgpt.com", "type": "A"}, extensions={"trace": diagnostics.trace})
                    address = next((row["data"] for row in dns.get("Answer", []) if row["type"] == 1 and ipaddress.ip_address(row["data"]).is_global), "")
                    if not address:
                        diagnostics.stage = "dns"
                        raise ValueError("无法解析公网地址，请设置代理或上游 IP")
            extensions = {"trace": diagnostics.trace}
            if address and not proxy:
                parts = urlsplit(url)
                host = f"[{address}]" if ":" in address else address
                url = urlunsplit((parts.scheme, host, parts.path, parts.query, ""))
                headers["host"] = "ab.chatgpt.com"
                extensions["sni_hostname"] = "ab.chatgpt.com"
            diagnostics.url, diagnostics.method, diagnostics.stage = url, "POST", "request"
            response = await read_json(client, "POST", url, diagnostics=diagnostics, content=body, headers=headers, extensions=extensions)
        diagnostics.stage = "validate"
        return validate_config(response)
    except (httpx.HTTPError, OSError, ValueError) as error:
        raise NetworkFailure(diagnostics.describe(error)) from error


async def github_catalog(settings):
    settings = validate_network(settings)
    if not settings["githubRepo"]:
        raise ValueError("请先设置 GitHub 仓库")
    url = f"https://api.github.com/repos/{settings['githubRepo']}/contents/{quote(settings['githubPath'], safe='/')}"
    headers = {"Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"}
    if settings["githubToken"]:
        headers["Authorization"] = "Bearer " + settings["githubToken"]
    diagnostics = NetworkDiagnostics("GET", url, settings)
    try:
        async with httpx.AsyncClient(proxy=settings["proxy"] or None, trust_env=False, timeout=30,
                                     follow_redirects=False, verify=ssl.create_default_context()) as client:
            result = await read_json(client, "GET", url, diagnostics=diagnostics, params={"ref": settings["githubBranch"]},
                                     headers=headers, extensions={"trace": diagnostics.trace})
        diagnostics.stage = "validate"
        return validate_catalog(result)
    except (httpx.HTTPError, OSError, ValueError) as error:
        raise NetworkFailure(diagnostics.describe(error)) from error


async def github_version_configs(settings):
    settings = validate_network(settings)
    if not settings["githubRepo"]:
        raise ValueError("请先设置 GitHub 仓库")
    parent = PurePosixPath(settings["githubPath"]).parent
    directory = str(parent / "versions")
    url = f"https://api.github.com/repos/{settings['githubRepo']}/contents/{quote(directory, safe='/')}"
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if settings["githubToken"]:
        headers["Authorization"] = "Bearer " + settings["githubToken"]
    diagnostics = NetworkDiagnostics("GET", url, settings)
    try:
        async with httpx.AsyncClient(proxy=settings["proxy"] or None, trust_env=False, timeout=30,
                                     follow_redirects=False, verify=ssl.create_default_context()) as client:
            entries = await read_json(client, "GET", url, diagnostics=diagnostics,
                                      params={"ref": settings["githubBranch"]}, headers=headers,
                                      extensions={"trace": diagnostics.trace}, allow_not_found=True)
            if entries is None:
                return []
            if not isinstance(entries, list) or len(entries) > 1000:
                raise ValueError("GitHub 版本配置目录格式无效")
            profiles = []
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("type") != "file":
                    continue
                filename = entry.get("name", "")
                if not isinstance(filename, str) or not filename.endswith(".json"):
                    continue
                version = filename[:-5]
                if not VERSION_FILE.fullmatch(version):
                    continue
                file_url = f"https://api.github.com/repos/{settings['githubRepo']}/contents/{quote(directory + '/' + filename, safe='/')}"
                document = await read_json(client, "GET", file_url, diagnostics=diagnostics,
                                           params={"ref": settings["githubBranch"]},
                                           headers={**headers, "Accept": "application/vnd.github.raw+json"},
                                           extensions={"trace": diagnostics.trace})
                profile = validate_version_file(document, version)
                profile["source"] = "github"
                profiles.append(profile)
        return profiles
    except (httpx.HTTPError, OSError, ValueError) as error:
        raise NetworkFailure(diagnostics.describe(error)) from error
