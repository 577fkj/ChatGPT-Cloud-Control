import copy
import json
from pathlib import Path

from .behavior import apply_behavior_policy
from .protocol import SECTIONS
from .versions import parse_version, version_key, version_order


BUILTIN_PRESETS = {
    "isGpuTearingDebugEnabled": True,
    "debug_skydive_composer": True,
    "experimental_features": True,
    "isComputerUseGateEnabled": True,
}


def load_version_features(directory):
    versions = {}
    for path in sorted(Path(directory).glob("*.json")):
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(document, dict) or document.get("schemaVersion") != 4:
            raise ValueError("版本配置文件需要 schemaVersion: 4")
        version, rules = document.get("version"), document.get("rules")
        if not isinstance(version, str) or not isinstance(rules, list):
            raise ValueError("版本配置文件需要 version 和 rules")
        parse_version(version)
        key = version_key(version)
        if key in versions:
            raise ValueError("版本配置文件包含重复版本")
        selected = []
        features = set()
        for rule in rules:
            if (not isinstance(rule, dict) or rule.get("section") not in SECTIONS or
                    not isinstance(rule.get("id"), str) or not isinstance(rule.get("feature"), str)):
                raise ValueError("版本配置规则需要有效的 section、id 和 feature")
            if not isinstance(rule.get("name"), str):
                raise ValueError("版本配置规则的 name 必须为字符串")
            feature = rule["feature"] or f"rule:{rule['section']}:{rule['id']}"
            if feature in features:
                raise ValueError("版本配置规则的 feature 不能重复")
            features.add(feature)
            if not rule["feature"] and "default" in rule:
                raise ValueError("没有 feature 的规则不能配置默认值")
            if "default" in rule:
                if rule["section"] == "feature_gates" and type(rule["default"]) is not bool:
                    raise ValueError("功能开关的默认配置必须为布尔值")
                if rule["section"] != "feature_gates" and not isinstance(rule["default"], dict):
                    raise ValueError("配置项的默认内容必须为对象")
                json.dumps(rule["default"], allow_nan=False)
            selected_rule = {"section": rule["section"], "id": rule["id"], "feature": feature,
                             "name": rule["name"]}
            if not rule["feature"]:
                selected_rule["legacyFeature"] = f"version:{key}:{rule['section']}:{rule['id']}"
            if "default" in rule:
                selected_rule["default"] = rule["default"]
            selected.append(selected_rule)
        versions[key] = selected
    return versions


def preset_feature_aliases(version_features):
    return {rule["legacyFeature"]: (rule["feature"], version)
            for version, rules in version_features.items() for rule in rules if "legacyFeature" in rule}


def preset_defaults(version_features):
    defaults = {}
    for rules in version_features.values():
        for rule in rules:
            if not rule["feature"] or "default" not in rule:
                continue
            defaults[rule["feature"]] = rule["default"]
    return {**defaults, **BUILTIN_PRESETS}


def effective_presets(version_features, overrides):
    return {**preset_defaults(version_features), **overrides}


def rules_for_version(version_features, version):
    if not version:
        return []
    key = version_key(version)
    if key in version_features:
        return version_features[key]
    if not version_features:
        return []
    current = parse_version(version)
    base = max(max(parse_version(item)) for item in version_features) + 1
    base = max(base, max(current) + 1, 2)

    def number(parts):
        value = 0
        for part in parts:
            value = value * base + part
        return value

    current_number = number(current)
    nearest = min(version_features, key=lambda item: (
        abs(number(parse_version(item)) - current_number), -number(parse_version(item)), item))
    return version_features[nearest]


def apply_version_preset(config, version, catalog, version_features, presets):
    result = apply_behavior_policy(config, catalog, enable_development=True)
    for rule in rules_for_version(version_features, version):
        if not rule["feature"] or rule["feature"] not in presets:
            continue
        row = result.get(rule["section"], {}).get(rule["id"])
        if row is not None:
            row["value"] = copy.deepcopy(presets[rule["feature"]])
    return result


def preset_summary(version_features, overrides):
    features = {}
    for version, rules in version_features.items():
        for rule in rules:
            if not rule["feature"]:
                continue
            entry = features.setdefault(rule["feature"], {
                "feature": rule["feature"], "name": "", "default": None, "hasDefault": False, "items": [],
            })
            if not entry["name"] and rule.get("name"):
                entry["name"] = rule["name"]
            if "default" in rule:
                entry["default"] = rule["default"]
                entry["hasDefault"] = True
            entry["items"].append({"version": version, "section": rule["section"], "id": rule["id"],
                                   "name": rule.get("name", "")})
    shared, versions = [], {}
    for feature, entry in features.items():
        group = {"feature": feature, "name": entry["name"],
                 "value": overrides[feature] if feature in overrides else entry["default"],
                 "overridden": feature in overrides, "builtin": entry["hasDefault"],
                 "items": entry["items"]}
        if not entry["hasDefault"] and feature not in overrides:
            continue
        if len({item["version"] for item in entry["items"]}) > 1:
            shared.append(group)
        else:
            versions.setdefault(entry["items"][0]["version"], []).append(group)
    return {"shared": shared,
            "versions": [{"version": version, "features": items}
                         for version, items in sorted(versions.items(), key=lambda item: version_order(item[0]),
                                                      reverse=True)]}


def preset_options(version_features, overrides, query):
    query = query.strip().casefold()
    if not query:
        return []
    default_features = {rule["feature"] for rules in version_features.values()
                        for rule in rules if "default" in rule}
    options = {}
    for rules in version_features.values():
        for rule in rules:
            feature = rule["feature"]
            if feature in default_features or feature in overrides or feature in options:
                continue
            options[feature] = {"feature": feature, "name": rule["name"],
                                "section": rule["section"], "id": rule["id"]}
    return [option for option in options.values()
            if query in " ".join(str(value) for value in option.values()).casefold()][:100]
