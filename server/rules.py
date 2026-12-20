from .protocol import SECTIONS, apply_overrides


def parameters(value, path=None):
    path = [] if path is None else path
    if isinstance(value, dict) and value:
        result = []
        for key, item in value.items():
            result.extend(parameters(item, path + [key]))
        return result
    kind = ("boolean" if type(value) is bool else "number" if type(value) in (int, float)
            else "string" if isinstance(value, str) else "array" if isinstance(value, list)
            else "object" if isinstance(value, dict) else "null")
    return [{"path": path, "label": ".".join(path) or "value", "type": kind, "value": value}]


def rule_rows(config, overrides, rules):
    effective = apply_overrides(config, overrides)
    metadata = {(rule["section"], rule["id"]): rule for rule in rules}
    changed = {(rule["section"], rule["id"], tuple(rule["path"])) for rule in overrides}
    rows = []
    for section in SECTIONS:
        for rule_id, raw in config.get(section, {}).items():
            info = metadata.get((section, rule_id), {})
            current = effective[section][rule_id]["value"]
            fields = parameters(current)
            originals = {tuple(parameter["path"]): parameter["value"] for parameter in parameters(raw["value"])}
            for field in fields:
                field["original"] = originals[tuple(field["path"])]
                field["overridden"] = any(s == section and rid == rule_id and
                    tuple(field["path"])[:len(path)] == path for s, rid, path in changed)
            name = info.get("name", "")
            rows.append({"section": section, "id": rule_id, "name": name, "title": name,
                         "description": "", "confidence": "confirmed" if name else "unresolved", "source": [],
                         "version": raw.get("version"), "ruleId": raw.get("rule_id"),
                         "parameters": fields, "value": current, "original": raw["value"],
                         "overridden": any(s == section and rid == rule_id for s, rid, _ in changed),
                         "candidateNames": [], "feature": info.get("feature", ""), "featureName": name})
    return rows
