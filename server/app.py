import asyncio
import base64
import json
import mimetypes
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .certificates import ensure_certificates, regenerate_certificates
from .comparison import compare_config, select_config
from .defaults import load_defaults
from .network_errors import format_network_failure, network_failure_details
from .field_docs import config_descriptions, field_descriptions
from .protocol import MAX_BODY, SECTIONS, apply_overrides, decode_request, export_har, validate_config, validate_override
from .rules import load_catalog, rule_rows
from .store import Store
from .upstream import github_catalog, github_version_configs, replay, validate_network
from .versions import (
    client_version,
    parse_version,
    profile_match,
    profile_summary,
    select_profile,
    validate_profile,
    version_key,
)
from .version_backups import export_profiles, import_profiles
from .version_rules import read_version_profiles, write_version_profiles

ROOT = Path(__file__).resolve().parent.parent


def create_app(data_dir: Path = ROOT / "data"):
    store = Store(data_dir)
    certificates = ensure_certificates(data_dir / "certificates")
    catalog = load_catalog(ROOT / "rules" / "catalog.json")
    analysis = json.loads((ROOT / "rules" / "client-analysis.json").read_text(encoding="utf-8"))
    if store.get("config") is None:
        store.set("config", load_defaults(catalog, analysis))
    store.migrate_version_rules(analysis["clientVersion"])
    version_profiles = read_version_profiles(ROOT / "rules" / "versions", "rules")
    version_profiles.extend(read_version_profiles(data_dir / "version-rules", "github"))
    store.sync_version_configs(version_profiles)
    sessions, attempts = {}, {}

    async def check_rules(apply=False):
        settings = store.get("network")
        remote, remote_profiles = await asyncio.gather(github_catalog(settings), github_version_configs(settings))
        current = store.get("catalog", catalog)
        profiles = store.get("versionConfigs", [])
        available_profiles = []
        for remote_profile in remote_profiles:
            local_profile = next((profile for profile in profiles if profile.get("version") and
                                  version_key(profile["version"]) == version_key(remote_profile["version"]) and
                                  not profile.get("minVersion") and not profile.get("maxVersion")), None)
            if local_profile is None or (local_profile.get("source") in ("rules", "github") and any(
                    local_profile.get(key) != remote_profile.get(key)
                    for key in ("name", "enabled", "config"))):
                available_profiles.append(remote_profile["version"])
        status = {"checkedAt": time.time(), "currentVersion": current["version"],
                  "remoteVersion": remote["version"],
                  "available": remote["version"] != current["version"] or bool(available_profiles),
                  "availableVersionConfigs": available_profiles, "syncedVersionConfigs": 0, "error": None}
        if apply:
            write_version_profiles(data_dir / "version-rules", remote_profiles)
            store.set("catalog", remote)
            result = store.sync_version_configs(remote_profiles)
            status.update(currentVersion=remote["version"], available=False,
                          availableVersionConfigs=[], syncedVersionConfigs=result["added"] + result["updated"])
        store.set("ruleUpdate", status)
        return status

    async def update_loop():
        while True:
            await asyncio.sleep(6 * 60 * 60)
            if store.get("network")["githubRepo"]:
                try:
                    await check_rules(apply=True)
                except (ValueError, httpx.HTTPError, OSError) as error:
                    settings = store.get("network")
                    detail = network_failure_details(error, method="GET", url="https://api.github.com", settings=settings)
                    store.set("ruleUpdate", {"checkedAt": time.time(), "error": format_network_failure(detail)})

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(update_loop())
        yield
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        store.db.close()

    app = FastAPI(title="AB 配置服务", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.certificates = certificates
    app.state.tls_context = None
    certificate_lock = asyncio.Lock()

    def replay_review():
        pending = store.get("pendingReplay")
        if pending is None:
            return None
        profile_id = pending.get("profileId", "default")
        profile = next((row for row in store.get("versionConfigs", []) if row["id"] == profile_id), None)
        if profile_id != "default" and profile is None:
            raise HTTPException(409, "对应的版本配置已删除")
        config = profile["config"] if profile else store.get("config", {})
        return {"id": pending["id"], "requestId": pending["requestId"], "fetchedAt": pending["fetchedAt"],
                "revision": profile["revision"] if profile else store.get("configRevision", 0), "localTime": config.get("time"),
                "profileId": profile_id, "profileName": profile["name"] if profile else "默认配置",
                "clientVersion": pending.get("clientVersion"),
                "cloudTime": pending["config"].get("time"),
                "cloudCounts": {section: len(pending["config"][section]) for section in SECTIONS},
                **compare_config(config, profile.get("overrides", []) if profile else store.overrides(), pending["config"], store.get("catalog", catalog))}

    @app.middleware("http")
    async def access(request, call_next):
        if request.url.path.startswith("/api/") or request.url.path == "/get-async-routes":
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            expiration, kind = sessions.get(token, (0, ""))
            if expiration <= time.time() or kind != "access":
                return JSONResponse({"detail": "请登录管理后台"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    async def body(request, limit=MAX_BODY):
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, "请求体过大")
            chunks.append(chunk)
        return b"".join(chunks)

    async def payload(request, limit=MAX_BODY):
        value = json.loads(await body(request, limit))
        if not isinstance(value, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return value

    def credentials():
        now = time.time()
        for token, (expiration, kind) in list(sessions.items()):
            if expiration < now:
                del sessions[token]
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        sessions[access], sessions[refresh] = (now + 12 * 3600, "access"), (now + 7 * 86400, "refresh")
        return {"success": True, "data": {"username": "admin", "nickname": "管理员", "avatar": "",
                "roles": ["admin"], "permissions": ["*:*:*"], "accessToken": access, "refreshToken": refresh,
                "expires": datetime.fromtimestamp(now + 12 * 3600, timezone.utc).isoformat()}}

    @app.post("/login")
    async def login(request: Request):
        value = await payload(request)
        ip = request.client.host
        now = time.time()
        recent = [t for t in attempts.get(ip, []) if t > now - 60]
        if len(recent) >= 10:
            raise HTTPException(429, "请稍后登录")
        attempts[ip] = recent + [now]
        if value.get("username") != "admin" or not secrets.compare_digest(str(value.get("password", "")).encode("utf-8"), store.get("admin_password").encode("utf-8")):
            raise HTTPException(401, "账号或密码错误")
        return credentials()

    @app.post("/api/password")
    async def change_password(request: Request):
        value = await payload(request)
        current, new = value.get("currentPassword"), value.get("newPassword")
        if not isinstance(current, str) or not isinstance(new, str) or not 8 <= len(new) <= 128:
            raise ValueError("新密码需要包含 8 至 128 个字符")
        if not secrets.compare_digest(current.encode("utf-8"), store.get("admin_password").encode("utf-8")):
            raise ValueError("当前密码错误")
        store.set("admin_password", new)
        sessions.clear()
        return {"changed": True}

    @app.post("/refresh-token")
    async def refresh(request: Request):
        value = await payload(request)
        token = value.get("refreshToken", "")
        expiration, kind = sessions.get(token, (0, "")) if isinstance(token, str) else (0, "")
        if expiration <= time.time() or kind != "refresh":
            raise HTTPException(401, "登录已过期")
        del sessions[token]
        return credentials()

    @app.get("/get-async-routes")
    async def routes():
        return {"success": True, "data": []}

    @app.get("/health")
    async def health():
        return {"status": "ok", "configured": store.get("config") is not None}

    @app.get("/ca.crt")
    async def download_ca():
        return Response(certificates["ca"].read_bytes(), media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="ab-local-ca.crt"'})

    @app.post("/api/certificates/regenerate")
    async def regenerate_ca(request: Request):
        value = await payload(request)
        if value.get("confirmed") is not True:
            raise ValueError("请确认重新生成 CA 证书")
        async with certificate_lock:
            renewed = await asyncio.to_thread(regenerate_certificates, data_dir / "certificates", app.state.tls_context)
            certificates.update(renewed)
        return {"certificate": {key: certificates[key] for key in ("expires", "caExpires")}}

    @app.options("/v1/initialize")
    async def initialize_options(request: Request):
        return JSONResponse({}, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, OPTIONS",
                                        "Access-Control-Allow-Headers": request.headers.get("access-control-request-headers", "content-type")})

    @app.post("/v1/initialize")
    async def initialize(request: Request):
        raw = await body(request)
        decoded, encoding = decode_request(raw, request.headers.get("content-encoding", ""))
        version = client_version(decoded)
        profiles = store.get("versionConfigs", [])
        profile = select_profile(profiles, version)
        match = profile_match(profile, version)
        url = "https://ab.chatgpt.com/v1/initialize" + (f"?{request.url.query}" if request.url.query else "")
        config = profile["config"] if profile else store.get("config")
        upstream_error = None
        fetched_from_upstream = False
        disabled_exact_profile = version is not None and any(
            not item["enabled"] and item.get("version") and version_key(item["version"]) == version_key(version)
            for item in profiles
        )
        if (store.get("network").get("fetchMissingVersionFromUpstream", True) and
                match in ("default", "nearest") and not disabled_exact_profile):
            record = {"url": url, "headers": dict(request.headers), "bodyBase64": base64.b64encode(raw).decode("ascii"),
                      "decoded": decoded, "encoding": encoding}
            settings = store.get("network")
            try:
                upstream_config = await replay(record, settings)
                if decoded.get("hash", "djb2") != upstream_config.get("hash_used", "djb2"):
                    raise ValueError("上游配置名称格式与客户端请求不匹配")
                if version is not None:
                    store.sync_version_configs([{
                        "name": f"版本 {version}", "enabled": True, "version": version_key(version),
                        "minVersion": "", "maxVersion": "", "revision": 1,
                        "config": upstream_config, "overrides": [], "source": "upstream"
                    }])
                    profile = select_profile(store.get("versionConfigs", []), version)
                config = profile["config"] if profile else upstream_config
                match = profile_match(profile, version) if profile else "upstream"
                fetched_from_upstream = True
            except (httpx.HTTPError, OSError, ValueError) as error:
                detail = network_failure_details(error, method="POST", url=url, settings=settings)
                upstream_error = format_network_failure(detail)
        if config is None:
            raise HTTPException(503, "尚未配置云控数据")
        if decoded.get("hash", "djb2") != config.get("hash_used", "djb2"):
            raise HTTPException(409, "配置名称格式不匹配，请重发此请求获取对应格式的配置")
        result = apply_overrides(config, profile.get("overrides", []) if profile else store.overrides())
        since = decoded.get("sinceTime", 0)
        if type(since) in (int, float) and 0 <= since <= 2 ** 53:
            result["time"] = max(result.get("time", 0), since)
        request_id = store.capture(url=url, headers=dict(request.headers), body=raw, decoded=decoded, encoding=encoding, response=result)
        if upstream_error:
            store.replay_result(request_id, error=upstream_error)
        return JSONResponse(result, headers={"Access-Control-Allow-Origin": "*", "X-AB-Request-ID": str(request_id),
                            "X-AB-Config-Profile": profile["id"] if profile else ("upstream" if fetched_from_upstream else "default"),
                            "X-AB-Config-Match": match,
                            "X-AB-Client-Version": version or "unknown"})

    @app.get("/api/status")
    async def status():
        config = store.get("config", {})
        pending = store.get("pendingReplay")
        return {"counts": {section: len(config.get(section, {})) for section in SECTIONS},
                "requests": len(store.requests()), "overrides": len(store.overrides()), "configTime": config.get("time"),
                "certificate": {k: certificates[k] for k in ("expires", "caExpires")},
                "catalogVersion": store.get("catalog", catalog)["version"], "update": store.get("ruleUpdate", {}),
                "pendingReplay": {key: pending[key] for key in ("id", "requestId", "fetchedAt")} if pending else None}

    @app.get("/api/requests")
    async def requests(version: str = ""):
        return store.requests(version)

    @app.get("/api/request-versions")
    async def request_versions():
        return {"items": store.request_versions()}

    @app.get("/api/request-retention")
    async def request_retention():
        return {"perVersion": store.get("requestRetention", 10)}

    @app.put("/api/request-retention")
    async def set_request_retention(request: Request):
        value = await payload(request)
        store.set_retention(value.get("perVersion"))
        return {"perVersion": store.get("requestRetention")}

    @app.get("/api/requests/export-har")
    async def download_har(version: str = ""):
        records = [store.request(row["id"]) for row in store.requests(version)]
        return JSONResponse(export_har(records), headers={"Content-Disposition": 'attachment; filename="client-requests.har"'})

    @app.get("/api/requests/{request_id}")
    async def request_detail(request_id: int):
        result = store.request(request_id)
        if result is None:
            raise HTTPException(404, "请求不存在")
        return result

    @app.post("/api/har")
    async def import_har(request: Request):
        count = store.import_har(await body(request, 32 * 1024 * 1024))
        return {"imported": count}

    @app.get("/api/version-configs")
    async def version_configs():
        profiles = store.get("versionConfigs", [])
        versions = [row["version"] if row["version"] != "unknown" else None for row in store.request_versions()]
        clients = []
        for version in versions:
            profile = select_profile(profiles, version)
            clients.append({"version": version, "profileId": profile["id"] if profile else "default",
                            "profileName": profile["name"] if profile else "默认配置", "matchType": profile_match(profile, version)})
        profiles = sorted(profiles, key=lambda row: parse_version(row["version"] or row["minVersion"] or row["maxVersion"]), reverse=True)
        return {"items": [profile_summary(profile) for profile in profiles], "clients": clients,
                "currentProfileId": store.get("currentProfileId")}

    @app.post("/api/version-configs")
    async def add_version_config(request: Request):
        value = await payload(request, 32 * 1024 * 1024)
        profiles = store.get("versionConfigs", [])
        value.setdefault("config", apply_overrides(store.get("config"), store.overrides()))
        profile = {**validate_profile(value, profiles), "id": secrets.token_urlsafe(10), "revision": 1}
        store.set("versionConfigs", profiles + [profile])
        return profile

    @app.get("/api/version-configs/export")
    async def export_version_configs(profileId: str = ""):
        profiles = [get_version_config(profileId)] if profileId else store.get("versionConfigs", [])
        return JSONResponse(export_profiles(profiles), headers={
            "Content-Disposition": 'attachment; filename="version-configs.json"'})

    @app.post("/api/version-configs/import")
    async def import_version_configs(request: Request):
        value = await payload(request, 128 * 1024 * 1024)
        profiles, imported = import_profiles(value.get("document"), store.get("versionConfigs", []), value.get("mode", "add"))
        store.set("versionConfigs", profiles)
        return {"imported": len(imported), "items": [profile_summary(profile) for profile in imported]}

    def get_version_config(profile_id):
        profile = next((row for row in store.get("versionConfigs", []) if row["id"] == profile_id), None)
        if profile is None:
            raise HTTPException(404, "版本配置不存在")
        return profile

    @app.get("/api/version-configs/{profile_id}")
    async def version_config(profile_id: str):
        return get_version_config(profile_id)

    @app.put("/api/version-configs/{profile_id}")
    async def edit_version_config(profile_id: str, request: Request):
        current = get_version_config(profile_id)
        value = await payload(request, 32 * 1024 * 1024)
        if type(value.get("revision")) is not int or value["revision"] != current["revision"]:
            raise HTTPException(409, "版本配置已变化，请重新载入")
        profiles = store.get("versionConfigs", [])
        profile = {**validate_profile(value, profiles, profile_id), "id": profile_id, "revision": current["revision"] + 1,
                   "overrides": current.get("overrides", [])}
        store.set("versionConfigs", [profile if row["id"] == profile_id else row for row in profiles])
        return profile

    @app.delete("/api/version-configs/{profile_id}")
    async def remove_version_config(profile_id: str, request: Request):
        current = get_version_config(profile_id)
        value = await payload(request)
        if type(value.get("revision")) is not int or value["revision"] != current["revision"]:
            raise HTTPException(409, "版本配置已变化，请重新载入")
        store.set("versionConfigs", [row for row in store.get("versionConfigs", []) if row["id"] != profile_id])
        if (store.get("pendingReplay") or {}).get("profileId") == profile_id:
            store.set("pendingReplay", None)
        return {"removed": True}

    @app.post("/api/requests/{request_id}/replay")
    async def replay_request(request_id: int, request: Request):
        record = store.request(request_id)
        if record is None:
            raise HTTPException(404, "请求不存在")
        value = await payload(request)
        mode = value.get("mode", "replace")
        if mode not in ("replace", "add"):
            raise ValueError("请选择替换配置或新增版本配置")
        version = client_version(record["decoded"])
        if mode == "add":
            version = value.get("version", version)
            parse_version(version)
            proposed = {"name": value.get("name", "版本 " + version), "version": version,
                        "enabled": value.get("enabled", True),
                        "config": {section: {} for section in SECTIONS}}
            validate_profile(proposed, store.get("versionConfigs", []))
        network = {**store.get("network"), **{k: value[k] for k in ("proxy", "upstreamIp") if k in value}}
        try:
            response = await replay(record, network)
        except (httpx.HTTPError, OSError, ValueError) as error:
            detail = network_failure_details(error, method="POST", url=record["url"], settings=network)
            store.replay_result(request_id, error=format_network_failure(detail))
            raise HTTPException(502, detail) from error
        if mode == "add":
            profiles = store.get("versionConfigs", [])
            proposed["config"] = response
            profile = {**validate_profile(proposed, profiles), "id": secrets.token_urlsafe(10), "revision": 1}
            store.set("versionConfigs", profiles + [profile])
            store.replay_result(request_id, response=response, stage=False)
            return {"created": profile_summary(profile), "review": None}
        profile = select_profile(store.get("versionConfigs", []), version)
        store.replay_result(request_id, response=response, profile_id=profile["id"] if profile else "default", client_version=version)
        return {"counts": {section: len(response[section]) for section in SECTIONS}, "time": response.get("time"),
                "review": replay_review()}

    @app.get("/api/replay-review")
    async def get_replay_review():
        return replay_review()

    @app.post("/api/replay-review")
    async def apply_replay_review(request: Request):
        value = await payload(request)
        pending = store.get("pendingReplay")
        if pending is None or value.get("reviewId") != pending["id"]:
            raise HTTPException(409, "待确认的云端配置已变化，请重新查看差异")
        review = replay_review()
        if type(value.get("revision")) is not int or value["revision"] != review["revision"]:
            raise HTTPException(409, "本地配置已变化，请重新查看差异")
        profile = next((row for row in store.get("versionConfigs", []) if row["id"] == pending.get("profileId")), None)
        current = profile["config"] if profile else store.get("config", {})
        config, cloud_rules, clear_overrides = select_config(current, pending["config"], review, value)
        error = store.apply_replay_review(pending["id"], value["revision"], config, cloud_rules, clear_overrides)
        if error:
            raise HTTPException(409, "配置已变化，请重新查看差异")
        return {"applied": True, "counts": {section: len((config or current).get(section, {})) for section in SECTIONS}}

    @app.get("/api/config")
    async def get_config(profileId: str = "default"):
        config, overrides, _ = configuration(profileId)
        return apply_overrides(config, overrides)

    def configuration(profile_id):
        if profile_id == "default":
            return store.get("config", {}), store.overrides(), store.get("configRevision", 0)
        profile = get_version_config(profile_id)
        return profile["config"], profile.get("overrides", []), profile["revision"]

    def profile_error(error):
        if error:
            raise HTTPException(404 if error == "missing" else 409,
                                "版本配置不存在" if error == "missing" else "版本配置已变化，请重新载入")

    def configuration_json(profile_id):
        config, overrides, revision = configuration(profile_id)
        document = apply_overrides(config, overrides)
        return {"document": document, "revision": revision,
                "descriptions": config_descriptions(document, store.get("catalog", catalog))}

    @app.get("/api/config/json")
    async def get_configuration_json(profileId: str):
        return configuration_json(profileId)

    @app.put("/api/config/json")
    async def save_configuration_json(request: Request):
        value = await payload(request, 32 * 1024 * 1024)
        profile_id = value.get("profileId")
        get_version_config(profile_id)
        config = validate_config(value.get("document"))
        profile_error(store.update_profile(profile_id, value.get("revision"), config=config, overrides=[]))
        return configuration_json(profile_id)

    @app.delete("/api/config/json")
    async def restore_configuration_json(request: Request):
        value = await payload(request)
        profile_error(store.update_profile(value.get("profileId"), value.get("revision"), overrides=[]))
        return configuration_json(value.get("profileId"))

    @app.get("/api/rules/export")
    async def export_rules(profileId: str = "default"):
        current = store.get("catalog", catalog)
        config, overrides, _ = configuration(profileId)
        return JSONResponse({"schemaVersion": 1, "version": current["version"],
                            "rules": rule_rows(config, overrides, current)},
                            headers={"Content-Disposition": 'attachment; filename="rules.json"'})

    @app.get("/api/rules")
    async def rules(section: str = "", q: str = "", overridden: bool = False, parsed: bool = False,
                    page: int = 1, limit: int = 25, profileId: str = "default"):
        if page < 1 or not 1 <= limit <= 200 or section and section not in SECTIONS:
            raise ValueError("分页或规则类型无效")
        config, overrides, revision = configuration(profileId)
        rows = rule_rows(config, overrides, store.get("catalog", catalog))
        rows = [r for r in rows if (not section or r["section"] == section) and (not overridden or r["overridden"])
                and (not parsed or r["confidence"] != "unresolved")]
        if q:
            term = q.casefold()
            rows = [r for r in rows if term in " ".join([r["id"], r["name"], r["title"], r["description"],
                        *r["candidateNames"], *(p["label"] for p in r["parameters"])]).casefold()]
        return {"total": len(rows), "items": rows[(page - 1) * limit:page * limit], "revision": revision}

    @app.put("/api/overrides")
    async def override(request: Request):
        value = await payload(request)
        profile_id = value.get("profileId", "default")
        config, _, _ = configuration(profile_id)
        validate_override(config, value)
        if profile_id == "default":
            store.override(value)
        else:
            profile_error(store.profile_override(profile_id, value.get("revision"), value))
        return {"saved": True}

    def json_rule(section, rule_id):
        row = apply_overrides(store.get("config", {}), store.overrides()).get(section, {}).get(rule_id) if section in SECTIONS else None
        if row is None:
            raise HTTPException(404, "规则不存在")
        info = next((row for row in store.get("catalog", catalog)["rules"]
                     if row["section"] == section and row["id"] == rule_id), {})
        return {"document": row, "revision": store.get("configRevision", 0), "descriptions": field_descriptions(row, info)}

    @app.get("/api/rules/{section}/{rule_id}/json")
    async def get_rule_json(section: str, rule_id: str):
        return json_rule(section, rule_id)

    @app.put("/api/rules/{section}/{rule_id}/json")
    async def save_rule_json(section: str, rule_id: str, request: Request):
        value = await payload(request)
        current = json_rule(section, rule_id)
        if type(value.get("revision")) is not int or value["revision"] != current["revision"]:
            raise HTTPException(409, "本地配置已变化，请重新载入 JSON")
        document = value.get("document")
        if not isinstance(document, dict) or "value" not in document:
            raise ValueError("JSON 必须包含 value 配置")
        if {key: item for key, item in document.items() if key != "value"} != {key: item for key, item in current["document"].items() if key != "value"}:
            raise ValueError("仅可修改 value 配置，其他字段由云端维护")
        override = {"section": section, "id": rule_id, "path": [], "value": document["value"]}
        validate_override(store.get("config", {}), override)
        store.override(override)
        return json_rule(section, rule_id)

    @app.delete("/api/rules/{section}/{rule_id}/json")
    async def restore_rule_json(section: str, rule_id: str, request: Request):
        value = await payload(request)
        current = json_rule(section, rule_id)
        if type(value.get("revision")) is not int or value["revision"] != current["revision"]:
            raise HTTPException(409, "本地配置已变化，请重新载入 JSON")
        store.remove_rule_overrides(section, rule_id)
        return json_rule(section, rule_id)

    @app.delete("/api/overrides")
    async def remove_override(request: Request):
        value = await payload(request)
        if not isinstance(value.get("section"), str) or not isinstance(value.get("id"), str) or not isinstance(value.get("path"), list):
            raise ValueError("覆盖设置标识无效")
        profile_id = value.get("profileId", "default")
        configuration(profile_id)
        if profile_id == "default":
            store.override(value, remove=True)
        else:
            profile_error(store.profile_override(profile_id, value.get("revision"), value, remove=True))
        return {"removed": True}

    @app.get("/api/settings")
    async def settings():
        return public_network(store.get("network"))

    def public_network(network):
        return {**{key: value for key, value in network.items() if key != "githubToken"},
                "githubTokenSet": bool(network.get("githubToken"))}

    @app.put("/api/settings")
    async def set_settings(request: Request):
        value = await payload(request)
        if "clearGitHubToken" in value and type(value["clearGitHubToken"]) is not bool:
            raise ValueError("clearGitHubToken 必须为布尔值")
        network = validate_network({**store.get("network"), **value})
        if value.get("clearGitHubToken") is True:
            network["githubToken"] = ""
        store.set("network", network)
        return public_network(network)

    @app.post("/api/rules/check-update")
    async def check_update(request: Request):
        value = await payload(request)
        try:
            return await check_rules(apply=value.get("apply") is True)
        except (ValueError, httpx.HTTPError, OSError) as error:
            detail = network_failure_details(error, method="GET", url="https://api.github.com", settings=store.get("network"))
            store.set("ruleUpdate", {"checkedAt": time.time(), "error": format_network_failure(detail)})
            raise HTTPException(502, detail) from error

    dist = ROOT / "admin" / "dist"
    if dist.exists():
        @app.get("/{path:path}")
        async def admin_file(path: str):
            file = (dist / (path or "index.html")).resolve()
            if not file.is_relative_to(dist.resolve()) or not file.is_file():
                raise HTTPException(404, "文件不存在")
            return Response(file.read_bytes(), media_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream")
    return app
