import copy
import re

from .protocol import SECTIONS


SUPPRESSION_FIELDS = {
    "suppress_ads", "suppress_upsell", "suppress_left_nav_login_upsell",
    "remove_early_access_upsell", "skip_image_gen_inline_upsell_component",
}
EMPTY_FIELDS = {
    "allowed_frontend_entry_point_locations_for_upsell_suppression", "beacon_ids",
    "eligible_upsell_context_ids", "contextual_copy_enabled_upsell_context_ids",
    "one_click_free_trial_enabled_entrypoints", "one_click_free_trial_preflight_entrypoints",
}
OPTIONAL_BEHAVIOR = re.compile(
    r"(?:^|[_\-.\s])(?:ads?|advertising|telemetry|analytics|logging|logger|report(?:ing)?|promo|upsell|nudge)(?:[_\-.\s]|$)", re.I)
PROMOTIONAL_BEACON = re.compile(r"(?:^|_)beacon(?:_.*)?_enabled$|^show_upgrade_beacon$", re.I)
AD_FIELDS = {"conversation_ads_hydration_enabled", "ad_browser_prewarming_enabled"}
DISABLING_NAME = re.compile(r"(?:^|_)(?:disable|disabled|hide|hidden|block|blocked|deny|denied|skip|suppress|remove)(?:_|$)", re.I)
TESTING_NAME = re.compile(r"(?:^|[_.\-\s])(?:test|testing|experiment|experimental|rollout|rollouts)(?:[_.\-\s]|$)", re.I)
DEBUGGING_NAME = re.compile(r"(?:^|[_.\-\s])debug(?:ger|ging)?(?:[_.\-\s]|$)", re.I)


def enabled_name(name):
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return not bool(DISABLING_NAME.search(normalized) or re.search(r"kill.?switch", normalized, re.I))


def behavior_value(name, value):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    if name in EMPTY_FIELDS and isinstance(value, list):
        return []
    if type(value) is bool:
        if name in SUPPRESSION_FIELDS:
            return True
        if name == "elevated_card_ad_badge_enabled":
            return value
        if OPTIONAL_BEHAVIOR.search(name) or PROMOTIONAL_BEACON.search(name) or name == "campaign_enabled":
            return bool(DISABLING_NAME.search(name))
    return copy.deepcopy(value)


def behavior_description(name):
    if name in SUPPRESSION_FIELDS:
        return "启用后抑制广告或付费推广入口。"
    if name in EMPTY_FIELDS:
        return "允许展示的推广入口列表；空数组表示不允许这些入口。"
    if re.search(r"(?:^|_)(?:telemetry|analytics|logging|logger)(?:_|$)", name):
        return "控制使用行为统计或事件日志记录。"
    if re.search(r"(?:^|_)(?:ads?|advertising)(?:_|$)", name):
        return "控制广告展示、预加载或广告交互功能。"
    if OPTIONAL_BEHAVIOR.search(name) or PROMOTIONAL_BEACON.search(name) or name == "campaign_enabled":
        return "控制推广活动、提示或付费升级入口。"
    return ""


def apply_behavior_policy(config, rules=(), enable_development=False, managed_rules=()):
    result = copy.deepcopy(config)
    managed_rules = set(managed_rules)
    metadata = {(row["section"], row["id"]): row for row in rules}
    for row in rules:
        if row.get("name"):
            metadata.setdefault((row["section"], row["name"]), row)

    def names_for(section, rule_id, row):
        info = metadata.get((section, rule_id), {})
        values = (rule_id, row.get("name", ""), info.get("name", ""), info.get("title", ""),
                  info.get("description", ""), *(info.get("featureKeys", []) or []))
        return " ".join(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(value)) for value in values)

    def visit(value, name=""):
        if not isinstance(value, dict):
            return
        normalized_name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
        if (AD_FIELDS.intersection(value) or OPTIONAL_BEHAVIOR.search(normalized_name)) and type(value.get("enabled")) is bool:
            value["enabled"] = False
        for name, original in list(value.items()):
            updated = behavior_value(name, original)
            normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
            if enable_development and type(updated) is bool and (
                    TESTING_NAME.search(normalized) or DEBUGGING_NAME.search(normalized)):
                updated = True
            value[name] = updated
            visit(value[name], name)

    for section in SECTIONS:
        for rule_id, row in result.get(section, {}).items():
            if (section, rule_id) in managed_rules:
                continue
            info = metadata.get((section, rule_id), {})
            names = names_for(section, rule_id, row)
            if section == "feature_gates" and type(info.get("defaultEnabled")) is bool:
                row["value"] = info["defaultEnabled"]
            elif section == "feature_gates" and not enabled_name(names):
                row["value"] = False
            elif section == "feature_gates" and enable_development and (TESTING_NAME.search(names) or DEBUGGING_NAME.search(names)):
                row["value"] = True
            elif section == "feature_gates" and enable_development and type(row.get("value")) is bool:
                row["value"] = behavior_value(names, row["value"])
            else:
                if section == "layer_configs" and rule_id == "chatgpt_client_sessions":
                    row["value"]["enabled"] = False
                visit(row.get("value"))
    return result
