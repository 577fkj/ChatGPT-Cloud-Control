import copy

from .protocol import SECTIONS, apply_overrides
from .field_docs import field_descriptions


def differences(local, cloud, path=None):
    path = [] if path is None else path
    if isinstance(local, dict) and isinstance(cloud, dict):
        changes = []
        for key in sorted(local.keys() | cloud.keys()):
            if key == "full_checksum":
                continue
            if key not in local or key not in cloud:
                changes.append({"path": path + [key], "localExists": key in local,
                                "cloudExists": key in cloud, "local": local.get(key), "cloud": cloud.get(key)})
            else:
                changes.extend(differences(local[key], cloud[key], path + [key]))
        return changes
    if isinstance(local, list) and isinstance(cloud, list) and len(local) == len(cloud):
        changes = []
        for index, (old, new) in enumerate(zip(local, cloud)):
            changes.extend(differences(old, new, path + [str(index)]))
        return changes
    if type(local) is type(cloud) and local == cloud:
        return []
    return [{"path": path, "localExists": True, "cloudExists": True, "local": local, "cloud": cloud}]


def response_parameters(config):
    return {key: value for key, value in config.items()
            if key not in (*SECTIONS, "time", "full_checksum", "has_updates", "is_delta")}


def compare_config(config, overrides, cloud, catalog):
    effective = apply_overrides(config, overrides)
    metadata = {(row["section"], row["id"]): row for row in catalog["rules"]}
    rows = []
    for section in SECTIONS:
        local_rows, cloud_rows = effective.get(section, {}), cloud[section]
        for rule_id in sorted(local_rows.keys() | cloud_rows.keys()):
            local, remote = local_rows.get(rule_id), cloud_rows.get(rule_id)
            exists = rule_id in local_rows, rule_id in cloud_rows
            changes = differences(local, remote) if all(exists) else [
                {"path": [], "localExists": exists[0], "cloudExists": exists[1], "local": local, "cloud": remote}]
            if not changes:
                continue
            info = metadata.get((section, rule_id), {})
            rows.append({"section": section, "id": rule_id, "name": info.get("name", ""),
                         "title": info.get("title", ""), "kind": "changed" if all(exists) else
                         "added" if exists[1] else "removed", "changes": changes,
                         "localExists": exists[0], "cloudExists": exists[1],
                         "local": local["value"] if exists[0] else None,
                         "cloud": remote["value"] if exists[1] else None,
                         "localDocument": local, "cloudDocument": remote,
                         "descriptions": {**field_descriptions(local, info), **field_descriptions(remote, info)}})
    changes = differences(response_parameters(config), response_parameters(cloud))
    if changes:
        rows.append({"section": "response", "id": "__response__", "name": "", "title": "响应参数",
                     "kind": "changed", "changes": changes, "localExists": True, "cloudExists": True,
                     "local": response_parameters(config), "cloud": response_parameters(cloud),
                     "localDocument": response_parameters(config), "cloudDocument": response_parameters(cloud),
                     "descriptions": {**field_descriptions(response_parameters(config), response=True),
                                      **field_descriptions(response_parameters(cloud), response=True)}})
    return {"items": rows, "summary": {kind: sum(row["kind"] == kind for row in rows)
            for kind in ("added", "removed", "changed")},
            "requiresFullChoice": not config or config.get("hash_used", "djb2") != cloud.get("hash_used", "djb2")}


def select_config(config, cloud, review, value):
    default = value.get("defaultChoice")
    if default not in ("local", "cloud") or not isinstance(value.get("choices", []), list):
        raise ValueError("请选择本地或云端配置")
    identities = {(row["section"], row["id"]) for row in review["items"]}
    choices = {}
    for item in value.get("choices", []):
        if not isinstance(item, dict) or not isinstance(item.get("section"), str) or not isinstance(item.get("id"), str):
            raise ValueError("配置选择标识无效")
        identity = item["section"], item["id"]
        if identity not in identities or identity in choices or item.get("choice") not in ("local", "cloud"):
            raise ValueError("配置选择无效或重复")
        choices[identity] = item["choice"]
    selected = {identity for identity in identities if choices.get(identity, default) == "cloud"}
    if review["requiresFullChoice"] and selected and selected != identities:
        raise ValueError("配置名称格式已变化，请统一选择本地或云端配置")
    if selected == identities and (identities or default == "cloud"):
        return copy.deepcopy(cloud), [], True
    if not selected:
        return None, [], False
    merged = copy.deepcopy(config)
    if ("response", "__response__") in selected:
        merged = {**{key: copy.deepcopy(value) for key, value in cloud.items() if key not in SECTIONS},
                  **{section: merged.get(section, {}) for section in SECTIONS}}
    cloud_rules = []
    for section, rule_id in selected:
        if section == "response":
            continue
        target = merged.setdefault(section, {})
        if rule_id in cloud[section]:
            target[rule_id] = copy.deepcopy(cloud[section][rule_id])
        else:
            target.pop(rule_id, None)
        cloud_rules.append((section, rule_id))
    merged.pop("full_checksum", None)
    merged.pop("is_delta", None)
    merged["has_updates"] = True
    merged["time"] = cloud.get("time", merged.get("time"))
    return merged, cloud_rules, False
