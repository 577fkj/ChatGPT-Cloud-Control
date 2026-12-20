import copy
import re

from .protocol import validate_config


def parse_version(value):
    if not isinstance(value, str) or len(value) > 80 or not re.fullmatch(r"\d+(?:\.\d+){0,5}", value.strip()):
        raise ValueError("版本号需要使用数字和点，例如 26.1212.5555")
    parts = tuple(int(part) for part in value.strip().split("."))
    return parts + (0,) * (6 - len(parts))


def client_version(decoded):
    value = decoded.get("user", {}).get("appVersion")
    if value is None:
        value = (decoded.get("statsigMetadata") or {}).get("appVersion")
    try:
        parse_version(value)
        return value.strip()
    except ValueError:
        return None


def version_key(value):
    if value is None or value == "unknown":
        return "unknown"
    parts = list(parse_version(value))
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return ".".join(map(str, parts))


def major_minor_key(value):
    return version_key(".".join(map(str, parse_version(value)[:2])))


def is_major_minor_version(value):
    return len(version_key(value).split(".")) <= 2


def version_order(value):
    return (0, ()) if value == "unknown" else (1, parse_version(value))


def select_profile(profiles, version, match_patch=True):
    if version is None:
        return None
    parsed = parse_version(version)
    enabled = [profile for profile in profiles if profile["enabled"]]
    if match_patch:
        for profile in enabled:
            if profile.get("version") and parse_version(profile["version"]) == parsed:
                return profile
    base_key = major_minor_key(version)
    for profile in enabled:
        profile_version = profile.get("version")
        if (profile_version and is_major_minor_version(profile_version) and
                major_minor_key(profile_version) == base_key):
            return profile
    for profile in enabled:
        if profile.get("version"):
            continue
        if profile.get("minVersion") and parsed < parse_version(profile["minVersion"]):
            continue
        if profile.get("maxVersion") and parsed > parse_version(profile["maxVersion"]):
            continue
        return profile
    if not enabled:
        return None
    boundaries = [(profile, parse_version(profile["version"] or (
        profile["minVersion"] if profile.get("minVersion") and parsed < parse_version(profile["minVersion"])
        else profile["maxVersion"]))) for profile in enabled]
    base = max(part for parts in [parsed, *(bound for _, bound in boundaries)] for part in parts) + 1
    base = max(base, 2)

    def number(parts):
        result = 0
        for part in parts:
            result = result * base + part
        return result

    current = number(parsed)
    return min(boundaries, key=lambda item: (abs(number(item[1]) - current), -number(item[1]),
                                            not bool(item[0].get("version")), item[0]["id"]))[0]


def profile_match(profile, version, match_patch=True):
    if profile is None or version is None:
        return "default"
    parsed = parse_version(version)
    if profile.get("version"):
        profile_version = profile["version"]
        if match_patch and parse_version(profile_version) == parsed:
            return "exact"
        if (is_major_minor_version(profile_version) and major_minor_key(profile_version) == major_minor_key(version)):
            return "exact" if is_major_minor_version(version) and parse_version(profile_version) == parsed else "base"
        return "nearest"
    if profile.get("minVersion") and parsed < parse_version(profile["minVersion"]):
        return "nearest"
    if profile.get("maxVersion") and parsed > parse_version(profile["maxVersion"]):
        return "nearest"
    return "range"


def validate_profile(value, profiles, profile_id=None):
    name = value.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError("配置名称需要包含 1 至 80 个字符")
    result = {"name": name.strip(), "enabled": value.get("enabled", True)}
    if type(result["enabled"]) is not bool:
        raise ValueError("enabled 必须为布尔值")
    result["preset"] = value.get("preset", False)
    if type(result["preset"]) is not bool:
        raise ValueError("preset 必须为布尔值")
    for key in ("version", "minVersion", "maxVersion"):
        text = value.get(key, "")
        if not isinstance(text, str):
            raise ValueError("版本必须为字符串")
        result[key] = text.strip()
        if result[key]:
            parse_version(result[key])
    if result["version"] and (result["minVersion"] or result["maxVersion"]):
        raise ValueError("指定版本和版本范围只能选择一种")
    if not any(result[key] for key in ("version", "minVersion", "maxVersion")):
        raise ValueError("请填写指定版本或版本范围")
    lower = parse_version(result["minVersion"]) if result["minVersion"] else (0,) * 6
    upper = parse_version(result["maxVersion"]) if result["maxVersion"] else (float("inf"),) * 6
    if lower > upper:
        raise ValueError("最低版本不能大于最高版本")
    if result["enabled"]:
        for profile in profiles:
            if profile["id"] == profile_id or not profile["enabled"]:
                continue
            if result["version"] and profile.get("version"):
                if parse_version(result["version"]) == parse_version(profile["version"]):
                    raise ValueError("此版本已有启用的配置")
            elif not result["version"] and not profile.get("version"):
                other_lower = parse_version(profile["minVersion"]) if profile["minVersion"] else (0,) * 6
                other_upper = parse_version(profile["maxVersion"]) if profile["maxVersion"] else (float("inf"),) * 6
                if lower <= other_upper and other_lower <= upper:
                    raise ValueError("启用的版本范围不能重叠")
    result["config"] = copy.deepcopy(validate_config(value.get("config")))
    return result


def profile_summary(profile):
    return {**{key: profile[key] for key in ("id", "name", "enabled", "version", "minVersion", "maxVersion", "revision")},
            "preset": profile.get("preset", profile.get("source") == "upstream"),
            "counts": {section: len(profile["config"][section]) for section in ("feature_gates", "dynamic_configs", "layer_configs")}}
