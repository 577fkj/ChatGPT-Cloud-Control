import json
from pathlib import Path

import pytest

from server.presets import (apply_version_preset, effective_presets, load_version_features, preset_defaults,
                            preset_summary, rules_for_version)
from server.protocol import apply_overrides, validate_config

ROOT = Path(__file__).resolve().parent.parent
VERSION = "26.1218.91558"
DEFAULT_FEATURES = {
    "update_required": False,
    "ads": False,
    "disable_client_update": True,
    "disable_auto_download": True,
    "backend_appcast": False,
    "reporting": False,
    "idle_auto_update": False,
    "codex_app_serial_number": False,
    "lenovo_preload_reward_device_serial": False,
    "background_paginated_rollout_migration": True,
    "multi_agent_mode": True,
    "api_key_model_discovery": True,
    "isGpuTearingDebugEnabled": True,
    "debug_skydive_composer": True,
    "experimental_features": True,
    "isComputerUseGateEnabled": True,
}
FEATURE_IDS = {
    "update_required": ["2929582856"],
    "ads": ["665873859"],
    "disable_client_update": ["2958834185"],
    "disable_auto_download": ["3079718369"],
    "backend_appcast": ["4263582812"],
    "reporting": ["2533914996"],
    "idle_auto_update": ["codex_desktop_idle_updates_default_on"],
    "codex_app_serial_number": ["codex-app-serial-number"],
    "lenovo_preload_reward_device_serial": ["lenovo_preload_reward_device_serial"],
    "background_paginated_rollout_migration": ["218512289"],
    "multi_agent_mode": ["1186680773"],
    "api_key_model_discovery": ["3599582195"],
    "isGpuTearingDebugEnabled": ["2423536643"],
    "debug_skydive_composer": ["1240807495"],
    "experimental_features": ["2106641128"],
    "isComputerUseGateEnabled": ["1506311413"],
}


def version_data():
    return load_version_features(ROOT / "rules" / "versions")[VERSION]


def cloud_config():
    defaults = preset_defaults({VERSION: version_data()})
    config = {"feature_gates": {}, "dynamic_configs": {}, "layer_configs": {}, "hash_used": "djb2", "time": 12345}
    for feature, ids in FEATURE_IDS.items():
        for rule_id in ids:
            config["feature_gates"][rule_id] = {"name": rule_id, "value": not defaults[feature]}
    config["dynamic_configs"]["202"] = {"name": "202", "value": {
        "telemetry_enabled": True, "experiment_enabled": False, "debugger_preview_enabled": False,
        "test_dummy": False, "suppress_ads": False, "ads": {"enabled": True},
    }}
    return config


def test_bundled_version_contains_full_inventory_and_unique_features():
    rules = version_data()
    assert len(rules) > 5000
    features = [rule["feature"] for rule in rules if rule["feature"]]
    assert features
    assert len(features) == len(set(features))
    assert preset_defaults({VERSION: rules}) == DEFAULT_FEATURES
    assert all(isinstance(rule["feature"], str) and isinstance(rule["name"], str)
               for rule in rules)
    assert all("default" not in rule for rule in rules
               if rule["id"] in {"1240807495", "1506311413", "2106641128", "2423536643"})
    assert any(rule["feature"].startswith("rule:") for rule in rules)


def test_unmapped_preset_is_shared_across_versions():
    feature = "rule:dynamic_configs:145031277"
    features = {
        "26.10": [{"section": "dynamic_configs", "id": "145031277", "feature": feature, "name": ""}],
        "26.20": [{"section": "dynamic_configs", "id": "145031277", "feature": feature, "name": ""}],
    }
    presets = {feature: {"enabled": True}}
    for version in features:
        config = {"feature_gates": {}, "dynamic_configs": {
            "145031277": {"name": "145031277", "value": {"enabled": False}}
        }, "layer_configs": {}}
        result = apply_version_preset(config, version, None, features, presets)
        assert result["dynamic_configs"]["145031277"]["value"] == {"enabled": True}


@pytest.mark.parametrize("version", [VERSION, VERSION + ".0"])
def test_version_preset_overwrites_cloud_values(version):
    features = {VERSION: version_data()}
    presets = preset_defaults(features)
    result = apply_version_preset(cloud_config(), version, None, features, presets)
    assert validate_config(result) is result
    for feature, ids in FEATURE_IDS.items():
        for rule_id in ids:
            assert result["feature_gates"][rule_id]["value"] is presets[feature]
    assert result["feature_gates"]["2423536643"]["value"] is True
    assert result["feature_gates"]["1240807495"]["value"] is True
    assert result["feature_gates"]["2106641128"]["value"] is True
    assert result["feature_gates"]["1506311413"]["value"] is True
    assert result["dynamic_configs"]["202"]["value"] == {
        "telemetry_enabled": False, "experiment_enabled": True, "debugger_preview_enabled": True,
        "test_dummy": True, "suppress_ads": True, "ads": {"enabled": False},
    }


def test_preset_overrides_and_summary_group_single_and_shared_versions():
    features = {VERSION: version_data()}
    overrides = {"ads": True, "custom": {"enabled": True}}
    presets = effective_presets(features, overrides)
    assert presets["ads"] is True
    assert presets["custom"] == {"enabled": True}
    summary = preset_summary(features, overrides)
    assert summary["shared"] == []
    assert [row["version"] for row in summary["versions"]] == [VERSION]
    group = next(row for row in summary["versions"][0]["features"] if row["feature"] == "ads")
    assert group["name"] == "广告展示"
    assert group["value"] is True and group["overridden"] is True

    second = {
        "26.20": [
            {"section": "feature_gates", "id": "1", "feature": "ads", "name": "广告展示", "default": False},
            {"section": "feature_gates", "id": "2", "feature": "only_new", "name": "新功能", "default": True},
        ],
    }
    shared = preset_summary({VERSION: version_data(), **second}, {})
    assert any(row["feature"] == "ads" for row in shared["shared"])
    only = next(row for row in shared["versions"] if row["version"] == "26.20")
    assert any(group["feature"] == "only_new" for group in only["features"])


def test_version_without_presets_still_uses_catalog_names():
    config = {"feature_gates": {"1": {"name": "codex_ads_enabled", "value": True},
                                "2": {"name": "codex_rollout_feature", "value": False},
                                "3": {"name": "codex_debug_panel", "value": False}},
              "dynamic_configs": {}, "layer_configs": {}}
    catalog = {"rules": [
        {"section": "feature_gates", "id": "1", "name": "ads_enabled"},
        {"section": "feature_gates", "id": "2", "featureKeys": ["rolloutFeature"]},
        {"section": "feature_gates", "id": "3", "title": "调试面板"},
    ]}
    result = apply_version_preset(config, "26.99.1", catalog, {}, {})
    assert result["feature_gates"]["1"]["value"] is False
    assert result["feature_gates"]["2"]["value"] is True
    assert result["feature_gates"]["3"]["value"] is True


def test_missing_version_uses_nearest_rules():
    features = {
        "26.10": [{"section": "feature_gates", "id": "10", "feature": "ads", "name": "", "default": False}],
        "26.12": [{"section": "feature_gates", "id": "12", "feature": "ads", "name": "", "default": False}],
    }
    config = {"feature_gates": {"10": {"name": "10", "value": True}, "12": {"name": "12", "value": True}},
              "dynamic_configs": {}, "layer_configs": {}}
    presets = preset_defaults(features)
    assert [rule["id"] for rule in rules_for_version(features, "26.11")] == ["12"]
    result = apply_version_preset(config, "26.11", None, features, presets)
    assert result["feature_gates"]["12"]["value"] is False
    assert result["feature_gates"]["10"]["value"] is True
    assert [rule["id"] for rule in rules_for_version(features, "26.9")] == ["10"]
    assert rules_for_version(features, "") == []


def test_manual_overrides_take_precedence_over_preset():
    features = {VERSION: version_data()}
    presets = preset_defaults(features)
    preset = apply_version_preset(cloud_config(), VERSION, None, features, presets)
    manual = apply_overrides(preset, [
        {"section": "feature_gates", "id": "665873859", "path": [], "value": True},
        {"section": "dynamic_configs", "id": "202", "path": ["telemetry_enabled"], "value": True},
    ])
    assert manual["feature_gates"]["665873859"]["value"] is True
    assert manual["dynamic_configs"]["202"]["value"]["telemetry_enabled"] is True
    assert preset["feature_gates"]["665873859"]["value"] is False


def test_version_files_validate_schema_features_and_defaults(tmp_path):
    (tmp_path / "26.10.json").write_text(json.dumps({
        "schemaVersion": 3, "version": "26.10", "rules": [],
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        load_version_features(tmp_path)

    (tmp_path / "26.10.json").write_text(json.dumps({
        "schemaVersion": 4, "version": "26.10",
        "rules": [{"section": "feature_gates", "id": "1", "feature": "same", "name": ""},
                  {"section": "feature_gates", "id": "2", "feature": "same", "name": ""}],
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        load_version_features(tmp_path)

    (tmp_path / "26.10.json").write_text(json.dumps({
        "schemaVersion": 4, "version": "26.10",
        "rules": [{"section": "feature_gates", "id": "1", "feature": "ads", "name": "", "default": 1}],
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        load_version_features(tmp_path)

    (tmp_path / "26.10.json").write_text(json.dumps({
        "schemaVersion": 4, "version": "26.10",
        "rules": [{"section": "feature_gates", "id": "1", "feature": "", "name": "", "default": False}],
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        load_version_features(tmp_path)


