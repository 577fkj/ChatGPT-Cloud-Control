import base64
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit, urlunsplit
from urllib.parse import quote

import httpx

from .protocol import validate_config, validate_upstream_url
from .rules import validate_catalog

MAX_RESPONSE = 32 * 1024 * 1024


def validate_network(settings):
    for key in ("proxy", "upstreamIp", "githubRepo", "githubBranch", "githubPath", "githubToken"):
        if key in settings and not isinstance(settings[key], str):
            raise ValueError(f"{key} 必须为字符串")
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
            "githubBranch": branch, "githubPath": path, "githubToken": token}


async def read_json(client, method, url, **kwargs):
    async with client.stream(method, url, **kwargs) as response:
        if response.status_code != 200:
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
    async with httpx.AsyncClient(proxy=proxy, trust_env=False, timeout=30, follow_redirects=False) as client:
        address = settings["upstreamIp"]
        if not proxy and not address:
            addresses = socket.getaddrinfo("ab.chatgpt.com", 443, type=socket.SOCK_STREAM)
            if any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
                dns = await read_json(client, "GET", "https://dns.google/resolve", params={"name": "ab.chatgpt.com", "type": "A"})
                address = next((row["data"] for row in dns.get("Answer", []) if row["type"] == 1 and ipaddress.ip_address(row["data"]).is_global), "")
                if not address:
                    raise ValueError("无法解析公网地址，请设置代理或上游 IP")
        extensions = None
        if address and not proxy:
            parts = urlsplit(url)
            host = f"[{address}]" if ":" in address else address
            url = urlunsplit((parts.scheme, host, parts.path, parts.query, ""))
            headers["host"] = "ab.chatgpt.com"
            extensions = {"sni_hostname": "ab.chatgpt.com"}
        response = await read_json(client, "POST", url, content=body, headers=headers, extensions=extensions)
    return validate_config(response)


async def github_catalog(settings):
    settings = validate_network(settings)
    if not settings["githubRepo"]:
        raise ValueError("请先设置 GitHub 仓库")
    url = f"https://api.github.com/repos/{settings['githubRepo']}/contents/{quote(settings['githubPath'], safe='/')}"
    headers = {"Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"}
    if settings["githubToken"]:
        headers["Authorization"] = "Bearer " + settings["githubToken"]
    async with httpx.AsyncClient(proxy=settings["proxy"] or None, trust_env=False, timeout=30, follow_redirects=False) as client:
        result = await read_json(client, "GET", url, params={"ref": settings["githubBranch"]}, headers=headers)
    return validate_catalog(result)
