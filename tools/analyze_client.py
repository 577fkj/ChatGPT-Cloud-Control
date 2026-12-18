"""Extract initialize protocol observations and rule metadata from local captures and ASAR files."""
import argparse
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.protocol import read_har, SECTIONS
from server.rules import parameters
from tools.compact_rules import compact_catalog, compact_observations

CALL = re.compile(r'(?:checkGate|getFeatureGate|getLayer|getDynamicConfig|getExperiment)\(["\']([^"\']+)["\']\s*(?=[,)])')
NUMERIC_REFERENCE = re.compile(r'(?P<quote>["\'])(?P<id>\d{1,10})(?P=quote)')


def asar_files(path):
    with path.open("rb") as stream:
        header = struct.unpack("<4I", stream.read(16))
        if header[3] > 64 * 1024 * 1024:
            raise ValueError("ASAR header exceeds size limit")
        tree = json.loads(stream.read(header[3]))
        offset = 8 + header[1]

        def walk(node, prefix=""):
            for name, entry in node.get("files", {}).items():
                filename = prefix + name
                if "files" in entry:
                    yield from walk(entry, filename + "/")
                elif filename.endswith((".js", ".mjs")) and not entry.get("unpacked") and "offset" in entry:
                    stream.seek(offset + int(entry["offset"]))
                    yield filename, stream.read(entry["size"]).decode("utf-8", errors="replace")
        yield from walk(tree)


def analyze(har_path, client_path, output):
    entry = read_har(har_path.read_bytes())[-1]
    config = entry["response"]
    if config is None:
        raise ValueError("HAR does not contain a complete response")
    observations = {}
    ids = {key for section in SECTIONS for key in config[section]}
    references = {}
    encoding_source = []
    for archive in (client_path / "resources" / "app.asar", client_path / "resources" / "webview.asar"):
        if not archive.exists():
            continue
        for filename, text in asar_files(archive):
            for match in NUMERIC_REFERENCE.finditer(text):
                rule_id = match.group("id")
                if rule_id not in ids:
                    continue
                hits = references.setdefault(rule_id, [])
                if len(hits) < 3:
                    hits.append({"file": f"{archive.name}/{filename}", "offset": match.start(), "offsetUnit": "codepoint",
                                 "kind": "numeric-literal", "snippet": text[max(0, match.start() - 140):match.end() + 220]})
            for match in CALL.finditer(text):
                name = match.group(1)
                hits = observations.setdefault(name, [])
                if len(hits) < 3:
                    hits.append({"file": f"{archive.name}/{filename}", "offset": match.start(), "offsetUnit": "codepoint",
                                 "snippet": text[max(0, match.start() - 90):match.end() + 140]})
            term = '.btoa(i).split("").reverse().join("")'
            at = text.find(term)
            if at >= 0:
                encoding_source.append({"file": f"{archive.name}/{filename}", "offset": at, "offsetUnit": "codepoint",
                                        "snippet": text[max(0, at - 160):at + 250]})
    document = {"schemaVersion": 1, "version": "2026-12-19", "rules": []}
    for section in SECTIONS:
        for rule_id, row in config[section].items():
            name = row.get("name", "")
            known = not name.isdigit()
            item = {"section": section, "id": rule_id, "name": name if known else "", "title": "",
                    "confidence": "confirmed" if known else "unresolved", "description": "",
                    "parameters": [{k: v for k, v in p.items() if k != "value"} for p in parameters(row["value"])],
                    "source": list(observations.get(name, [])) if known else []}
            item["source"].extend(references.get(rule_id, []))
            if section == "feature_gates" and rule_id == "2200939124" and references.get(rule_id):
                item.update(title="分段选择控件样式", confidence="source")
            if isinstance(row["value"], dict):
                fields = set(row["value"])
                if {"memories", "codex_dream_memory", "feature_overrides"} <= fields:
                    item.update(title="Codex 记忆与功能覆盖", description="memories 控制本地记忆；codex_dream_memory 控制记忆整理；feature_overrides 包含其他功能覆盖参数。",
                                confidence="parameters", candidateNames=["codex_feature_overrides_exp_layer"],
                                source=item["source"] + observations.get("codex_feature_overrides_exp_layer", []))
                elif "codex-primary-runtime" in fields:
                    item.update(title="Codex 运行时与插件分发", confidence="parameters",
                                description="各参数包含插件或运行时的版本、平台与下载地址。")
                elif {"conversation_context_enabled", "chatgpt_streaming_dictation_model_name"} <= fields:
                    item.update(title="流式语音听写", confidence="parameters",
                                description="配置听写模型、语音活动检测、缓冲区及各平台的听写开关。")
                elif {"annotations_type", "comments_type"} <= fields:
                    item.update(title="标注与评论显示", confidence="parameters")
                if section == "layer_configs" and references.get(rule_id):
                    source_titles = {"3950229590": "付款界面与购买流程", "2485740912": "工作区加入入口",
                                     "4161245824": "图像编辑与图层", "3999575910": "首页与图像界面"}
                    if rule_id in source_titles:
                        item.update(title=source_titles[rule_id], confidence="source")
            document["rules"].append(item)
    output.mkdir(parents=True, exist_ok=True)
    document = compact_catalog(document)
    (output / "catalog.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    public = {"encoding": entry["encoding"], "requestFields": list(entry["decoded"]),
              "userFields": list(entry["decoded"]["user"]), "encodingSource": encoding_source,
              "counts": {section: len(config[section]) for section in SECTIONS},
              "clientCalls": observations, "ruleNameCoverage": sum(bool(r.get("name")) for r in document["rules"])}
    public["numericIdReferences"] = references
    public["namedClientCalls"] = sum(not name.isdigit() for name in observations)
    public = compact_observations(public)
    (output / "client-observations.json").write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"counts": public["counts"], "clientNames": len(observations),
                      "namedClientCalls": public["namedClientCalls"], "referencedIds": len(references),
                      "encodingImplementations": len(encoding_source)}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--har", type=Path, required=True)
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("rules"))
    options = parser.parse_args()
    analyze(options.har, options.client, options.output)
