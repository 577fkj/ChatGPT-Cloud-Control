import copy
import json
import re
import time
import zlib
from pathlib import Path

from .behavior import apply_behavior_policy, behavior_value
from .protocol import SECTIONS, validate_config

NEGATIVE = re.compile(r"(?:^|[_\-. ])(?:disable|disabled|hide|hidden|block|blocked|deny|denied|skip)(?:$|[_\-. ])|kill.?switch", re.I)
EXPERIMENTAL = re.compile(r"(?:^|[_\-. ])(?:experiment|experimental|rollout|rollouts)(?:$|[_\-. ])", re.I)
ADVERTISING = re.compile(r"(?:^|[_\-. ])(?:ad|ads|advertising|advertisement)(?:$|[_\-. ])", re.I)
AUTO_UPDATE = re.compile(r"auto.?update|autodownload|in.?app.?updates|idle.?updates|自动更新|自动下载|客户端内更新", re.I)
FEATURE_OVERRIDES = (
    "search_mcp", "powershell_shell_version", "shell_snapshot", "shell_snapshot_v2", "unified_exec",
    "write_stdin_approval", "code_mode_tool_search", "responses_websockets_v2", "reasoning_effort_override",
    "tool_search_always_defer_mcp_tools", "deferred_tool_world_state", "omit_tool_namespace_descriptions",
    "incremental_tools", "incremental_exec_tools", "incremental_tools_legacy", "incremental_tools_legacy_gcp",
    "untrusted_as_tool_output", "output_token_replay", "multi_agent_v2.preserve_fork_prefix",
    "retain_client_tool_outputs", "image_generation_sse", "web_search_indexed_default",
)


def enabled_name(name):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return not bool(NEGATIVE.search(name))


def enable_values(value, name=""):
    if type(value) is bool:
        return False if not enabled_name(name) else behavior_value(name, value)
    if isinstance(value, dict):
        return {key: enable_values(item, key) for key, item in value.items()}
    if name == "min_app_server_version" and isinstance(value, str):
        return "0.0.0"
    return behavior_value(name, value)


def default_gate_value(info, client_value):
    feature_keys = info.get("featureKeys")
    if not isinstance(feature_keys, list):
        feature_keys = []
    names = [info.get("name", ""), info.get("title", ""), info.get("description", ""),
             *feature_keys]
    normalized = []
    for name in names:
        name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
        normalized.append(name.replace("_", "-").lower())
    combined = " ".join(normalized)

    if AUTO_UPDATE.search(combined):
        return any(token in combined for token in ("disable", "disabled", "禁用", "关闭"))
    if any(token in combined for token in
           ("suppress-ads", "hide-ads", "disable-ads", "no-ads", "ads-disabled", "advertising-disabled")):
        return True
    if ADVERTISING.search(combined) or "广告" in combined:
        return False
    if any(NEGATIVE.search(name) for name in normalized):
        return False
    if any(EXPERIMENTAL.search(name) for name in normalized):
        return True
    return client_value if type(client_value) is bool else False


def generate_config(catalog, values, analysis=None):
    metadata = {(row["section"], row["id"]): row for row in catalog["rules"]}
    for row in (analysis or {}).get("outsideConfiguration", []):
        metadata.setdefault((row["section"], row["id"]), row)
    config = {section: {} for section in SECTIONS}
    for (section, rule_id), info in metadata.items():
        name = info.get("name", "")
        if section == "feature_gates":
            initial = values.get("feature_gates", {}).get(rule_id)
            value = info.get("defaultEnabled", default_gate_value(info, initial))
        else:
            value = enable_values(values.get(section, {}).get(rule_id, {}))
            for field in info.get("parameters", []) + info.get("parameterReads", []):
                path = field.get("path", [])
                if not path:
                    continue
                target = value
                for key in path[:-1]:
                    if key not in target:
                        target[key] = {}
                    target = target[key]
                    if not isinstance(target, dict):
                        break
                else:
                    fallback = field.get("clientDefault", field.get("default"))
                    if isinstance(target, dict) and path[-1] not in target and fallback is not None:
                        target[path[-1]] = enable_values(fallback, path[-1])
            if section == "layer_configs" and rule_id == "3902942138":
                value["memories"] = value["codex_dream_memory"] = True
                value.setdefault("feature_overrides", {}).update({feature: True for feature in FEATURE_OVERRIDES})
            if section == "layer_configs" and rule_id == "1066474367":
                value["game"] = "snake"
            if section == "dynamic_configs" and rule_id == "3608673692":
                value["sse_initial_open_timeout_ms"] = 60000
        row = {"name": rule_id, "value": value, "rule_id": "local-default", "version": 1,
               "secondary_exposures": [], "id_type": "userID", "is_device_based": False}
        if section != "feature_gates":
            row.update(explicit_parameters=list(value), allocated_experiment_name=rule_id,
                       is_user_in_experiment=True, is_experiment_active=True, group_name="local-default")
        config[section][rule_id] = row
        if name and name != rule_id:
            config[section].setdefault(name, {**copy.deepcopy(row), "name": name})
    config.update(time=int(time.time() * 1000), has_updates=True, hash_used="djb2", param_stores={},
                  sdkParams={}, evaluated_keys={}, live_entity_names={
                      **{section: list(config[section]) for section in SECTIONS}, "experiments": []})
    return validate_config(apply_behavior_policy(config))


def load_defaults(catalog, analysis):
    raw = (Path(__file__).parent / "default_values.deflate").read_bytes()
    values = json.loads(zlib.decompress(raw, -zlib.MAX_WBITS))
    return generate_config(catalog, values, analysis)
