import pytest

from server.protocol import SECTIONS
from server.rules import validate_catalog

TEST_GATE = "101"


def catalog_with_rule(section="feature_gates", **metadata):
    return {
        "schemaVersion": 1,
        "version": "test",
        "rules": [{"section": section, "id": TEST_GATE, **metadata}],
    }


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
