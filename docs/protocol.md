# initialize 请求与云控配置

## 请求内容

抓包中的 URL 查询参数包含 `k`、`st`、`sv`、`t`、`sid` 和 `se`。`k` 携带客户端 SDK key，`st` 和 `sv` 标识 SDK 类型与版本，`se=1` 标识 Statsig 编码。

请求体使用 `btoa(body).split("").reverse().join("")`。恢复过程为反转字符串、Base64 解码和 JSON 解析。客户端资源中有两处对应的编码实现，具体文件、字符偏移和代码摘要见 `rules/client-observations.json` 的 `encodingSource`。

解码后的根字段为：

| 字段 | 含义 |
| --- | --- |
| `user` | 用户与设备的配置评估属性 |
| `hash` | 云端规则名称的表示方式 |
| `deltasResponseRequested` | 是否请求增量响应 |
| `full_checksum` | 云端协议携带的既有字段 |
| `statsigMetadata` | SDK、应用、系统与会话信息 |

`user` 包含 `locale`、`customIDs`、`appVersion` 和 `custom`。抓包中的 `custom` 包含登录状态、内部用户标志、品牌、Windows 系统版本、窗口类型、构建类型、应用会话 ID 和桌面测试版本开关。请求与响应中的用户标识保存在本地受登录保护的请求记录中。

HAR 的响应内容已经是 JSON。响应头记录的 Brotli 压缩由抓包工具处理，读取 HAR 时直接解析其 `content.text`。

## 配置结构

| 类型 | 数量 | 可编辑值 |
| --- | ---: | --- |
| `feature_gates` | 1,460 | `value` 布尔值 |
| `dynamic_configs` | 2,863 | `value` 对象的参数 |
| `layer_configs` | 640 | `value` 对象的参数 |

每个规则保留原始 ID、`version`、`rule_id`、曝光记录与其他元数据。UI 根据目录中的参数路径和类型选择控件。覆盖设置更新 `value`，并用 `local-override` 标记该规则的 `rule_id`。

## 已定位的客户端功能

下列名称直接来自客户端调用；部分名称已经通过主进程和网页视图的属性表取得数字 ID 对应。详细结果见 [客户端配置分析](client-analysis.md)。

| 客户端名称 | 调用体现的功能 |
| --- | --- |
| `codex_browser_bookmarks` | 控制内置浏览器书签及书签导入 |
| `codex-app-auto-archive` | 读取 `inactive_days`，设置自动归档的闲置天数 |
| `codex-app-cca-queued-follow-ups` | 控制 CCA 跟进请求队列 |
| `codex-app-server-queued-follow-ups` | 控制应用服务端跟进请求队列，并检查应用服务版本 |
| `codex_desktop_quic_ssh` | 控制云端 SSH 功能的可用性 |
| `codex_desktop_cloud_previews` | 控制云端预览注册；该路径还包含 Windows 平台限制 |
| `chatgpt_client_sessions` | 从 `enabled` 参数更新桌面客户端会话状态 |
| `codex_feature_overrides_exp_layer` | 对应层配置 `3902942138`，读取实验分配与显式参数，决定本地记忆和记忆整理配置 |

响应中的记忆配置对象还包含 `feature_overrides`、`memories` 和 `codex_dream_memory`。语音听写配置保留模型名称、语音活动检测阈值、缓冲区和平台开关。运行时与插件分发配置保留版本、平台与下载地址。这些含义依据明文参数和客户端调用整理。

## 数字 ID 的客户端引用

客户端 `V1InitializeContainer` 首先使用传入名称直接查询配置对象。扫描 `webview.asar` 和 `app.asar` 得到 1,056 个规则 ID 的字符串引用，记录在 `numericIdReferences` 中，并加入对应规则的 `source`。每条记录包含文件、字符偏移和代码摘要。

| 规则 ID | 功能说明 | 相关参数或调用 |
| --- | --- | --- |
| `2200939124` | 分段选择控件样式 | 控件的未选中样式条件 |
| `3950229590` | 付款界面与购买流程 | 自定义付款界面及各订阅类型的购买参数 |
| `2485740912` | 工作区加入入口 | `cta_variant`，包括加入工作区和加入团队的入口变体 |
| `4161245824` | 图像编辑与图层 | `enable_layer_edits`、图像覆盖编辑和图像列表参数 |
| `3999575910` | 首页与图像界面 | `nova_web_enabled`、图像入口与首页布局参数 |

以上功能说明结合调用位置与响应参数整理，规则目录以 `source` 标记。直接调用扫描得到 300 种标识，其中 43 个为明文名称；语法树分析及包装函数解析得到 1,496 个配置调用位置，涉及 828 个规则标识。

当前抓包中的三个配置类型均使用数字名称。规则目录包含 HAR 与本地或待确认响应中的 4,974 条规则，581 条有客户端引用，110 条引用规则有功能说明。13 个规则的明文名称通过唯一属性表对应确认；记忆层名称通过参数读取逻辑关联。目录另有依据参数整理的说明，均保留相应解析状态。

例如 `1786883712` 对应 `unified_exec`，`1935276618` 对应 `image_generation`，`3902016271` 对应 `guardian_approval`。这些英文功能键来自客户端明确的 `gateName` / `featureKey` 映射。

参数的 `clientRead` 表示客户端直接读取，`clientDefault` 保存多个读取位置一致的缺省值。JSON 编辑器与重放 diff 从 `parameters[].description` 读取悬停说明，并展示字段当前值。

## 默认配置与版本选择

首次启动从规则目录与内置参数值生成配置。功能开关和布尔启用参数默认开启，已识别的禁用开关关闭；数值、字符串和列表保留原值。记忆层显式分配记忆参数及已分析的功能覆盖参数。已有数据库中的配置保持原值。

客户端版本读取 `user.appVersion`，缺少时读取 `statsigMetadata.appVersion`。版本由最多六段数字组成，按数字比较，末尾零不影响匹配。启用的指定版本配置优先于版本范围，范围包含边界；无匹配时返回默认配置。启用的版本范围不能重叠。

请求按规范化后的客户端版本分别保留，默认每个版本十份，可设置为 1 至 1,000。每条记录保存原始请求、解码内容、实际返回配置与独立的重放结果。版本从高到低排列，未知版本排在最后。

重放选择替换时，对当前匹配的配置显示差异，确认后采用选定的本地或云端规则。选择新增时，以重放结果创建指定版本配置。配置修订号用于防止并发编辑覆盖已有更改。
