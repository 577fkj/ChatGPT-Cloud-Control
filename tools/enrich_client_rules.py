"""Merge statically observed client readers and reviewed semantics into the rule catalog."""
import argparse
import copy
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.protocol import SECTIONS
from server.rules import parameters, validate_catalog
from tools.analyze_client import asar_files
from tools.compact_rules import compact_analysis, compact_catalog, source_summary

ROOT = Path(__file__).resolve().parent.parent
PAIR = re.compile(r'([A-Za-z_$][\w$]*):("(?:\\.|[^"\\])*")')
TABLE = re.compile(r'\{(?:[A-Za-z_$][\w$]*:"(?:\\.|[^"\\])*",?)+\}')
CANONICAL = re.compile(r'^(?:codex[-_]|chatgpt[-_]|dot_cua_|record_private_|meetings_|lenovo_)')
METADATA = {"name", "ruleID", "groupName", "details", "userID", "customIDs", "structure", "account_user_id"}


def source_record(row):
    return source_summary(row)


def distinct_sources(rows, limit=3):
    result, seen = [], set()
    for row in rows:
        identity = row["file"], row["offset"]
        if identity not in seen:
            seen.add(identity)
            result.append(source_record(row))
            if len(result) == limit:
                break
    return result


def paired_names(client):
    tables = defaultdict(list)
    for archive_name in ("app.asar", "webview.asar"):
        archive = client / "resources" / archive_name
        if not archive.exists():
            continue
        for filename, text in asar_files(archive):
            if "codex" not in text and not re.search(r'\{[A-Za-z_$][\w$]*:"\d{5,10}"', text):
                continue
            for match in TABLE.finditer(text):
                try:
                    fields = {name: json.loads(value) for name, value in PAIR.findall(match.group())}
                except json.JSONDecodeError:
                    continue
                if not fields or not (all(value.isdigit() for value in fields.values()) or
                                      all(CANONICAL.match(value) for value in fields.values())):
                    continue
                signature = tuple(sorted(fields))
                entry = {"fields": fields, "file": f"{archive_name}/{filename}", "offset": match.start(),
                         "offsetUnit": "codepoint", "snippet": match.group()}
                if not any(row["fields"] == fields for row in tables[signature]):
                    tables[signature].append(entry)
    names = defaultdict(list)
    for signature, rows in tables.items():
        numeric = [row for row in rows if all(value.isdigit() for value in row["fields"].values())]
        readable = [row for row in rows if all(CANONICAL.match(value) for value in row["fields"].values())]
        if len(readable) != 1 or len(numeric) != 1:
            continue
        for feature in signature:
            names[numeric[0]["fields"][feature]].append({"name": readable[0]["fields"][feature], "feature": feature,
                "mappingMethod": "matching-client-tables", "source": distinct_sources([numeric[0], readable[0]])})
    return names


def enrich(client, static_path, catalog_path, semantics_path, observations_path, output_path, database=None):
    static = json.loads(static_path.read_text(encoding="utf-8"))
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    semantics = json.loads(semantics_path.read_text(encoding="utf-8"))
    observations = json.loads(observations_path.read_text(encoding="utf-8"))
    named = paired_names(client)
    records = {(row["section"], row["id"]): row for row in catalog["rules"]}
    if database and database.exists():
        with sqlite3.connect(database) as db:
            rows = db.execute("SELECT key,value FROM settings WHERE key IN ('config','pendingReplay','catalog')").fetchall()
        stored = {key: json.loads(value) for key, value in rows}
        for document in (stored.get("config"), (stored.get("pendingReplay") or {}).get("config")):
            if document:
                for section in SECTIONS:
                    for rule_id, row in document[section].items():
                        records.setdefault((section, rule_id), {"section": section, "id": rule_id, "name": "", "title": "",
                            "description": "", "confidence": "unresolved", "source": [],
                            "parameters": [{key: value for key, value in field.items() if key != "value"} for field in parameters(row["value"])]})
        for row in (stored.get("catalog") or {}).get("rules", []):
            if (row["section"], row["id"]) in records:
                records[row["section"], row["id"]].update(row)
    calls, reads, mappings = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in static["calls"]:
        calls[row["section"], row["id"]].append(row)
    for row in static["parameterReads"]:
        if row["path"] and row["path"][0] not in METADATA and row["path"][0] != row["id"]:
            reads[row["section"], row["id"]].append(row)
    for row in static["mappings"]:
        if row["feature"] in semantics["features"]:
            mappings[row["section"], row["id"]].append(row)
    for row in static["associations"]:
        if row["feature"] not in semantics["features"]:
            continue
        identities = [identity for identity in set(records) | set(calls) if identity[1] == row["id"]]
        if len(identities) == 1:
            mappings[identities[0]].append(row)
    analyzed = []
    for identity, row in records.items():
        section, rule_id = identity
        for field in row.get("parameters", []):
            for key in ("clientRead", "clientDefault", "source", "clientObjectRead"):
                field.pop(key, None)
            if field.get("description", "").startswith("客户端读取此参数。"):
                field.pop("description", None)
        function_sources = list(mappings[identity])
        names = named.get(rule_id, [])
        canonical_names = {item["name"] for item in names}
        if len(canonical_names) == 1:
            row["name"] = next(iter(canonical_names))
            row["confidence"] = "confirmed"
            row["mappingMethod"] = "matching-client-tables"
            for mapping in names:
                if mapping["feature"] in semantics["features"] and not row.get("title"):
                    row["title"] = semantics["features"][mapping["feature"]]
                function_sources.extend(mapping["source"])
        features = list(dict.fromkeys(item["feature"] for item in mappings[identity] if "feature" in item))
        if features:
            row["featureKeys"] = features
            if not row.get("title"):
                row["title"] = semantics["features"][features[0]]
            if not row.get("description"):
                row["description"] = "客户端将此配置用于" + "、".join(dict.fromkeys(semantics["features"][feature] for feature in features)) + "。"
            if row["confidence"] != "confirmed":
                row["confidence"] = "source"
        reviewed = semantics["rules"].get(f"{section}/{rule_id}", {})
        if reviewed:
            name = reviewed.get("name")
            if not reviewed.get("requiresNamedSource") or observations["clientCalls"].get(name):
                row.update({key: value for key, value in reviewed.items() if key not in ("name", "requiresNamedSource")})
                if name:
                    row["name"] = name
                    row["mappingMethod"] = "matching-parameter-readers"
                    function_sources.extend(observations["clientCalls"][name])
                if row["confidence"] != "confirmed":
                    row["confidence"] = "source"
                function_sources.extend(reviewed.get("source", []))
        rule_name = row.get("name")
        actual_calls = calls[identity] + (calls[section, rule_name] if rule_name else [])
        actual_reads = reads[identity] + (reads[section, rule_name] if rule_name else [])
        row["clientReferenced"] = bool(actual_calls or function_sources)
        if actual_calls or function_sources:
            row["source"] = distinct_sources(function_sources + actual_calls + observations.get("numericIdReferences", {}).get(rule_id, []), 5)
        fields = {tuple(field["path"]): field for field in row.get("parameters", [])}
        grouped = defaultdict(list)
        for read in actual_reads:
            grouped[tuple(read["path"])].append(read)
        for field_path, field in fields.items():
            description = semantics["parameters"].get(field_path[-1] if field_path else "")
            if field_path and field_path[0] == "feature_overrides" and field_path[-1] in semantics["features"]:
                description = "覆盖" + semantics["features"][field_path[-1]] + "设置。"
            if description:
                field["description"] = description
        for field_path, readers in grouped.items():
            descendants = [field for existing, field in fields.items() if len(existing) > len(field_path) and existing[:len(field_path)] == field_path]
            for field in descendants:
                field["clientObjectRead"] = True
            targets = [fields.setdefault(field_path, {"path": list(field_path), "label": ".".join(field_path), "type": "object" if descendants else "unknown"})]
            for field in targets:
                field["clientRead"] = True
                field["source"] = distinct_sources(readers)
                defaults = [reader["default"] for reader in readers if "default" in reader]
                if defaults and all(type(value) is type(defaults[0]) and value == defaults[0] for value in defaults):
                    field["clientDefault"] = defaults[0]
                if not field.get("description"):
                    field["description"] = semantics["parameters"].get(field_path[-1]) or "客户端读取此参数。"
                    if "clientDefault" in field:
                        field["description"] += "缺省值为 " + json.dumps(field["clientDefault"], ensure_ascii=False) + "。"
        row["parameters"] = list(fields.values())
        if row["clientReferenced"] or actual_reads:
            analyzed.append({"section": section, "id": rule_id, "name": row.get("name", ""), "title": row.get("title", ""),
                "description": row.get("description", ""), "confidence": row["confidence"], "featureKeys": row.get("featureKeys", []),
                "source": copy.deepcopy(row.get("source", [])), "parameters": copy.deepcopy(row["parameters"])})
    catalog["rules"] = list(records.values())
    catalog["version"] = "2026-12-19-client-5"
    validate_catalog(catalog)
    known = set(records)
    outside = []
    for section, rule_id in sorted(set(calls) | set(mappings)):
        if (section, rule_id) in known or any(row.get("name") == rule_id and row["section"] == section for row in records.values()):
            continue
        names = named.get(rule_id, [])
        canonical_names = {item["name"] for item in names}
        feature_keys = list(dict.fromkeys([item["feature"] for item in mappings[section, rule_id]] +
                                         [item["feature"] for item in names if item["feature"] in semantics["features"]]))
        source = list(calls[section, rule_id]) + list(mappings[section, rule_id])
        for item in names:
            source.extend(item["source"])
        outside.append({"section": section, "id": rule_id,
            "name": next(iter(canonical_names)) if len(canonical_names) == 1 else rule_id if not rule_id.isdigit() else "",
            "title": semantics["features"].get(feature_keys[0], "") if feature_keys else "",
            "featureKeys": feature_keys, "presentInConfiguration": False,
            "confidence": "confirmed" if len(canonical_names) == 1 else "source" if feature_keys else "unresolved",
            "mappingMethod": "matching-client-tables" if len(canonical_names) == 1 else "client-feature-mapping" if feature_keys else "",
            "source": distinct_sources(source, 5),
            "parameterReads": [{key: read[key] for key in ("path", "default") if key in read} | {"source": source_record(read)}
                               for read in reads[section, rule_id]]})
    result = {"schemaVersion": 1, "clientVersion": "26.1212.5555.0", "filesScanned": static["filesScanned"],
        "modulesAnalyzed": static["modules"], "coverage": {"catalogRules": len(records), "clientReferencedRules": len(analyzed),
        "clientCallSites": len(static["calls"]), "clientRuleIdentifiers": len({(row["section"], row["id"]) for row in static["calls"]}),
        "clientFunctionalRules": sum(bool(row.get("title") or row.get("description")) for row in analyzed),
        "namedRules": sum(bool(row.get("name")) for row in records.values()),
        "functionalRules": sum(bool(row.get("title") or row.get("description")) for row in records.values()),
        "parametersWithDescriptions": sum(bool(field.get("description")) for row in records.values() for field in row["parameters"]),
        "parametersWithFunctionalDescriptions": sum(bool(field.get("description")) and not field["description"].startswith("客户端读取此参数。")
                                                  for row in records.values() for field in row["parameters"]),
        "clientParameterReads": sum(bool(field.get("clientRead")) for row in records.values() for field in row["parameters"]),
        "parametersWithClientDefaults": sum("clientDefault" in field for row in records.values() for field in row["parameters"]),
        "namedRulesOutsideConfiguration": sum(bool(row["name"]) for row in outside),
        "functionalRulesOutsideConfiguration": sum(bool(row["title"]) for row in outside),
        "rulesOutsideConfiguration": len(outside)}, "rules": analyzed, "outsideConfiguration": outside}
    catalog = compact_catalog(catalog)
    result = compact_analysis(result)
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if database:
        with sqlite3.connect(database) as db:
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES ('catalog',?)", (json.dumps(catalog, ensure_ascii=False),))
    print(json.dumps(result["coverage"], ensure_ascii=False))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--static", type=Path, default=ROOT / ".scratch/client-static.json")
    parser.add_argument("--database", type=Path)
    options = parser.parse_args()
    enrich(options.client, options.static, ROOT / "rules/catalog.json", ROOT / "rules/client-semantics.json",
           ROOT / "rules/client-observations.json", ROOT / "rules/client-analysis.json", options.database)
