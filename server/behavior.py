import copy
import re

from .protocol import SECTIONS


GATE_DEFAULTS = {
    "2929582856": False,
    "665873859": False,
    "2958834185": True,
    "3079718369": True,
    "4263582812": False,
    "2533914996": False,
    "codex_desktop_idle_updates_default_on": False,
    "codex-app-serial-number": False,
    "lenovo_preload_reward_device_serial": False,
}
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
    r"(?:^|_)(?:ads?|advertising|telemetry|analytics|logging|logger|promo|upsell|nudge)(?:_|$)", re.I)
PROMOTIONAL_BEACON = re.compile(r"(?:^|_)beacon(?:_.*)?_enabled$|^show_upgrade_beacon$", re.I)
AD_FIELDS = {"conversation_ads_hydration_enabled", "ad_browser_prewarming_enabled"}
DISABLING_NAME = re.compile(r"(?:^|_)(?:disable|disabled|hide|hidden|block|blocked|deny|denied|skip|suppress|remove)(?:_|$)", re.I)


def behavior_value(name, value):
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


def apply_behavior_policy(config):
    result = copy.deepcopy(config)

    def visit(value, name=""):
        if not isinstance(value, dict):
            return
        if (AD_FIELDS.intersection(value) or OPTIONAL_BEHAVIOR.search(name)) and type(value.get("enabled")) is bool:
            value["enabled"] = False
        for name, original in list(value.items()):
            value[name] = behavior_value(name, original)
            visit(value[name], name)

    for section in SECTIONS:
        for rule_id, row in result.get(section, {}).items():
            if section == "feature_gates" and rule_id in GATE_DEFAULTS:
                row["value"] = GATE_DEFAULTS[rule_id]
            else:
                if section == "layer_configs" and rule_id == "chatgpt_client_sessions":
                    row["value"]["enabled"] = False
                visit(row.get("value"))
    return result
