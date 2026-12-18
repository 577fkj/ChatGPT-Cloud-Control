import base64
import copy
import gzip
import json
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

SECTIONS = ("feature_gates", "dynamic_configs", "layer_configs")
MAX_BODY = 2 * 1024 * 1024


def decode_request(raw: bytes, content_encoding: str = "") -> tuple[dict, str]:
    if content_encoding.lower() == "gzip":
        import io
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                raw = stream.read(MAX_BODY + 1)
        except (OSError, EOFError) as error:
            raise ValueError("无效的 gzip 请求") from error
    elif content_encoding:
        raise ValueError("不支持的请求压缩格式")
    if len(raw) > MAX_BODY:
        raise ValueError("请求超过 2 MiB")
    text = raw.decode("utf-8-sig").strip()
    encoding = "json"
    if not text.startswith("{"):
        decoded = base64.b64decode(text[::-1], validate=True)
        try:
            text = decoded.decode("utf-8")
        except UnicodeDecodeError:
            text = decoded.decode("latin-1")
        encoding = "reversed-base64"
    value = json.loads(text)
    if not isinstance(value, dict) or not isinstance(value.get("user"), dict):
        raise ValueError("请求必须包含 user 对象")
    for container, key in ((value, "statsigMetadata"), (value["user"], "custom"), (value["user"], "customIDs")):
        if container.get(key) is not None and not isinstance(container[key], dict):
            raise ValueError(f"{key} 必须为对象")
    return value, encoding


def validate_config(value: object) -> dict:
    if not isinstance(value, dict) or value.get("is_delta") or value.get("has_updates") is False:
        raise ValueError("需要完整的 initialize 配置响应")
    for section in SECTIONS:
        rows = value.get(section)
        if not isinstance(rows, dict):
            raise ValueError(f"缺少 {section}")
        for key, row in rows.items():
            if not isinstance(row, dict) or "value" not in row:
                raise ValueError(f"无效规则 {section}/{key}")
            if section == "feature_gates" and type(row["value"]) is not bool:
                raise ValueError(f"功能开关必须为布尔值：{key}")
            if section != "feature_gates" and not isinstance(row["value"], dict):
                raise ValueError(f"配置值必须为对象：{key}")
    names = value.get("live_entity_names")
    if names is not None:
        if not isinstance(names, dict):
            raise ValueError("live_entity_names 必须为对象")
        for section in (*SECTIONS, "experiments"):
            rows = names.setdefault(section, [])
            if not isinstance(rows, list) or any(not isinstance(name, str) for name in rows):
                raise ValueError(f"live_entity_names.{section} 必须为字符串数组")
    return value


def validate_upstream_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "ab.chatgpt.com" or parsed.port not in (None, 443):
        raise ValueError("上游必须为 https://ab.chatgpt.com")
    if parsed.path != "/v1/initialize" or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("上游路径必须为 /v1/initialize")
    return url


def read_har(raw: bytes) -> list[dict]:
    har = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(har, dict) or not isinstance(har.get("log"), dict) or not isinstance(har["log"].get("entries"), list):
        raise ValueError("HAR 必须包含 log.entries 数组")
    entries = []
    for item in har["log"]["entries"]:
        if not isinstance(item, dict) or not isinstance(item.get("request"), dict) or not isinstance(item.get("response"), dict):
            raise ValueError("HAR 条目必须包含 request 和 response")
        request = item["request"]
        if not isinstance(request.get("url"), str):
            raise ValueError("HAR 请求 URL 无效")
        if urlsplit(request["url"]).hostname != "ab.chatgpt.com" or urlsplit(request["url"]).path != "/v1/initialize":
            continue
        validate_upstream_url(request["url"])
        post = request.get("postData", {})
        body = post.get("text", "").encode()
        if post.get("encoding") == "base64":
            body = base64.b64decode(body, validate=True)
        headers = {h["name"].lower(): h["value"] for h in request["headers"] if not h["name"].startswith(":")}
        decoded, encoding = decode_request(body, headers.get("content-encoding", ""))
        content = item["response"].get("content", {})
        text = content.get("text", "")
        if content.get("encoding") == "base64":
            text = base64.b64decode(text).decode()
        response = validate_config(json.loads(text)) if item["response"]["status"] == 200 and text else None
        entries.append(dict(url=request["url"], headers=headers, body=body, decoded=decoded,
                            encoding=encoding, response=response, source="har"))
    if not entries:
        raise ValueError("HAR 中没有可用的 initialize 请求")
    return entries


def request_summary(decoded: dict) -> dict:
    user = decoded.get("user", {})
    custom = user.get("custom") or {}
    return {"appVersion": user.get("appVersion"), "platform": custom.get("systemName"),
            "authStatus": custom.get("auth_status"), "locale": user.get("locale"),
            "sdkVersion": (decoded.get("statsigMetadata") or {}).get("sdkVersion")}


def export_har(records):
    entries = []
    for record in records:
        raw = base64.b64decode(record["bodyBase64"])
        headers = record["headers"]
        post = {"mimeType": headers.get("content-type", "application/json")}
        try:
            post["text"] = raw.decode("utf-8")
        except UnicodeDecodeError:
            post.update(text=record["bodyBase64"], encoding="base64")
        response = json.dumps(record["response"], ensure_ascii=False) if record["response"] is not None else ""
        size = len(response.encode("utf-8"))
        entry = {"startedDateTime": datetime.fromtimestamp(record["created"], timezone.utc).isoformat(), "time": 0,
            "request": {"method": "POST", "url": record["url"], "httpVersion": "HTTP/1.1",
                "headers": [{"name": name, "value": value} for name, value in headers.items()],
                "queryString": [{"name": name, "value": value} for name, value in parse_qsl(urlsplit(record["url"]).query, keep_blank_values=True)],
                "cookies": [], "headersSize": -1, "bodySize": len(raw), "postData": post},
            "response": {"status": 200 if response else 0, "statusText": "OK" if response else "",
                "httpVersion": "HTTP/1.1", "headers": [{"name": "content-type", "value": "application/json"}],
                "cookies": [], "content": {"size": size, "mimeType": "application/json", "text": response},
                "redirectURL": "", "headersSize": -1, "bodySize": size},
            "cache": {}, "timings": {"send": 0, "wait": 0, "receive": 0}}
        if record["replayResponse"] is not None:
            entry["_replayResponse"] = record["replayResponse"]
        entries.append(entry)
    return {"log": {"version": "1.2", "creator": {"name": "AB 配置服务", "version": "1"}, "entries": entries}}


def apply_overrides(config: dict, overrides: list[dict]) -> dict:
    result = copy.deepcopy(config)
    for override in overrides:
        try:
            validate_override(config, override)
        except (ValueError, TypeError):
            continue
        row = result.get(override["section"], {}).get(override["id"])
        if row is None:
            continue
        value = row["value"]
        path = override["path"]
        if not path:
            row["value"] = copy.deepcopy(override["value"])
        else:
            target = value
            for key in path[:-1]:
                if not isinstance(target, dict) or key not in target:
                    break
                target = target[key]
            else:
                if isinstance(target, dict) and path[-1] in target:
                    target[path[-1]] = copy.deepcopy(override["value"])
        row["rule_id"] = "local-override"
    result["has_updates"] = True
    result.pop("is_delta", None)
    if overrides:
        result.pop("full_checksum", None)
    return validate_config(result)


def validate_override(config: dict, override: dict) -> None:
    if override.get("section") not in SECTIONS or not isinstance(override.get("id"), str):
        raise ValueError("规则类型或 ID 无效")
    path = override.get("path")
    if not isinstance(path, list) or any(not isinstance(key, str) for key in path):
        raise ValueError("path 必须是字符串数组")
    row = config.get(override["section"], {}).get(override["id"])
    if row is None:
        raise ValueError("规则不存在")
    original = row["value"]
    for key in path:
        if not isinstance(original, dict) or key not in original:
            raise ValueError("参数不存在")
        original = original[key]
    value = override.get("value")
    numeric = type(original) in (int, float) and type(value) in (int, float)
    if not numeric and type(original) is not type(value):
        raise ValueError("参数类型必须与云端配置一致")
    if isinstance(original, dict):
        if original.keys() != value.keys():
            raise ValueError("对象参数必须保留原有字段")
        for key in original:
            validate_override(config, {**override, "path": path + [key], "value": value[key]})
    json.dumps(value, allow_nan=False)
