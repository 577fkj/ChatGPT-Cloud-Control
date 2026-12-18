"""Keep rule documentation and source summaries without embedding client source."""
import argparse
import json
import sqlite3
from pathlib import Path


def source_summary(source):
    result = {key: source[key] for key in ("file", "offset", "offsetUnit", "module") if key in source}
    if source.get("summary"):
        summary = source["summary"]
    elif source.get("path"):
        summary = "读取参数 " + ".".join(source["path"])
    elif source.get("feature"):
        summary = "关联功能 " + source["feature"]
    elif source.get("fields"):
        summary = "配置标识属性表：" + "、".join(list(source["fields"])[:5])
    elif source.get("method"):
        summary = "调用 " + source["method"] + "(" + source.get("id", "") + ")"
    else:
        summary = "客户端引用此配置"
    result["summary"] = summary[:180]
    return result


def compact_rule(row):
    result = dict(row)
    result["source"] = [source_summary(source) for source in row.get("source", [])[:2]]
    result["parameters"] = []
    for field in row.get("parameters", []):
        if not (field.get("description") or field.get("clientRead") or "clientDefault" in field):
            continue
        field = dict(field)
        field.pop("clientObjectRead", None)
        if field.get("source"):
            field["source"] = [source_summary(field["source"][0])]
        result["parameters"].append(field)
    for key in ("name", "title", "description", "parameters", "source", "featureKeys", "candidateNames"):
        if not result.get(key):
            result.pop(key, None)
    return result


def compact_catalog(document):
    return {**document, "rules": [compact_rule(row) for row in document["rules"]]}


def compact_analysis(document):
    result = dict(document)
    result["rules"] = []
    for row in document["rules"]:
        row = compact_rule(row)
        row.pop("parameters", None)
        result["rules"].append(row)
    result["outsideConfiguration"] = []
    for row in document.get("outsideConfiguration", []):
        row = dict(row)
        row["source"] = [source_summary(source) for source in row.get("source", [])[:2]]
        row["parameterReads"] = [{**read, "source": source_summary(read["source"])}
                                 for read in row.get("parameterReads", [])]
        result["outsideConfiguration"].append(row)
    return result


def compact_observations(document):
    result = dict(document)
    for group in ("clientCalls", "numericIdReferences"):
        result[group] = {name: [source_summary({**rows[0], "summary": "客户端调用 " + name})]
                         for name, rows in document.get(group, {}).items() if rows}
    result["encodingSource"] = [source_summary({**source, "summary": "请求体使用 Base64 编码后反转字符串"})
                                for source in document.get("encodingSource", [])]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=Path("rules"))
    parser.add_argument("--database", type=Path)
    options = parser.parse_args()
    documents = {}
    for filename, transform in (("catalog.json", compact_catalog), ("client-analysis.json", compact_analysis),
                                ("client-observations.json", compact_observations)):
        path = options.directory / filename
        before = path.stat().st_size
        document = transform(json.loads(path.read_text(encoding="utf-8")))
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        documents[filename] = document
        print(json.dumps({"file": filename, "before": before, "after": path.stat().st_size}))
    if options.database:
        with sqlite3.connect(options.database) as db:
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES ('catalog',?)",
                       (json.dumps(documents["catalog.json"], ensure_ascii=False),))
