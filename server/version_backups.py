import copy
import json
import secrets

from .protocol import SECTIONS, validate_override
from .versions import parse_version, validate_profile


def export_profiles(profiles):
    fields = ("id", "name", "enabled", "version", "minVersion", "maxVersion", "config", "overrides")
    items = []
    for profile in sorted(profiles, key=lambda row: parse_version(
            row["version"] or row["minVersion"] or row["maxVersion"]), reverse=True):
        item = {key: copy.deepcopy(profile.get(key, [] if key == "overrides" else None)) for key in fields}
        item["preset"] = profile.get("preset", profile.get("source") == "upstream")
        for override in item["overrides"]:
            try:
                validate_override(item["config"], override)
            except (ValueError, TypeError):
                override["inactive"] = True
        items.append(item)
    return {"schemaVersion": 1, "kind": "version-configs", "profiles": items}


def profile_identity(profile):
    if profile.get("version"):
        return "exact", parse_version(profile["version"])
    return "range", *(parse_version(profile[key]) if profile.get(key) else None for key in ("minVersion", "maxVersion"))


def import_profiles(document, profiles, mode):
    if isinstance(document, str):
        document = json.loads(document)
    if mode not in ("add", "replace"):
        raise ValueError("请选择新增或替换相同版本")
    if not isinstance(document, dict):
        raise ValueError("导入文件必须为 JSON 对象")
    if "profiles" in document:
        if type(document.get("schemaVersion")) is not int or document["schemaVersion"] != 1 or document.get("kind") != "version-configs":
            raise ValueError("版本配置文件需要 schemaVersion: 1 和 kind: version-configs")
        incoming = document["profiles"]
    else:
        incoming = [document]
    if not isinstance(incoming, list) or not 1 <= len(incoming) <= 1000:
        raise ValueError("导入文件需要包含 1 至 1000 份版本配置")
    result = copy.deepcopy(profiles)
    imported = []
    for value in incoming:
        if not isinstance(value, dict):
            raise ValueError("版本配置必须为 JSON 对象")
        validated = validate_profile(value, [])
        candidates = [row for row in result if profile_identity(row) == profile_identity(validated)]
        previous = None
        if mode == "replace" and candidates:
            previous = next((row for row in candidates if row["id"] == value.get("id")), None)
            if previous is None:
                if len(candidates) != 1:
                    raise ValueError("同一版本有多份配置，请明确需要替换的配置 ID")
                previous = candidates[0]
        validated = validate_profile(value, result, previous["id"] if previous else None)
        overrides = value.get("overrides", [])
        if not isinstance(overrides, list) or len(overrides) > 20000:
            raise ValueError("overrides 必须为数组且不能超过 20000 项")
        selected = []
        identities = set()
        for override in overrides:
            if not isinstance(override, dict):
                raise ValueError("本地覆盖设置必须为 JSON 对象")
            if override.get("section") not in SECTIONS or not isinstance(override.get("id"), str):
                raise ValueError("规则类型或 ID 无效")
            if not isinstance(override.get("path"), list) or any(not isinstance(key, str) for key in override["path"]):
                raise ValueError("path 必须是字符串数组")
            if "value" not in override:
                raise ValueError("本地覆盖设置缺少 value")
            json.dumps(override["value"], allow_nan=False)
            try:
                validate_override(validated["config"], override)
            except (ValueError, TypeError):
                if override.get("inactive") is not True:
                    raise
            identity = override["section"], override["id"], tuple(override["path"])
            if identity in identities:
                raise ValueError("本地覆盖设置包含重复路径")
            identities.add(identity)
            selected.append({key: copy.deepcopy(override[key]) for key in ("section", "id", "path", "value")})
        profile = {**validated, "overrides": selected,
                   "id": previous["id"] if previous else secrets.token_urlsafe(10),
                   "revision": previous["revision"] + 1 if previous else 1}
        if previous:
            result[result.index(previous)] = profile
        else:
            result.append(profile)
        imported.append(profile)
    return result, imported
