import json
from pathlib import Path

import pytest

from server.presets import (apply_version_preset, load_preset_document, load_version_features,
                            preset_group_summary, rules_for_version, validate_preset_document)
from server.protocol import apply_overrides, validate_config

ROOT = Path(__file__).resolve().parent.parent
VERSION = "26.1218.91558"
FEATURE_IDS = {
    "update_required": "2929582856",
    "ads": "665873859",
    "disable_client_update": "2958834185",
    "disable_auto_download": "3079718369",
    "backend_appcast": "4263582812",
    "reporting": "2533914996",
    "idle_auto_update": "codex_desktop_idle_updates_default_on",
    "codex_app_serial_number": "codex-app-serial-number",
    "lenovo_preload_reward_device_serial": "lenovo_preload_reward_device_serial",
    "background_paginated_rollout_migration": "218512289",
    "multi_agent_mode": "1186680773",
    "api_key_model_discovery": "3599582195",
    "isGpuTearingDebugEnabled": "2423536643",
    "debug_skydive_composer": "1240807495",
    "experimental_features": "2106641128",
    "isComputerUseGateEnabled": "1506311413",
}


def version_data():
    return load_version_features(ROOT / "rules" / "versions")[VERSION]


def cloud_document(features):
    return load_preset_document(ROOT / "rules" / "presets.json", features)


def empty_document():
    return {"schemaVersion": 1, "version": "local", "groups": []}


def cloud_config():
    document = cloud_document({VERSION: version_data()})
    values = {item["feature"]: item["value"] for group in document["groups"] for item in group["items"]}
    config = {"feature_gates": {}, "dynamic_configs": {}, "layer_configs": {}, "hash_used": "djb2", "time": 12345}
    for feature, rule_id in FEATURE_IDS.items():
        config["feature_gates"][rule_id] = {"name": rule_id, "value": not values.get(feature, False)}
    config["dynamic_configs"]["202"] = {"name": "202", "value": {
        "telemetry_enabled": True, "experiment_enabled": False, "debugger_preview_enabled": False,
        "test_dummy": False, "suppress_ads": False, "ads": {"enabled": True},
    }}
    return config


def test_bundled_version_contains_full_inventory_and_unique_features():
    rules = version_data()
    assert len(rules) > 5000
    features = [rule["feature"] for rule in rules if rule["feature"]]
    assert len(features) == len(set(features))
    assert all(isinstance(rule["feature"], str) and isinstance(rule["name"], str) for rule in rules)
    assert any(rule["feature"].startswith("rule:") for rule in rules)
    groups = cloud_document({VERSION: rules})["groups"]
    assert [group["name"] for group in groups] == ["禁用上报", "启用测试功能", "禁用更新", "禁用负优化"]
    older = load_version_features(ROOT / "rules" / "versions")["26.1215.5372"]
    older_by_id = {(rule["section"], rule["id"]): rule for rule in older}
    assert all(
        rule["feature"] == older_by_id[(rule["section"], rule["id"])]["feature"]
        for rule in rules
        if (rule["section"], rule["id"]) in older_by_id
    )


@pytest.mark.parametrize("version", [VERSION, VERSION + ".0"])
def test_bundled_groups_apply_to_version_config(version):
    features = {VERSION: version_data()}
    result = apply_version_preset(cloud_config(), version, features, {
        "cloud": cloud_document(features), "local": empty_document(),
    })
    assert validate_config(result) is result
    assert result["feature_gates"]["2533914996"]["value"] is False
    assert result["feature_gates"]["codex-app-skydive"]["value"] is True
    assert result["feature_gates"]["2106641128"]["value"] is True
    assert result["feature_gates"]["2958834185"]["value"] is True
    assert result["dynamic_configs"]["202"]["value"] == {
        "telemetry_enabled": False, "experiment_enabled": True, "debugger_preview_enabled": True,
        "test_dummy": True, "suppress_ads": True, "ads": {"enabled": False},
    }


def test_group_and_item_states_restore_original_values_independently():
    features = {VERSION: version_data()}
    groups = {"cloud": cloud_document(features), "local": empty_document()}
    config = cloud_config()
    inactive = apply_version_preset(config, VERSION, features, groups, {
        "cloud": {
            "disable-reporting": {"enabled": False},
            "enable-testing": {"items": {"experimental_features": False}},
        }
    })
    assert inactive["feature_gates"]["2533914996"]["value"] is True
    assert inactive["feature_gates"]["2106641128"]["value"] is False
    assert inactive["feature_gates"]["1240807495"]["value"] is True


def test_local_groups_override_cloud_groups_and_can_be_disabled():
    features = {VERSION: version_data()}
    groups = {
        "cloud": cloud_document(features),
        "local": {"schemaVersion": 1, "version": "local", "groups": [{
            "id": "custom", "name": "自定义", "items": [{"feature": "ads", "value": True}],
        }]},
    }
    config = cloud_config()
    config["feature_gates"]["665873859"]["value"] = False
    active = apply_version_preset(config, VERSION, features, groups)
    inactive = apply_version_preset(config, VERSION, features, groups, {"local": {"custom": {"enabled": False}}})
    assert active["feature_gates"]["665873859"]["value"] is True
    assert inactive["feature_gates"]["665873859"]["value"] is False


def test_dynamic_config_feature_can_be_added_to_local_group():
    feature = "rule:dynamic_configs:145031277"
    features = {VERSION: [{"section": "dynamic_configs", "id": "145031277", "feature": feature, "name": ""}]}
    groups = {"cloud": cloud_document({VERSION: version_data()}), "local": {
        "schemaVersion": 1, "version": "local", "groups": [{
            "id": "dynamic", "name": "动态配置", "items": [{"feature": feature, "value": {"enabled": True}}],
        }],
    }}
    config = {"feature_gates": {}, "dynamic_configs": {
        "145031277": {"name": "145031277", "value": {"enabled": False}},
    }, "layer_configs": {}}
    result = apply_version_preset(config, VERSION, features, groups)
    assert result["dynamic_configs"]["145031277"]["value"] == {"enabled": True}


def test_manual_overrides_take_precedence_over_group_values():
    features = {VERSION: version_data()}
    preset = apply_version_preset(cloud_config(), VERSION, features, {
        "cloud": cloud_document(features), "local": empty_document(),
    })
    manual = apply_overrides(preset, [
        {"section": "feature_gates", "id": "665873859", "path": [], "value": True},
        {"section": "dynamic_configs", "id": "202", "path": ["telemetry_enabled"], "value": True},
    ])
    assert manual["feature_gates"]["665873859"]["value"] is True
    assert manual["dynamic_configs"]["202"]["value"]["telemetry_enabled"] is True


@pytest.mark.parametrize("match_patch", [True, False])
def test_older_version_presets_apply_to_existing_stable_ids(match_patch):
    features = load_version_features(ROOT / "rules" / "versions")
    original = {"feature_gates": {
        "3599582195": {"name": "3599582195", "value": False},
        "4263582812": {"name": "4263582812", "value": True},
        "2106641128": {"name": "2106641128", "value": False},
    }, "dynamic_configs": {}, "layer_configs": {}}
    result = apply_version_preset(original, "26.1215.41732", features, {
        "cloud": cloud_document(features), "local": empty_document(),
    }, match_patch=match_patch)
    assert result["feature_gates"]["3599582195"]["value"] is True
    assert result["feature_gates"]["4263582812"]["value"] is False
    assert result["feature_gates"]["2106641128"]["value"] is True
    assert original["feature_gates"]["3599582195"]["value"] is False
    legacy = apply_version_preset(original, "26.1215.41732", features, {
        "cloud": empty_document(),
        "local": {"groups": [{"id": "local", "items": [
            {"feature": "api_key_model_discovery", "value": True},
            {"feature": "backend_appcast", "value": False},
        ]}]},
    }, match_patch=match_patch)
    validate_preset_document({"schemaVersion": 1, "version": "legacy", "groups": [{
        "id": "local", "name": "Local", "items": [
            {"feature": "api_key_model_discovery", "value": True},
            {"feature": "backend_appcast", "value": False},
        ],
    }]}, features)
    assert legacy["feature_gates"]["3599582195"]["value"] is True
    assert legacy["feature_gates"]["4263582812"]["value"] is False


def test_version_files_validate_schema_and_unique_features(tmp_path):
    path = tmp_path / "26.10.json"
    path.write_text(json.dumps({"schemaVersion": 3, "version": "26.10", "rules": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_version_features(tmp_path)

    path.write_text(json.dumps({
        "schemaVersion": 4, "version": "26.10",
        "rules": [{"section": "feature_gates", "id": "1", "feature": "same", "name": ""},
                  {"section": "feature_gates", "id": "2", "feature": "same", "name": ""}],
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        load_version_features(tmp_path)

def test_missing_version_uses_nearest_rules():
    features = {
        "26.10": [{"section": "feature_gates", "id": "10", "feature": "ads", "name": ""}],
        "26.12": [{"section": "feature_gates", "id": "12", "feature": "ads", "name": ""}],
    }
    groups = {"cloud": {"schemaVersion": 1, "version": "test", "groups": [{
        "id": "ads", "name": "广告", "items": [{"feature": "ads", "value": False}],
    }]}, "local": empty_document()}
    config = {"feature_gates": {"10": {"name": "10", "value": True}, "12": {"name": "12", "value": True}},
              "dynamic_configs": {}, "layer_configs": {}}
    assert [rule["id"] for rule in rules_for_version(features, "26.11")] == ["12"]
    result = apply_version_preset(config, "26.11", features, groups)
    assert result["feature_gates"]["12"]["value"] is False
    assert result["feature_gates"]["10"]["value"] is True
    assert [rule["id"] for rule in rules_for_version(features, "26.9")] == ["10"]
    assert rules_for_version(features, "") == []


def test_patch_rules_precede_major_rules_and_summary_has_version_defaults():
    feature = "sample"
    major_rule = {"section": "feature_gates", "id": "10", "feature": feature, "name": "Major"}
    patch_rule = {"section": "feature_gates", "id": "11", "feature": feature, "name": "Patch"}
    patch_only_rule = {"section": "feature_gates", "id": "12", "feature": "patch-only", "name": "Patch only"}
    features = {"26.12": [major_rule], "26.12.4": [patch_rule, patch_only_rule]}
    assert rules_for_version(features, "26.12.4")[0]["id"] == "11"
    assert rules_for_version(features, "26.12.4", match_patch=False)[0]["id"] == "10"

    profiles = [
        {"id": "major", "enabled": True, "version": "26.12",
         "config": {"feature_gates": {"10": {"value": False}}}},
        {"id": "patch", "enabled": True, "version": "26.12.4",
         "config": {"feature_gates": {"11": {"value": True}}}},
    ]
    documents = {
        "cloud": {"groups": [{"id": "sample", "name": "Sample", "items": [
            {"feature": feature, "value": True}, {"feature": "patch-only", "value": True},
        ]}]},
        "local": {"groups": []},
    }
    item = preset_group_summary(documents, {}, features, profiles)["cloud"][0]["items"][0]
    assert item["id"] == "11"
    assert item["versions"] == [
        {"version": "26.12.4", "section": "feature_gates", "id": "11", "hasRule": True, "hasDefault": True, "defaultValue": True},
        {"version": "26.12", "section": "feature_gates", "id": "10", "hasRule": True, "hasDefault": True, "defaultValue": False},
    ]
    patch_only = preset_group_summary(documents, {}, features, profiles)["cloud"][0]["items"][1]
    assert patch_only["versions"][0]["id"] == "12"
    assert patch_only["versions"][0]["hasDefault"] is False
    assert patch_only["versions"][1] == {
        "version": "26.12", "section": "", "id": "", "hasRule": False,
        "hasDefault": False, "defaultValue": None,
    }
    fallback = preset_group_summary(documents, {}, features, profiles, match_patch=False)["cloud"][0]["items"][0]
    assert fallback["versions"][0]["id"] == "10"
    assert fallback["versions"][0]["defaultValue"] is False
