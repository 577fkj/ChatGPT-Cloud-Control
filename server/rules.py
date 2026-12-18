import json
from pathlib import Path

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


def load_catalog(path: Path):
    if not path.exists():
        return {"schemaVersion": 1, "version": "local", "rules": []}
    return validate_catalog(json.loads(path.read_text(encoding="utf-8-sig")))


def validate_catalog(document):
    if not isinstance(document, dict) or document.get("schemaVersion") != 1 or not isinstance(document.get("version"), str):
        raise ValueError("规则目录需要 schemaVersion: 1 和字符串 version")
    if not isinstance(document.get("rules"), list) or len(document["rules"]) > 20000:
        raise ValueError("规则目录的 rules 格式无效")
    identities = set()
    for row in document["rules"]:
        if not isinstance(row, dict) or row.get("section") not in SECTIONS or not isinstance(row.get("id"), str):
            raise ValueError("规则目录中的 section 或 id 无效")
        identity = (row["section"], row["id"])
        if identity in identities:
            raise ValueError("规则目录包含重复 ID")
        identities.add(identity)
        for key in ("name", "title", "description", "confidence"):
            if key in row and not isinstance(row[key], str):
                raise ValueError(f"规则目录中的 {key} 必须为字符串")
        if row.get("confidence", "unresolved") not in ("confirmed", "parameters", "source", "unresolved"):
            raise ValueError("规则目录中的 confidence 无效")
        if "defaultEnabled" in row and (row["section"] != "feature_gates" or type(row["defaultEnabled"]) is not bool):
            raise ValueError("defaultEnabled 仅适用于功能开关且必须为布尔值")
        fields = row.get("parameters", [])
        if not isinstance(fields, list) or any(not isinstance(field, dict) or
                not isinstance(field.get("path"), list) or any(not isinstance(key, str) for key in field["path"]) or
                "description" in field and not isinstance(field["description"], str) for field in fields):
            raise ValueError("parameters 必须包含字符串 path 数组及可选的 description 字符串")
        candidates = row.get("candidateNames", [])
        if not isinstance(candidates, list) or any(not isinstance(name, str) for name in candidates):
            raise ValueError("candidateNames 必须为字符串数组")
        sources = row.get("source", [])
        if not isinstance(sources, list) or any(not isinstance(source, dict) or
                not isinstance(source.get("file"), str) or not isinstance(source.get("offset"), int) or
                not isinstance(source.get("summary", source.get("snippet")), str) for source in sources):
            raise ValueError("source 必须包含 file、offset 和 summary")
    return document


def rule_rows(config, overrides, catalog):
    effective = apply_overrides(config, overrides)
    metadata = {(r["section"], r["id"]): r for r in catalog["rules"]}
    changed = {(r["section"], r["id"], tuple(r["path"])) for r in overrides}
    rows = []
    for section in SECTIONS:
        for rule_id, raw in config.get(section, {}).items():
            info = metadata.get((section, rule_id), {})
            current = effective[section][rule_id]["value"]
            fields = parameters(current)
            originals = {tuple(p["path"]): p["value"] for p in parameters(raw["value"])}
            for field in fields:
                field["original"] = originals[tuple(field["path"])]
                field["overridden"] = any(s == section and rid == rule_id and
                    tuple(field["path"])[:len(path)] == path for s, rid, path in changed)
            rows.append({"section": section, "id": rule_id, "name": info.get("name", ""),
                         "title": info.get("title", ""), "description": info.get("description", ""),
                         "confidence": info.get("confidence", "unresolved"), "source": info.get("source", []),
                         "version": raw.get("version"), "ruleId": raw.get("rule_id"),
                         "parameters": fields, "value": current, "original": raw["value"],
                         "overridden": any(s == section and rid == rule_id for s, rid, _ in changed),
                         "candidateNames": info.get("candidateNames", [])})
    return rows
