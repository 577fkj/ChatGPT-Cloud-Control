import copy
import json
import re
from pathlib import Path

from .behavior import apply_behavior_policy
from .protocol import SECTIONS
from .versions import (is_major_minor_version, major_minor_key, parse_version, select_profile,
                       version_key, version_order)


def load_preset_document(path, version_features=None):
    return validate_preset_document(json.loads(Path(path).read_text(encoding="utf-8-sig")), version_features)


def validate_preset_document(document, version_features=None):
    if not isinstance(document, dict) or document.get("schemaVersion") != 1:
        raise ValueError("预设文件需要 schemaVersion: 1")
    if not isinstance(document.get("version"), str) or not isinstance(document.get("groups"), list):
        raise ValueError("预设文件需要 version 和 groups")
    if len(document["groups"]) > 2000:
        raise ValueError("预设分组不能超过 2000 个")
    identities, known = set(), {}
    for rules in (version_features or {}).values():
        for rule in rules:
            known.setdefault(rule["feature"], set()).add(rule["section"])
    for group in document["groups"]:
        if (not isinstance(group, dict) or not isinstance(group.get("id"), str) or not group["id"] or
                not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", group["id"]) or group["id"] in identities):
            raise ValueError("预设分组需要唯一的字符串 id")
        if not isinstance(group.get("name"), str) or not group["name"].strip() or len(group["name"]) > 120:
            raise ValueError("预设分组名称需要包含 1 至 120 个字符")
        if "enabled" in group and type(group["enabled"]) is not bool:
            raise ValueError("预设分组 enabled 必须为布尔值")
        if not isinstance(group.get("items"), list) or len(group["items"]) > 20000:
            raise ValueError("预设分组 items 格式无效")
        identities.add(group["id"])
        features = set()
        for item in group["items"]:
            if (not isinstance(item, dict) or not isinstance(item.get("feature"), str) or
                    not item["feature"] or item["feature"] not in known):
                raise ValueError("预设条目 feature 不存在")
            if item["feature"] in features:
                raise ValueError("预设分组不能包含重复功能")
            sections = known[item["feature"]]
            if len(sections) != 1:
                raise ValueError("同一预设功能不能对应不同的配置类型")
            if "enabled" in item and type(item["enabled"]) is not bool:
                raise ValueError("预设条目 enabled 必须为布尔值")
            if "value" not in item:
                raise ValueError("预设条目需要 value")
            if "feature_gates" in sections and type(item["value"]) is not bool:
                raise ValueError("功能开关的预设内容必须为布尔值")
            if "feature_gates" not in sections and not isinstance(item.get("value"), dict):
                raise ValueError("配置项的预设内容必须为对象")
            json.dumps(item["value"], allow_nan=False)
            features.add(item["feature"])
    return document


def preset_group_summary(
    documents, state, version_features=None, profiles=(), default_config=None, match_patch=True
):
    result = {"cloud": [], "local": []}
    metadata = {}
    rules_by_version = {}
    for version in version_features or {}:
        profile = select_profile(profiles, version, match_patch)
        config = profile.get("config", {}) if profile else default_config or {}
        rules_by_version[version] = {
            rule["feature"]: rule
            for rule in rules_for_config(config, version, version_features, match_patch)
        }
    for version in sorted(rules_by_version, key=version_order, reverse=True):
        for rule in rules_by_version[version].values():
            metadata.setdefault(rule["feature"], rule)
    ordered_rules = sorted(rules_by_version.items(), key=lambda row: version_order(row[0]), reverse=True)

    def versions_for(feature):
        result = []
        for version, rules in ordered_rules:
            rule = rules.get(feature)
            if rule is None:
                result.append({
                    "version": version,
                    "section": "",
                    "id": "",
                    "hasRule": False,
                    "hasDefault": False,
                    "defaultValue": None,
                })
                continue
            profile = select_profile(profiles, version, match_patch)
            config = (
                profile.get("config")
                if profile and profile.get("config") is not None
                else default_config or {}
            )
            value = config.get(rule["section"], {}).get(rule["id"])
            has_default = isinstance(value, dict) and "value" in value
            result.append({
                "version": version,
                "section": rule["section"],
                "id": rule["id"],
                "hasRule": True,
                "hasDefault": has_default,
                "defaultValue": value.get("value") if has_default else None,
            })
        return result

    for source in result:
        for group in documents.get(source, {}).get("groups", []):
            saved = state.get(source, {}).get(group["id"], {})
            result[source].append({
                **group,
                "source": source,
                "enabled": saved.get("enabled", group.get("enabled", True)),
                "items": [{
                    **{key: metadata.get(item["feature"], {}).get(key, "") for key in ("name", "section", "id")},
                    **item,
                    "enabled": saved.get("items", {}).get(item["feature"], item.get("enabled", True)),
                    "versions": versions_for(item["feature"]),
                } for item in group["items"]],
            })
    return result


def load_version_features(directory):
    return validate_version_features(
        json.loads(path.read_text(encoding="utf-8-sig"))
        for path in sorted(Path(directory).glob("*.json"))
    )


def validate_version_features(documents):
    versions = {}
    for document in documents:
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
            selected_rule = {"section": rule["section"], "id": rule["id"], "feature": feature,
                             "name": rule["name"]}
            selected.append(selected_rule)
        versions[key] = selected
    return versions


def rules_for_version(version_features, version, match_patch=True):
    if not version:
        return []
    key = version_key(version)
    if match_patch and key in version_features:
        return version_features[key]
    if not version_features:
        return []
    base_key = major_minor_key(version)
    for candidate in version_features:
        if is_major_minor_version(candidate) and major_minor_key(candidate) == base_key:
            return version_features[candidate]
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


def rules_for_config(config, version, version_features, match_patch=True):
    selected = rules_for_version(version_features, version, match_patch)
    rules = {(rule["section"], rule["id"]): rule for rule in selected}
    matched = {
        rule["feature"] for rule in selected
        if rule["id"] in config.get(rule["section"], {})
    }
    if version:
        for candidate in sorted(version_features, key=version_order, reverse=True):
            for rule in version_features[candidate]:
                identity = (rule["section"], rule["id"])
                if (identity not in rules and rule["feature"] not in matched and
                        rule["id"] in config.get(rule["section"], {})):
                    rules[identity] = rule
                    matched.add(rule["feature"])
    return list(rules.values())


def apply_version_preset(config, version, version_features, presets, group_state=None, match_patch=True):
    group_state = group_state or {}
    rules = rules_for_config(config, version, version_features, match_patch)
    metadata = [{
        "section": rule["section"], "id": rule["id"], "name": rule.get("name", ""),
        "title": rule.get("name", ""), "featureKeys": [rule["feature"]],
    } for rule in rules]
    grouped_features = {
        item["feature"]
        for source in ("cloud", "local")
        for group in presets.get(source, {}).get("groups", [])
        for item in group.get("items", [])
    }
    managed_rules = {(rule["section"], rule["id"]) for rule in rules if rule["feature"] in grouped_features}
    result = apply_behavior_policy(config, metadata, enable_development=True, managed_rules=managed_rules)
    for source in ("cloud", "local"):
        for group in presets.get(source, {}).get("groups", []):
            saved = group_state.get(source, {}).get(group["id"], {})
            if not saved.get("enabled", group.get("enabled", True)):
                continue
            item_states = saved.get("items", {})
            for item in group.get("items", []):
                if not item_states.get(item["feature"], item.get("enabled", True)):
                    continue
                for rule in rules:
                    if rule["feature"] != item["feature"]:
                        continue
                    row = result.get(rule["section"], {}).get(rule["id"])
                    if row is not None:
                        row["value"] = copy.deepcopy(item["value"])
                    elif rule["section"] == "feature_gates" and type(item["value"]) is bool:
                        result[rule["section"]][rule["id"]] = {"name": rule.get("name") or rule["id"],
                                                                       "rule_id": "default", "value": item["value"]}
    return result
