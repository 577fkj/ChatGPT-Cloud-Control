# 客户端配置分析

分析对象为本机安装包 `OpenAI.Codex_26.1212.5555.0_x64__2p2nqsd0c76g0` 中的 `app.asar` 和 `webview.asar`。分析日期为 2026 年 12 月 19 日。

## 结果文件

| 文件 | 内容 |
| --- | --- |
| `rules/catalog.json` | 管理后台使用的规则名称、功能说明、参数路径、类型、默认值与源码位置 |
| `rules/client-analysis.json` | 客户端引用的规则，以及未出现在本地或待确认配置中的客户端规则 |
| `rules/client-observations.json` | initialize 编码实现、明文调用名称和数字 ID 的字符串引用 |
| `rules/client-semantics.json` | 经源码核对的中文功能与参数说明 |

`catalog.json` 同时写入本地 SQLite 的 `catalog` 设置。JSON 编辑器与重放 diff 使用其中的 `parameters[].description` 生成 key 的悬停提示。

## 覆盖范围

| 项目 | 数量 |
| --- | ---: |
| 遍历的 JavaScript 文件 | 9,859 |
| 保留并分析的 webpack 模块 | 13,354 |
| 提取的配置调用位置 | 1,496 |
| 调用涉及的规则标识 | 828 |
| 规则目录中的配置 | 4,974 |
| 目录中被客户端源码引用的规则 | 581 |
| 引用规则中有功能说明的规则 | 110 |
| 具有明文名称的目录规则 | 14 |
| 具有参数说明的字段 | 842 |
| 具有具体功能说明的参数 | 547 |
| 有明确客户端读取记录的参数 | 359 |
| 有一致客户端默认值的参数 | 324 |
| 客户端中出现、配置中缺少的规则 | 277 |

目录包含 HAR 的 4,963 条规则及本地或待确认云端响应中新增的 11 条规则。增加目录元数据不会采用待确认的云端配置。

14 个明文名称中，13 个通过主进程与网页视图的属性表对应确认；记忆层名称通过相同参数读取逻辑关联，标记为 `source`。全部目录中共有 226 条带有功能说明，其中包含依据配置参数整理、尚未找到直接客户端调用的规则。仅有字符串引用的 ID 不视为已确认功能。

842 个字段说明中，547 个解释具体功能；其余字段记录客户端读取行为或缺省值。尚未解析的功能保留空名称和明确状态。未出现在配置中的 277 条规则单独放在 `outsideConfiguration`，其中 48 条具有明文名称，28 条有功能说明。

## 明文名称对应

以下对应来自主进程的明文属性表和网页视图的数字 ID 属性表，两个表具有相同的属性集合。

| 类型 | ID | 明文名称 | 功能 |
| --- | --- | --- | --- |
| gate | `1538937767` | `codex-app-local-thread-store-compression` | 本地会话存储压缩 |
| gate | `2256010998` | `codex-app-cross-host-handoff` | 跨主机会话交接 |
| gate | `1079089693` | `codex-app-thread-timeline-history` | 会话时间线历史 |
| gate | `218512289` | `codex-app-background-paginated-rollout-migration` | 后台分页历史迁移 |
| gate | `1186680773` | `codex_rollout_multi_agent_mode` | 多智能体模式 |
| gate | `3599582195` | `codex_rollout_api_key_model_discovery` | API Key 模型发现 |
| gate | `4157559322` | `codex-share-thread` | 会话分享 |
| gate | `403472035` | `codex_app_enable_new_app_lifecycle` | 应用生命周期管理 |
| gate | `4218407052` | `codex-app-openai-curated-remote-marketplace` | OpenAI 精选远程插件市场 |
| gate | `4226282475` | `codex-app-permission-refresh` | 会话权限刷新 |
| dynamic | `2806118042` | `codex-app-disable-implicit-context` | 按模型关闭隐式上下文 |
| dynamic | `1193530394` | `codex-app-realtime-conversation-prompt` | 实时会话提示词 |
| layer | `1574672957` | `codex_apps_instruction_overrides` | 按模型覆盖应用指令 |

源文件包括 `app.asar/.vite/build/early-bootstrap-916-bfeb7a0114e5adf2.js` 与 `webview.asar/webview/assets/async/785732.d12e4064ba.js`。每条规则的 `source` 记录双方的文件、偏移和代码摘要。

同一方法还确认了配置中缺少的 `codex-app-project-tools`、`codex_rollout_api_key_daybreak`、`codex_rollout_mcp_2026_07_28`、`codex-app-turn-metadata` 和 `codex_vscode_default_personality_assignment_2`。

## 工具功能对应

网页视图模块 `lx63` 直接列出 `gateName` 与 `featureKey` 的对应关系。这些规则的名称仍可能是数字，但其控制的执行功能已经可以读取。

| ID | featureKey | 功能 |
| --- | --- | --- |
| `2815533291` | `local_work_search_mcp` | 本地工作搜索工具 |
| `1786883712` | `unified_exec` | 统一命令执行 |
| `241701189` | `code_mode_buffered_exec` | 代码模式的缓冲执行 |
| `1398371767` | `code_mode_interrupt` | 代码模式中断 |
| `1570710371` | `instant_interrupt` | 即时中断 |
| `4173592727` | `executed_tool_call_metadata` | 已执行工具调用的元数据 |
| `4074240636` | `reasoning_effort_override` | 推理强度覆盖 |
| `3701003275` | `standalone_web_search` | 独立网页搜索 |
| `1156958996` | `collaboration_modes` | 协作模式 |
| `3390468622` | `request_rule` | 请求审批规则 |
| `1935276618` | `image_generation` | 图像生成工具 |
| `138621433` | `image_detail_original` | 原始图像细节 |
| `3902016271` | `guardian_approval` | Guardian 审批流程 |
| `798686840` | `guardian_native_multi_agent_history` | Guardian 多智能体历史 |
| `2701734443` | `tool_search_always_defer_mcp_tools` | MCP 工具延后加载 |
| `18916273` | `skill_catalog_deltas` | 技能目录增量更新 |
| `2036057545` | `output_token_replay` | 输出 token 重放 |
| `1693082043` | `deferred_tool_world_state` | 延后加载工具的环境状态 |
| `2707717541` | `writing_blocks` | 写作内容块 |
| `2508143457` | `concurrent_reasoning_summaries` | 并发推理摘要 |

同一映射表还包含 `shell_snapshot`、`shell_snapshot_v2`、`remote_models`、`responses_websockets_v2`、`config_tools` 和 `step_model_switching` 等未出现在配置中的规则；相关 ID 保存在 `outsideConfiguration`。

## 参数与读取条件

| 配置 ID | 功能与参数 |
| --- | --- |
| `3902942138` | `memories` 和 `codex_dream_memory` 分别控制本地记忆与记忆整理，默认值均为 `true`；`feature_overrides` 采用客户端允许列表中的布尔设置 |
| `763333490` | 异步上下文压缩；`enabled` 控制启用，`model_async_compact_threshold_percent` 要求整数 1 至 100，客户端回退值为 65 |
| `2138468235` | `enable_mcp_apps` 写入 MCP 应用执行配置 |
| `223073164` | `enable_plugins` 控制 apps、plugins、recommended_plugins；另有工具建议与 MCP 信息征询开关 |
| `2553103476` | `guardianv2` 的执行配置，读取时检查参数类型 |
| `1055689174` / `1055689175` | Guardian 第二版、第三版；检查应用服务版本，再采用配置对象和模型规则 |
| `3165814200` | 流式请求重试；间隔初值 300 毫秒，上限 5,000 毫秒，增长系数 1.5，最多 12 次 |
| `603105008` | `retry_stream_requests` 控制是否启用上述重试策略，客户端默认 `false` |
| `3608673692` | SSE 首次打开与字节间隔超时，默认均为 60,000 毫秒 |
| `339548201` | WebSocket 首次空闲超时 5,000 毫秒，后续空闲超时 30,000 毫秒 |
| `2096615506` | 读取 `codex-primary-runtime`，校验后提交给 `primaryRuntime.publishConfiguration` |
| `2144562623` | `tax_types` 提供账单税号格式、标签及支持状态 |
| `1852350085` | `skill_markdown_by_id` 提供内置技能的 Markdown 内容 |
| `3245807637` | `default_dest` 设置链接默认打开位置，还会检查已有用户偏好与首次使用时间 |
| `794043821` | 音频文件听写，启动连接等待阈值默认 10,000 毫秒 |
| `4281766053` | 客户端会话的有效活动、闲置超时和最长持续时间 |

记忆层在存在实验分配时检查 `explicit_parameters`。未显式分配的记忆参数采用 `true`，因此修改 `value.memories` 或 `value.codex_dream_memory` 时还应检查该参数是否由实验显式分配。该读取条件已经写入参数说明。

重试策略针对网络错误及 HTTP 408、409、425、429、502、504。间隔按 `MIN_RETRY_INTERVAL × RETRY_FACTOR` 的次数幂增长，并受 `MAX_RETRY_INTERVAL` 限制。

桌面模块 `NVxK` 还明确把 gate 传给原生应用接口，例如 `2277470408` 控制网站标注所需权限，`2635985366` 控制按需浮层，`1811798529` 控制站点自动认证，`4131705479` 控制内置浏览器历史，`459748632` 控制多窗口，`983842163` 控制截图区域选择。平台、登录状态和原生接口可用性也参与判断。

## 分析方式

工具直接读取 ASAR 中的 JavaScript 文本，并使用 Acorn 解析语法树，不执行客户端代码。它识别配置 API、包装函数、导入常量、属性映射和参数读取；函数参数与局部变量按作用域处理。存在多个候选值时不确定单一对应，默认值不一致时不填写 `clientDefault`。

源码记录的 `offsetUnit` 为 `utf16` 时，偏移使用 JavaScript UTF-16 字符单元；为 `codepoint` 时使用 Python 字符位置。`summary` 提供调用或读取行为的摘要，文件和偏移用于定位原始源码。规则 ID 均来自客户端文本或配置对象中的既有值。

`confidence` 的含义如下：

- `confirmed`：明文名称通过唯一属性表对应确认。
- `source`：客户端调用、功能映射或参数读取支持此功能说明。
- `parameters`：依据配置参数整理的功能说明。
- `unresolved`：尚未获得具体功能说明。

`clientReferenced` 表示发现客户端调用或映射，`featureKeys` 保留执行功能的英文名称。参数的 `clientRead` 表示直接读取；父对象读取不会计为所有子字段分别读取。目录仅保留带说明、读取记录或客户端默认值的参数。分析文件引用目录中的参数信息，每条规则最多保留两处源码摘要。

## 重新生成与验证

在项目根目录的 PowerShell 7 中执行：

```powershell
node --max-old-space-size=6144 tools\inspect_client.mjs 'C:\Program Files\WindowsApps\OpenAI.Codex_26.1212.5555.0_x64__2p2nqsd0c76g0\app' '.scratch\client-static.json'
.\.venv\Scripts\python.exe tools\analyze_client.py --har '.\ab.chatgpt.com_2026_12_19_01_01_57.har' --client 'C:\Program Files\WindowsApps\OpenAI.Codex_26.1212.5555.0_x64__2p2nqsd0c76g0\app' --output '.scratch\base-analysis'
Copy-Item -LiteralPath '.scratch\base-analysis\client-observations.json' -Destination 'rules\client-observations.json'
.\.venv\Scripts\python.exe tools\enrich_client_rules.py --client 'C:\Program Files\WindowsApps\OpenAI.Codex_26.1212.5555.0_x64__2p2nqsd0c76g0\app' --database 'data\state.sqlite3'
.\.venv\Scripts\python.exe -m pytest -q tests
```

基础扫描输出保存在临时目录，基础扫描与规则丰富工具均输出代码摘要。规则丰富工具保留已有元数据和用户补充说明。测试覆盖属性表冲突、包装调用、变量遮蔽、参数默认值、对象读取、重复生成、版本选择、请求保留、JSON 编辑与重放差异。

本次结果来自安装包静态源码与已有配置响应。具体功能在 ChatGPT 客户端中的运行表现尚未逐项验证；云端许可、模型支持和平台条件仍会影响功能生效。
