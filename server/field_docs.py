import json


RULE_FIELDS = {
    "name": "云端规则标识。", "value": "规则生效的配置值。", "rule_id": "命中的云端规则或本地覆盖标识。",
    "version": "云端规则版本。", "secondary_exposures": "关联规则的曝光记录。",
    "explicit_parameters": "此层配置中显式分配的参数。", "allocated_experiment_name": "分配的实验名称。",
    "is_user_in_experiment": "用户是否参与此实验。", "is_experiment_active": "实验是否处于启用状态。",
    "group_name": "用户所属的实验分组。", "id_type": "规则评估使用的用户标识类型。",
    "passed": "关联功能开关的评估结果。", "gate": "关联功能开关标识。",
}
PARAMETERS = {
    "memories": "控制本地记忆功能。", "codex_dream_memory": "控制记忆整理功能。",
    "feature_overrides": "其他功能的覆盖设置。", "inactive_days": "自动归档前允许的闲置天数。",
    "enabled": "控制此配置是否启用。", "enable_layer_edits": "控制图像图层编辑功能。",
    "cta_variant": "操作入口的界面变体。", "nova_web_enabled": "控制对应的网页界面功能。",
    "chatgpt_streaming_dictation_model_name": "流式语音听写使用的模型名称。",
    "conversation_context_enabled": "控制是否向语音听写提供会话上下文。",
}
RESPONSE_FIELDS = {
    "hash_used": "云端规则名称使用的表示方式。", "derived_fields": "云端根据用户属性派生的评估字段。",
    "evaluated_keys": "此次配置评估使用的用户标识。", "sdkInfo": "配置响应的 SDK 信息。",
    "time": "云端配置的时间。", "has_updates": "响应是否包含配置更新。",
}


def field_descriptions(document, info=None, response=False):
    info = info or {}
    descriptions = {}
    supplied = {tuple(p.get("path", [])): p.get("description", "") for p in info.get("parameters", [])
                if isinstance(p, dict) and isinstance(p.get("path"), list)}

    def visit(value, path):
        if isinstance(value, dict):
            for key, item in value.items():
                current = path + [key]
                if not path and response:
                    description = RESPONSE_FIELDS.get(key, "")
                elif not path:
                    description = RULE_FIELDS.get(key, "")
                    if key == "value":
                        description = info.get("description") or info.get("title") or description
                else:
                    parameter = current[1:] if current[0] == "value" else current
                    description = supplied.get(tuple(parameter)) or (PARAMETERS.get(key, "") if current[0] == "value" else RULE_FIELDS.get(key, ""))
                descriptions[json.dumps(current, ensure_ascii=False, separators=(",", ":"))] = description or "此字段的具体作用尚未解析。"
                visit(item, current)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, path + [str(index)])

    visit(document, [])
    return descriptions
