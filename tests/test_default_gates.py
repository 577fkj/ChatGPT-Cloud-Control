import json
from pathlib import Path

import pytest

from server.defaults import generate_config, load_defaults
from server.protocol import SECTIONS
from server.rules import load_catalog, rule_rows, validate_catalog


ROOT = Path(__file__).resolve().parent.parent
UPDATE_REQUIRED_GATE = "2929582856"
TEST_GATE = "101"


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
        ({}, True),
        ({"name": "codex_feature"}, True),
        ({"name": "codex_disabled_feature"}, False),
        ({"name": "codex_feature", "featureKeys": ["codex_disabled_feature"]}, False),
    ],
)
def test_absent_default_enabled_preserves_name_policy(metadata, expected):
    config = generate_config(catalog_with_rule(**metadata), {})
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
