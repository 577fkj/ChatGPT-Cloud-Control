import json
import struct
import subprocess
from pathlib import Path

import pytest

from tools.analyze_client import analyze, asar_files
from tools.enrich_client_rules import enrich, paired_names
from test_service import har


ROOT = Path(__file__).resolve().parent.parent


def write_asar(path, source):
    data = source.encode("utf-8")
    header = json.dumps({"files": {"bundle.js": {"offset": "0", "size": len(data)}}}).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<4I", 4, len(header) + 8, len(header) + 4, len(header)) + header + data)


def test_asar_analysis_collects_rule_references(tmp_path):
    client = tmp_path / "client"
    resources = client / "resources"
    resources.mkdir(parents=True)
    source = b'client.checkGate("101"); client.getLayer("named-layer");'
    header = json.dumps({"files": {"bundle.js": {"offset": "0", "size": len(source)}}}).encode()
    archive = resources / "app.asar"
    archive.write_bytes(struct.pack("<4I", 4, len(header) + 8, len(header) + 4, len(header)) + header + source)
    assert list(asar_files(archive)) == [("bundle.js", source.decode())]
    capture = tmp_path / "capture.har"
    capture.write_bytes(har())
    output = tmp_path / "rules"
    analyze(capture, client, output)
    observations = json.loads((output / "client-observations.json").read_text(encoding="utf-8"))
    assert "named-layer" in observations["clientCalls"]
    assert observations["counts"]["feature_gates"] == 1
    assert observations["numericIdReferences"]["101"][0]["summary"]
    assert "snippet" not in observations["numericIdReferences"]["101"][0]
    catalog = json.loads((output / "catalog.json").read_text(encoding="utf-8"))
    assert catalog["rules"][0]["id"] == "101"
    assert catalog["rules"][0]["source"][0]["summary"]
    assert "snippet" not in catalog["rules"][0]["source"][0]


def test_static_scanner_resolves_wrappers_defaults_and_lexical_scopes(tmp_path):
    client = tmp_path / "client"
    source = '''const emoji="😀"; const modules={
      SDK:function(e,t,n){n.d(t,{K:()=>gate,X:()=>layer});
        function gate(id){return client.checkGate(id)} function layer(id){return client.getLayer(id)}},
      Constants:function(e,t,n){n.d(t,{A:()=>A});const A={known:"12345678"}},
      UI:function(e,t,n){n.d(t,{run:()=>run});var sdk=n("SDK"),constants=n("Constants");
        const top=client.getLayer("87654321");
        function run(){const cfg=client.getDynamicConfig("23456789");
          cfg.get("enabled",!1);cfg.get("ratio",1.5);
          const layer=(0,sdk.X)("34567890");layer.get("memories",true);
          client.getLayer(condition?"plus":"v2");
          return {feature:(0,sdk.K)(constants.A.known)}}
        function shadow(top,sdk){top.get("bad",0);return (0,sdk.K)("45678901")}
        function block(){const cfg=client.getDynamicConfig("56789012");
          {const cfg=client.getDynamicConfig("67890123");cfg.get("inner",2)}cfg.get("outer",3)}
        throw new Error("client code must not execute");}};'''
    write_asar(client / "resources/app.asar", source)
    output = tmp_path / "static.json"
    subprocess.run(["node", str(ROOT / "tools/inspect_client.mjs"), str(client), str(output)],
                   check=True, capture_output=True, text=True, timeout=60)
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["parseErrors"] == []
    assert {row["id"] for row in result["calls"]} == {"12345678", "23456789", "34567890", "87654321", "56789012", "67890123"}
    readers = {(row["id"], tuple(row["path"])): row for row in result["parameterReads"]}
    assert readers["23456789", ("enabled",)]["default"] is False
    assert readers["23456789", ("ratio",)]["default"] == 1.5
    assert readers["34567890", ("memories",)]["default"] is True
    assert ("56789012", ("outer",)) in readers
    assert ("67890123", ("inner",)) in readers
    assert all(row["path"] != ["bad"] for row in readers.values())
    call = next(row for row in result["calls"] if row["id"] == "23456789")
    assert call["offsetUnit"] == "utf16"
    assert call["offset"] == len(source[:source.index('client.getDynamicConfig("23456789")')].encode("utf-16-le")) // 2


@pytest.mark.parametrize("conflict", [False, True])
def test_matching_tables_require_unique_correspondence(tmp_path, conflict):
    client = tmp_path / "client"
    write_asar(client / "resources/app.asar", 'const a={first:"codex-first",second:"codex-second"};')
    source = 'const a={first:"12345678",second:"23456789"};'
    if conflict:
        source += 'const b={first:"34567890",second:"45678901"};'
    write_asar(client / "resources/webview.asar", source)
    names = paired_names(client)
    if conflict:
        assert not names
    else:
        assert names["12345678"][0]["name"] == "codex-first"
        assert names["23456789"][0]["name"] == "codex-second"
        assert names["12345678"][0]["source"][0]["offsetUnit"] == "codepoint"


def test_enrichment_preserves_metadata_and_groups_object_reads(tmp_path):
    client = tmp_path / "client"
    write_asar(client / "resources/app.asar", 'const a={known:"codex-known",absent:"codex-absent"};')
    write_asar(client / "resources/webview.asar", 'const a={known:"12345678",absent:"23456789"};')
    source = {"file": "webview.asar/bundle.js", "offset": 0, "offsetUnit": "utf16", "snippet": "read"}
    static = {"filesScanned": 2, "modules": 1,
        "calls": [{"section": "layer_configs", "id": "12345678", **source},
                  {"section": "feature_gates", "id": "23456789", **source}],
        "parameterReads": [{"section": "layer_configs", "id": "12345678", "path": ["settings"], "default": {}, **source}],
        "mappings": [], "associations": []}
    catalog = {"schemaVersion": 1, "version": "test", "rules": [{"section": "layer_configs", "id": "12345678",
        "title": "用户标题", "description": "用户说明", "confidence": "unresolved", "userMetadata": {"tag": "keep"},
        "parameters": [{"path": ["settings", "enabled"], "type": "boolean", "description": "用户参数说明"}]}]}
    semantics = {"features": {"known": "已知功能", "absent": "未下发功能"}, "rules": {}, "parameters": {}}
    files = {name: tmp_path / f"{name}.json" for name in ("static", "catalog", "semantics", "observations", "analysis")}
    for name, document in (("static", static), ("catalog", catalog), ("semantics", semantics),
                           ("observations", {"clientCalls": {}, "numericIdReferences": {}})):
        files[name].write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    enrich(client, files["static"], files["catalog"], files["semantics"], files["observations"], files["analysis"])
    first = json.loads(files["catalog"].read_text(encoding="utf-8"))
    enrich(client, files["static"], files["catalog"], files["semantics"], files["observations"], files["analysis"])
    assert json.loads(files["catalog"].read_text(encoding="utf-8")) == first
    row = first["rules"][0]
    assert row["name"] == "codex-known"
    assert row["description"] == "用户说明"
    assert row["title"] == "用户标题"
    assert row["userMetadata"] == {"tag": "keep"}
    leaf, parent = row["parameters"]
    assert leaf["description"] == "用户参数说明"
    assert "clientObjectRead" not in leaf and not leaf.get("clientRead")
    assert all("summary" in source and "snippet" not in source for source in row["source"])
    assert parent["clientRead"] is True and parent["clientDefault"] == {}
    result = json.loads(files["analysis"].read_text(encoding="utf-8"))
    assert result["coverage"]["clientParameterReads"] == 1
    assert result["outsideConfiguration"][0]["name"] == "codex-absent"
    assert result["outsideConfiguration"][0]["title"] == "未下发功能"
    assert result["outsideConfiguration"][0]["presentInConfiguration"] is False
