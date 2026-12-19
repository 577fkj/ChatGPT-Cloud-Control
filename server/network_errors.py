import re
import socket
import ssl
import time
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

import httpx


STAGES = {
    "request": "发送请求", "dns": "解析目标域名", "proxy_dns": "解析代理域名",
    "connect": "连接上游", "proxy_connect": "连接代理", "tls": "建立上游 TLS 连接",
    "proxy_tls": "建立代理 TLS 连接", "proxy_tunnel": "建立代理隧道",
    "send": "发送请求", "response": "等待响应", "response_body": "读取响应",
    "http_status": "检查 HTTP 状态", "json": "解析响应 JSON", "validate": "校验云控配置",
}


def safe_url(value):
    if not isinstance(value, str):
        return "地址格式无效"
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        host = f"[{host}]" if ":" in host else host
        if parts.port:
            host += f":{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except ValueError:
        return "地址格式无效"


def format_network_failure(detail):
    lines = [detail["message"], f"请求：{detail['method']} {detail['url']}"]
    if detail.get("destinationUrl"):
        lines.append(f"重发目标：{detail['destinationUrl']}")
    lines.append(f"连接方式：{detail.get('proxy') or '直连'}")
    if detail.get("connectAddress"):
        lines.append(f"连接地址：{detail['connectAddress']}")
    lines.append(f"失败阶段：{STAGES.get(detail['stage'], detail['stage'])}")
    if detail.get("tlsServerName"):
        lines.append(f"TLS 服务名称：{detail['tlsServerName']}")
    if detail.get("statusCode"):
        lines.append(f"HTTP 状态：{detail['statusCode']} {detail.get('reason', '')}".rstrip())
    lines.append(f"耗时：{detail['elapsedMs']} 毫秒；超时设置：{detail['timeoutSeconds']} 秒")
    for cause in detail["causes"]:
        codes = [f"{key}={cause[key]}" for key in ("errno", "winerror") if key in cause]
        suffix = f" ({', '.join(codes)})" if codes else ""
        lines.append(f"{cause['type']}：{cause['message']}{suffix}")
    return "\n".join(lines)


class NetworkFailure(ValueError):
    def __init__(self, detail):
        self.detail = detail
        super().__init__(format_network_failure(detail))


class NetworkDiagnostics:
    def __init__(self, method, url, settings, secrets=()):
        self.method = method
        self.url = self.destination = url if isinstance(url, str) else ""
        self.proxy = settings.get("proxy", "") if isinstance(settings.get("proxy", ""), str) else ""
        self.stage = "request"
        self.started = time.monotonic()
        self.connect_address = ""
        self.tls_server_name = ""
        self.status_code = None
        self.reason = ""
        self.failed_stage = None
        self.proxy_tunnel = False
        self.secrets = {value for value in secrets if isinstance(value, str) and value}
        for address in (self.url, self.proxy):
            try:
                parts = urlsplit(address)
                self.secrets.update(unquote(value) for value in (parts.username, parts.password) if value)
                self.secrets.update(value for _, value in parse_qsl(parts.query))
            except ValueError:
                pass
        if isinstance(settings.get("githubToken"), str) and settings["githubToken"]:
            self.secrets.add(settings["githubToken"])
        parts = urlsplit(safe_url(self.proxy or self.url))
        host = parts.hostname or ""
        if isinstance(settings.get("upstreamIp"), str) and settings["upstreamIp"] and not self.proxy:
            host = settings["upstreamIp"]
        port = parts.port or (443 if parts.scheme == "https" else 80)
        self.connect_address = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"

    def redact(self, value):
        text = re.sub(r"(?:https?|socks5h?)://[^\s'\"<>]+", lambda match: safe_url(match.group()), str(value))
        for secret in sorted(self.secrets, key=len, reverse=True):
            if len(secret) >= 4:
                text = text.replace(secret, "<已隐藏>")
            else:
                text = re.sub(r"(?<!\w)" + re.escape(secret) + r"(?!\w)", "<已隐藏>", text)
        return text[:1000]

    async def trace(self, event, info):
        operation, state = event.rsplit(".", 2)[-2:]
        if state == "started":
            if operation == "connect_tcp":
                host = info.get("host", "")
                host = host.decode() if isinstance(host, bytes) else host
                self.connect_address = f"[{host}]:{info.get('port')}" if ":" in host else f"{host}:{info.get('port')}"
                self.stage = "proxy_connect" if self.proxy else "connect"
            elif operation == "start_tls":
                name = info.get("server_hostname", "")
                self.tls_server_name = name.decode() if isinstance(name, bytes) else name
                self.stage = "proxy_tls" if self.proxy and self.tls_server_name == urlsplit(self.proxy).hostname else "tls"
            elif operation == "send_request_headers":
                self.proxy_tunnel = getattr(info.get("request"), "method", None) == b"CONNECT"
                self.stage = "proxy_tunnel" if self.proxy_tunnel else "send"
            elif operation == "receive_response_headers":
                self.stage = "proxy_tunnel" if self.proxy_tunnel else "response"
            elif operation == "receive_response_body":
                self.stage = "response_body"
        elif state == "failed" and self.failed_stage is None:
            self.failed_stage = self.stage

    def describe(self, error):
        if isinstance(error, NetworkFailure):
            return error.detail
        causes, visited = [], set()
        stack = [error]
        while stack and len(causes) < 12:
            current = stack.pop()
            if id(current) in visited:
                continue
            visited.add(id(current))
            item = {"type": type(current).__name__, "message": self.redact(str(current)) or type(current).__name__}
            item.update({key: getattr(current, key) for key in ("errno", "winerror") if isinstance(getattr(current, key, None), int)})
            if item not in causes:
                causes.append(item)
            children = getattr(current, "exceptions", ())
            if isinstance(children, (tuple, list)):
                stack.extend(reversed(children))
            parent = current.__cause__ or current.__context__
            if parent is not None:
                stack.append(parent)
        stage = self.failed_stage or self.stage
        if any(row["type"] == "gaierror" for row in causes):
            stage = "proxy_dns" if self.proxy else "dns"
        elif any(isinstance(node, ssl.SSLError) for node in (error, error.__cause__)) or any("SSLError" in row["type"] or "SSLCertVerificationError" == row["type"] for row in causes):
            stage = "proxy_tls" if stage == "proxy_tls" else "tls"
        elif stage == "request" and isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
            stage = "proxy_connect" if self.proxy else "connect"
        elif stage == "request" and isinstance(error, httpx.ProxyError):
            stage = "proxy_tunnel"
        message = f"{STAGES.get(stage, stage)}失败：{causes[-1]['message']}"
        detail = {"message": message, "method": self.method, "url": safe_url(self.url),
                  "proxy": safe_url(self.proxy) if self.proxy else "", "stage": stage,
                  "connectAddress": self.connect_address, "elapsedMs": round((time.monotonic() - self.started) * 1000),
                  "timeoutSeconds": 30, "causes": causes}
        if self.url != self.destination:
            detail["destinationUrl"] = safe_url(self.destination)
        if self.tls_server_name:
            detail["tlsServerName"] = self.tls_server_name
        if self.status_code is not None:
            detail.update(statusCode=self.status_code, reason=self.reason)
        return detail


def network_failure_details(error, *, method, url, settings):
    return error.detail if isinstance(error, NetworkFailure) else NetworkDiagnostics(method, url, settings).describe(error)
