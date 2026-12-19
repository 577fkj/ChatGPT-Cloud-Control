import json
from pathlib import Path

import pytest

from server.defaults import generate_config, load_defaults
from server.protocol import SECTIONS
from server.rules import load_catalog, rule_rows, validate_catalog


ROOT = Path(__file__).resolve().parent.parent
UPDATE_REQUIRED_GATE = "2929582856"
TEST_GATE = "101"
AD_DISPLAY_GATE = "665873859"
DISABLE_CLIENT_UPDATES_GATE = "2958834185"
DISABLE_AUTO_DOWNLOAD_GATE = "3079718369"
ROLLOUT_GATES = ("218512289", "1186680773", "3599582195")


def catalog_with_rule(section="feature_gates", **metadata):
    return {
        "schemaVersion": 1,
        "version": "test",
        "rules": [{"section": section, "id": TEST_GATE, **metadata}],
    }


@pytest.fixture(scope="module")
def shipped_default_gates():
    catalog = load_catalog(ROOT / "rules/catalog.json")
    analysis = json.loads((ROOT / "rules/client-analysis.json").read_text(encoding="utf-8-sig"))
    config = load_defaults(catalog, analysis)
    rows = {
        row["id"]: row
        for row in rule_rows(config, [], catalog)
        if row["section"] == "feature_gates"
    }
    return config["feature_gates"], rows


def test_shipped_defaults_disable_update_required_gate(shipped_default_gates):
    gates, _ = shipped_default_gates
    assert gates[UPDATE_REQUIRED_GATE]["value"] is False


def test_shipped_defaults_use_verified_sse_open_timeout(shipped_default_gates):
    catalog = load_catalog(ROOT / "rules/catalog.json")
    analysis = json.loads((ROOT / "rules/client-analysis.json").read_text(encoding="utf-8-sig"))
    config = load_defaults(catalog, analysis)
    assert config["dynamic_configs"]["3608673692"]["value"]["sse_initial_open_timeout_ms"] == 60000


def test_shipped_defaults_disable_ads_and_automatic_client_updates(shipped_default_gates):
    gates, _ = shipped_default_gates
    assert gates[AD_DISPLAY_GATE]["value"] is False
    assert gates[DISABLE_CLIENT_UPDATES_GATE]["value"] is True
    assert gates[DISABLE_AUTO_DOWNLOAD_GATE]["value"] is True


def test_shipped_defaults_enable_rollout_gates(shipped_default_gates):
    gates, _ = shipped_default_gates
    assert all(gates[rule_id]["value"] is True for rule_id in ROLLOUT_GATES)


def test_shipped_update_required_gate_has_description(shipped_default_gates):
    _, rows = shipped_default_gates
    assert rows[UPDATE_REQUIRED_GATE]["description"].strip()


def test_shipped_update_required_gate_has_source_confidence(shipped_default_gates):
    _, rows = shipped_default_gates
    assert rows[UPDATE_REQUIRED_GATE]["confidence"] == "source"
    assert rows[UPDATE_REQUIRED_GATE]["source"]


@pytest.mark.parametrize(
    ("default_enabled", "name", "feature_keys"),
    [
        (True, "codex_disabled_feature", []),
        (True, "codex_feature", ["codex_disabled_feature"]),
        (False, "codex_feature", []),
        (False, "", []),
    ],
)
def test_explicit_default_enabled_overrides_name_policy(default_enabled, name, feature_keys):
    catalog = catalog_with_rule(name=name, featureKeys=feature_keys, defaultEnabled=default_enabled)
    config = generate_config(catalog, {})
    assert config["feature_gates"][TEST_GATE]["value"] is default_enabled
    if name:
        assert config["feature_gates"][name]["value"] is default_enabled


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({}, False),
        ({"name": "codex_feature"}, False),
        ({"name": "codex_disabled_feature"}, False),
        ({"name": "codex_feature", "featureKeys": ["codex_disabled_feature"]}, False),
    ],
)
def test_absent_default_enabled_preserves_name_policy(metadata, expected):
    config = generate_config(catalog_with_rule(**metadata), {})
    assert config["feature_gates"][TEST_GATE]["value"] is expected


@pytest.mark.parametrize(
    ("metadata", "client_value", "expected"),
    [
        ({"name": "codex_feature"}, False, False),
        ({"name": "codex_feature"}, True, True),
        ({"name": "codex_disabled_feature"}, True, False),
        ({"name": "codex_rollout_feature"}, False, True),
        ({"name": "codex_experimental_feature"}, False, True),
        ({"title": "广告展示"}, True, False),
        ({"name": "suppress_ads"}, False, True),
        ({"featureKeys": ["disableInAppUpdates"]}, False, True),
    ],
)
def test_gate_defaults_preserve_client_values_and_apply_requested_policy(metadata, client_value, expected):
    config = generate_config(catalog_with_rule(**metadata), {"feature_gates": {TEST_GATE: client_value}})
    assert config["feature_gates"][TEST_GATE]["value"] is expected


@pytest.mark.parametrize("default_enabled", [True, False])
def test_catalog_accepts_boolean_default_enabled(default_enabled):
    catalog = validate_catalog(catalog_with_rule(defaultEnabled=default_enabled))
    assert catalog["rules"][0]["defaultEnabled"] is default_enabled


@pytest.mark.parametrize("default_enabled", [0, 1, 0.0, 1.0, "true", "false", None, [], {}])
def test_catalog_rejects_non_boolean_default_enabled(default_enabled):
    with pytest.raises(ValueError):
        validate_catalog(catalog_with_rule(defaultEnabled=default_enabled))


@pytest.mark.parametrize("section", ["dynamic_configs", "layer_configs"])
@pytest.mark.parametrize("default_enabled", [True, False])
def test_catalog_rejects_default_enabled_outside_feature_gates(section, default_enabled):
    with pytest.raises(ValueError):
        validate_catalog(catalog_with_rule(section, defaultEnabled=default_enabled))


@pytest.mark.parametrize("section", SECTIONS)
def test_catalog_accepts_absent_default_enabled(section):
    catalog = validate_catalog(catalog_with_rule(section))
    assert "defaultEnabled" not in catalog["rules"][0]
