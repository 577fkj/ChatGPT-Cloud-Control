import copy
import json

import pytest

from test_service import CONFIG, service


PROFILE_FIELDS = ("name", "enabled", "version", "minVersion", "maxVersion", "preset", "config")
SUMMARY_FIELDS = ("id", "name", "enabled", "version", "minVersion", "maxVersion", "preset", "revision")


def profile_document(**changes):
    return {
        "name": "Version backup",
        "enabled": True,
        "preset": False,
        "version": "26.10",
        "minVersion": "",
        "maxVersion": "",
        "config": copy.deepcopy(CONFIG),
        "overrides": [],
        **changes,
    }


def backup_document(*profiles):
    return {"schemaVersion": 1, "kind": "version-configs", "profiles": list(profiles)}


def create_profile(client, **changes):
    response = client.post("/api/version-configs", json=profile_document(**changes))
    response.raise_for_status()
    return response.json()


def get_profile(client, profile_id):
    response = client.get(f"/api/version-configs/{profile_id}")
    response.raise_for_status()
    return response.json()


def assert_complete_profile(actual, expected):
    assert {key: actual[key] for key in PROFILE_FIELDS} == {
        key: expected[key] for key in PROFILE_FIELDS
    }
    assert actual["overrides"] == expected.get("overrides", [])


def assert_import_summary(item, profile):
    assert {key: item[key] for key in SUMMARY_FIELDS} == {
        key: profile[key] for key in SUMMARY_FIELDS
    }
    assert item["counts"] == {
        section: len(profile["config"][section])
        for section in ("feature_gates", "dynamic_configs", "layer_configs")
    }


@pytest.mark.parametrize("single", [True, False], ids=["single-profile", "all-profiles"])
def test_export_contains_complete_profiles_and_overrides(service, single):
    _, client, _ = service
    exact = create_profile(client, name="Exact version")
    ranged = create_profile(
        client, name="Disabled range", enabled=False, version="", minVersion="27", maxVersion="29"
    )
    override = {"section": "dynamic_configs", "id": "202", "path": ["ratio"], "value": 0.75}
    client.put(
        "/api/overrides", json={**override, "profileId": exact["id"], "revision": exact["revision"]}
    ).raise_for_status()
    exact = get_profile(client, exact["id"])

    response = client.get(
        "/api/version-configs/export", params={"profileId": exact["id"]} if single else {}
    )
    response.raise_for_status()
    document = response.json()
    assert document["schemaVersion"] == 1
    assert type(document["schemaVersion"]) is int
    assert document["kind"] == "version-configs"
    expected = [exact] if single else [exact, ranged]
    assert len(document["profiles"]) == len(expected)
    exported = {row["name"]: row for row in document["profiles"]}
    assert set(exported) == {row["name"] for row in expected}
    for profile in expected:
        assert_complete_profile(exported[profile["name"]], profile)
    assert exported[exact["name"]]["config"] == CONFIG
    assert exported[exact["name"]]["overrides"] == [override]


@pytest.mark.parametrize("mode", [None, "add"], ids=["default-add", "explicit-add"])
def test_export_import_round_trip_preserves_base_config_and_override_values(service, mode):
    app, client, _ = service
    profile = create_profile(client)
    overrides = [
        {"section": "feature_gates", "id": "101", "path": [], "value": True},
        {"section": "dynamic_configs", "id": "202", "path": ["nested", "enabled"], "value": True},
        {"section": "dynamic_configs", "id": "202", "path": ["list"], "value": ["a", "b"]},
    ]
    for override in overrides:
        client.put(
            "/api/overrides",
            json={**override, "profileId": profile["id"], "revision": profile["revision"]},
        ).raise_for_status()
        profile = get_profile(client, profile["id"])
    exported = client.get("/api/version-configs/export", params={"profileId": profile["id"]})
    exported.raise_for_status()
    client.request(
        "DELETE", f"/api/version-configs/{profile['id']}", json={"revision": profile["revision"]}
    ).raise_for_status()

    payload = {"document": exported.json()}
    if mode is not None:
        payload["mode"] = mode
    response = client.post("/api/version-configs/import", json=payload)
    response.raise_for_status()
    result = response.json()
    assert result["imported"] == 1
    assert len(result["items"]) == 1
    restored = get_profile(client, result["items"][0]["id"])
    assert_complete_profile(restored, profile)
    assert_import_summary(result["items"][0], restored)
    assert len(app.state.store.get("versionConfigs")) == 1
    effective = client.get("/api/config", params={"profileId": restored["id"]})
    effective.raise_for_status()
    expected = copy.deepcopy(CONFIG)
    expected["feature_gates"]["101"]["value"] = True
    expected["feature_gates"]["101"]["rule_id"] = "local-override"
    expected["dynamic_configs"]["202"]["value"]["nested"]["enabled"] = True
    expected["dynamic_configs"]["202"]["value"]["list"] = ["a", "b"]
    expected["dynamic_configs"]["202"]["rule_id"] = "local-override"
    assert effective.json() == expected
    assert restored["config"] == CONFIG


@pytest.mark.parametrize("duplicate_in_document", [False, True], ids=["existing-version", "batch-version"])
def test_add_duplicate_enabled_version_rejects_entire_batch(service, duplicate_in_document):
    app, client, _ = service
    create_profile(client, name="Existing", version="26.10")
    before = copy.deepcopy(app.state.store.get("versionConfigs"))
    first = profile_document(name="New version", version="27")
    duplicate = profile_document(
        name="Duplicate", version="27.0" if duplicate_in_document else "26.10.0"
    )
    response = client.post(
        "/api/version-configs/import", json={"document": backup_document(first, duplicate), "mode": "add"}
    )
    assert response.status_code == 400
    assert app.state.store.get("versionConfigs") == before


@pytest.mark.parametrize(
    "target",
    [{"version": "26.10"}, {"version": "", "minVersion": "27", "maxVersion": "29"}],
    ids=["exact-version", "version-range"],
)
def test_replace_updates_matching_profile_preserves_id_and_increments_revision(service, target):
    app, client, _ = service
    existing = create_profile(client, name="Existing", **target)
    override = {"section": "feature_gates", "id": "101", "path": [], "value": True}
    client.put(
        "/api/overrides",
        json={**override, "profileId": existing["id"], "revision": existing["revision"]},
    ).raise_for_status()
    existing = get_profile(client, existing["id"])
    unrelated = create_profile(client, name="Unrelated", version="30")
    config = copy.deepcopy(CONFIG)
    config["dynamic_configs"]["202"]["value"]["ratio"] = 0.9
    replacement = profile_document(
        **target, name="Replacement", config=config, id="backup-source-id", revision=99,
        overrides=[{"section": "dynamic_configs", "id": "202", "path": ["ratio"], "value": 0.8}],
    )
    added = profile_document(name="New version", version="31")
    response = client.post(
        "/api/version-configs/import",
        json={"document": backup_document(replacement, added), "mode": "replace"},
    )
    response.raise_for_status()
    result = response.json()
    assert result["imported"] == 2
    assert len(result["items"]) == 2
    updated = get_profile(client, existing["id"])
    assert_complete_profile(updated, replacement)
    assert updated["id"] == existing["id"]
    assert updated["revision"] == existing["revision"] + 1
    assert get_profile(client, unrelated["id"]) == unrelated
    profiles = app.state.store.get("versionConfigs")
    assert len(profiles) == 3
    created = next(row for row in profiles if row["version"] == "31")
    assert_complete_profile(created, added)
    assert created["id"] not in {existing["id"], unrelated["id"]}
    summaries = {row["id"]: row for row in result["items"]}
    assert set(summaries) == {updated["id"], created["id"]}
    for profile in (updated, created):
        assert_import_summary(summaries[profile["id"]], profile)


@pytest.mark.parametrize("mode", ["add", "replace"])
@pytest.mark.parametrize(
    "override",
    [
        {"section": "feature_gates", "id": "101", "path": [], "value": "true"},
        {"section": "dynamic_configs", "id": "202", "path": ["missing"], "value": 1},
        {"section": "feature_gates", "id": "missing", "path": [], "value": True},
        {"section": "invalid", "id": "101", "path": [], "value": True},
        {"section": "feature_gates", "id": "101", "path": "", "value": True},
    ],
    ids=["wrong-value-type", "missing-path", "missing-rule", "invalid-section", "invalid-path-type"],
)
def test_import_invalid_override_rejects_entire_batch(service, mode, override):
    app, client, _ = service
    create_profile(client, name="Existing")
    before = copy.deepcopy(app.state.store.get("versionConfigs"))
    valid = profile_document(name="Valid first", version="27" if mode == "add" else "26.10")
    invalid = profile_document(name="Invalid second", version="28", overrides=[override])
    response = client.post(
        "/api/version-configs/import", json={"document": backup_document(valid, invalid), "mode": mode}
    )
    assert response.status_code == 400
    assert app.state.store.get("versionConfigs") == before


@pytest.mark.parametrize(
    "changes",
    [
        {"schemaVersion": 2},
        {"schemaVersion": "1"},
        {"schemaVersion": True},
        {"schemaVersion": None},
        {"kind": "rules"},
        {"profiles": {}},
    ],
    ids=["unsupported-schema", "string-schema", "boolean-schema", "null-schema", "wrong-kind", "invalid-profiles"],
)
def test_import_invalid_document_schema_preserves_existing_profiles(service, changes):
    app, client, _ = service
    create_profile(client, name="Existing")
    before = copy.deepcopy(app.state.store.get("versionConfigs"))
    document = {**backup_document(profile_document(version="27")), **changes}
    response = client.post("/api/version-configs/import", json={"document": document, "mode": "add"})
    assert response.status_code == 400
    assert app.state.store.get("versionConfigs") == before


def test_import_json_text_preserves_large_integer_values(service):
    _, client, _ = service
    profile = profile_document()
    profile["config"]["dynamic_configs"]["202"]["value"]["large"] = 9007199254740993
    response = client.post("/api/version-configs/import", json={"document": json.dumps(backup_document(profile))})
    response.raise_for_status()
    restored = get_profile(client, response.json()["items"][0]["id"])
    assert restored["config"]["dynamic_configs"]["202"]["value"]["large"] == 9007199254740993


def test_backup_restores_inactive_overrides_after_config_type_change(service):
    _, client, _ = service
    profile = create_profile(client)
    override = {"section": "dynamic_configs", "id": "202", "path": ["ratio"], "value": 0.75}
    client.put("/api/overrides", json={**override, "profileId": profile["id"], "revision": profile["revision"]}).raise_for_status()
    current = get_profile(client, profile["id"])
    current["config"]["dynamic_configs"]["202"]["value"]["ratio"] = "automatic"
    client.put(f"/api/version-configs/{profile['id']}", json=current).raise_for_status()
    backup = client.get("/api/version-configs/export", params={"profileId": profile["id"]}).json()
    assert backup["profiles"][0]["overrides"] == [{**override, "inactive": True}]
    response = client.post("/api/version-configs/import", json={"document": backup, "mode": "replace"})
    response.raise_for_status()
    restored = get_profile(client, profile["id"])
    assert restored["overrides"] == [override]
    effective = client.get("/api/config", params={"profileId": profile["id"]}).json()
    assert effective["dynamic_configs"]["202"]["value"]["ratio"] == "automatic"
