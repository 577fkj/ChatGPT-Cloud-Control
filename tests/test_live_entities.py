import copy

import pytest

from server.defaults import generate_config
from server.protocol import validate_config
from test_service import CONFIG, REQUEST, service


def live_config():
    config = copy.deepcopy(CONFIG)
    config["live_entity_names"] = {
        "feature_gates": ["101"], "dynamic_configs": ["202"], "layer_configs": [],
    }
    return config


def read_live_names(config):
    names = config["live_entity_names"]
    return {
        "feature_gates": set(names["feature_gates"]),
        "dynamic_configs": set([*names["dynamic_configs"], *names["experiments"]]),
        "layer_configs": set(names["layer_configs"]),
    }


def test_generated_configuration_supports_live_value_initialization():
    config = generate_config({"rules": [
        {"section": "feature_gates", "id": "101"},
        {"section": "dynamic_configs", "id": "202"},
    ]}, {})
    assert read_live_names(config) == {
        "feature_gates": {"101"}, "dynamic_configs": {"202"}, "layer_configs": set(),
    }


@pytest.mark.parametrize("versioned", [False, True])
def test_stored_configurations_return_complete_live_entity_lists(service, versioned):
    app, client, _ = service
    config = live_config()
    if versioned:
        app.state.store.set("versionConfigs", [{
            "id": "legacy", "name": "Desktop", "enabled": True,
            "version": REQUEST["user"]["appVersion"], "minVersion": "", "maxVersion": "",
            "revision": 1, "config": config, "overrides": [],
        }])
    else:
        app.state.store.set("config", config)
    response = client.post("/v1/initialize", json=REQUEST)
    response.raise_for_status()
    assert read_live_names(response.json())["dynamic_configs"] == {"202"}
    assert response.json()["live_entity_names"]["experiments"] == []
    records = client.get("/api/requests").json()
    captured = client.get(f"/api/requests/{records[0]['id']}").json()
    assert captured["response"]["live_entity_names"]["experiments"] == []


@pytest.mark.parametrize("names", [[], {"experiments": False}, {"experiments": [123]}])
def test_invalid_live_entity_lists_are_rejected(names):
    config = copy.deepcopy(CONFIG)
    config["live_entity_names"] = names
    with pytest.raises(ValueError):
        validate_config(config)


def test_cloud_live_entity_selection_is_preserved():
    config = live_config()
    config["live_entity_names"]["experiments"] = ["303"]
    assert read_live_names(validate_config(config))["dynamic_configs"] == {"202", "303"}
