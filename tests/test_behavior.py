import pytest

from server.behavior import apply_behavior_policy, behavior_value
from server.defaults import generate_config
from server.protocol import apply_overrides


UPDATE_REQUIRED_GATE = "2929582856"


def config_with_rule(section, value, rule_id="202"):
    config = {"feature_gates": {}, "dynamic_configs": {}, "layer_configs": {}}
    config[section][rule_id] = {"name": rule_id, "value": value}
    return config


@pytest.mark.parametrize(
    "name",
    ["ad_enabled", "ads_enabled", "advertising_enabled", "telemetry_enabled", "analytics_enabled",
     "logging_enabled", "promo_enabled", "upsell_enabled", "nudge_enabled"],
)
@pytest.mark.parametrize("value", [True, False])
def test_optional_behavior_booleans_default_to_false(name, value):
    assert behavior_value(name, value) is False


@pytest.mark.parametrize(
    "name",
    ["suppress_ads", "suppress_upsell", "suppress_left_nav_login_upsell",
     "remove_early_access_upsell", "skip_image_gen_inline_upsell_component"],
)
@pytest.mark.parametrize("value", [True, False])
def test_suppression_booleans_default_to_true(name, value):
    assert behavior_value(name, value) is True


@pytest.mark.parametrize(
    "name",
    ["allowed_frontend_entry_point_locations_for_upsell_suppression", "beacon_ids",
     "eligible_upsell_context_ids", "contextual_copy_enabled_upsell_context_ids"],
)
def test_promotional_entry_lists_default_to_empty(name):
    assert behavior_value(name, ["desktop", "sidebar"]) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ads_enabled", 1),
        ("telemetry_enabled", 0),
        ("analytics_enabled", "always"),
        ("promo_enabled", {"enabled": True}),
        ("nudge_enabled", ["panel"]),
        ("suppress_ads", "false"),
    ],
)
def test_boolean_policy_preserves_non_boolean_values(name, value):
    result = behavior_value(name, value)
    assert type(result) is type(value)
    assert result == value


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("sampling_enabled", True),
        ("sampling_enabled", False),
        ("sampling_rate", 0.25),
        ("skill_update_enabled", True),
        ("skill_update_enabled", False),
        ("login_enabled", True),
        ("login_enabled", False),
        ("error_recovery_enabled", True),
        ("error_recovery_enabled", False),
        ("model_loading_enabled", True),
    ],
)
def test_behavior_value_preserves_unrelated_values(name, value):
    assert behavior_value(name, value) == value


@pytest.mark.parametrize("unreviewed_value", [True, False])
def test_policy_changes_reviewed_gate_and_preserves_unreviewed_gates(unreviewed_value):
    config = config_with_rule("feature_gates", True, UPDATE_REQUIRED_GATE)
    config["feature_gates"]["101"] = {"name": "ads_enabled", "value": unreviewed_value}
    config["feature_gates"]["analytics_gate"] = {"name": "analytics_gate", "value": unreviewed_value}
    result = apply_behavior_policy(config)
    assert result["feature_gates"] == {
        UPDATE_REQUIRED_GATE: {"name": UPDATE_REQUIRED_GATE, "value": False},
        "101": {"name": "ads_enabled", "value": unreviewed_value},
        "analytics_gate": {"name": "analytics_gate", "value": unreviewed_value},
    }


@pytest.mark.parametrize("section", ["dynamic_configs", "layer_configs"])
def test_policy_applies_to_explicit_nested_parameters(section):
    config = config_with_rule(section, {
        "telemetry_enabled": True,
        "suppress_ads": False,
        "beacon_ids": ["sidebar"],
        "nested": {"ads_enabled": True, "promo_enabled": True, "suppress_upsell": False, "enabled": False},
    })
    result = apply_behavior_policy(config)
    assert result[section]["202"]["value"] == {
        "telemetry_enabled": False,
        "suppress_ads": True,
        "beacon_ids": [],
        "nested": {"ads_enabled": False, "promo_enabled": False, "suppress_upsell": True, "enabled": False},
    }


@pytest.mark.parametrize("section", ["dynamic_configs", "layer_configs"])
def test_policy_preserves_unrelated_configuration_values(section):
    value = {
        "enabled": False,
        "sampling_enabled": False,
        "sampling_rate": 0.25,
        "skill_update_enabled": True,
        "login_enabled": False,
        "error_recovery_enabled": True,
        "nested": {"model_loading_enabled": True, "labels": ["desktop", "sidebar"], "maximum": 10},
    }
    result = apply_behavior_policy(config_with_rule(section, value))
    assert result[section]["202"]["value"] == value


@pytest.mark.parametrize("section", ["dynamic_configs", "layer_configs"])
def test_generated_configuration_uses_behavior_defaults(section):
    catalog = {"rules": [{"section": section, "id": "202"}]}
    values = {section: {"202": {
        "ads_enabled": True,
        "telemetry_enabled": True,
        "suppress_ads": False,
        "suppress_upsell": False,
        "suppress_left_nav_login_upsell": False,
        "remove_early_access_upsell": False,
        "skip_image_gen_inline_upsell_component": False,
        "allowed_frontend_entry_point_locations_for_upsell_suppression": ["desktop"],
        "beacon_ids": ["sidebar"],
        "eligible_upsell_context_ids": ["chat"],
        "contextual_copy_enabled_upsell_context_ids": ["chat"],
    }}}
    config = generate_config(catalog, values)
    assert config[section]["202"]["value"] == {
        "ads_enabled": False,
        "telemetry_enabled": False,
        "suppress_ads": True,
        "suppress_upsell": True,
        "suppress_left_nav_login_upsell": True,
        "remove_early_access_upsell": True,
        "skip_image_gen_inline_upsell_component": True,
        "allowed_frontend_entry_point_locations_for_upsell_suppression": [],
        "beacon_ids": [],
        "eligible_upsell_context_ids": [],
        "contextual_copy_enabled_upsell_context_ids": [],
    }


def test_ui_overrides_can_change_behavior_policy_defaults():
    config = config_with_rule("dynamic_configs", {
        "telemetry_enabled": True, "suppress_ads": False, "beacon_ids": ["sidebar"],
    })
    config["feature_gates"][UPDATE_REQUIRED_GATE] = {"name": UPDATE_REQUIRED_GATE, "value": True}
    initial = apply_behavior_policy(config)
    overrides = [
        {"section": "feature_gates", "id": UPDATE_REQUIRED_GATE, "path": [], "value": True},
        {"section": "dynamic_configs", "id": "202", "path": ["telemetry_enabled"], "value": True},
        {"section": "dynamic_configs", "id": "202", "path": ["suppress_ads"], "value": False},
        {"section": "dynamic_configs", "id": "202", "path": ["beacon_ids"], "value": ["sidebar"]},
    ]
    result = apply_overrides(initial, overrides)
    assert result["feature_gates"][UPDATE_REQUIRED_GATE]["value"] is True
    assert result["dynamic_configs"]["202"]["value"] == {
        "telemetry_enabled": True, "suppress_ads": False, "beacon_ids": ["sidebar"],
    }


@pytest.mark.parametrize("name", ["disable_telemetry", "disable_ads", "suppress_analytics"])
def test_disabling_optional_behavior_uses_true(name):
    assert behavior_value(name, False) is True


def test_nested_telemetry_settings_disable_their_enabled_parameter():
    config = config_with_rule("layer_configs", {
        "analytics": {"enabled": True},
        "telemetry": {"enabled": True},
        "skill_catalog": {"enabled": True},
    })
    result = apply_behavior_policy(config)
    assert result["layer_configs"]["202"]["value"] == {
        "analytics": {"enabled": False},
        "telemetry": {"enabled": False},
        "skill_catalog": {"enabled": True},
    }
