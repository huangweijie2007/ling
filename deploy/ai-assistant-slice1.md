# AI 助手第一片：教练式对话 + 自动建/改任务（2026-12-04）

## 一、现状盘点（改动前）

### 1. AI 助手链路（旧）

| 层 | 位置 | 现状 |
|---|---|---|
| 前端视图 | index.html assistant 板块 | #assistantMessages / #assistantChips / #assistantForm / #assistantInput / #assistantMic / #assistantSend / #assistantHint，chips 为 `data-assistant-prompt` 按钮 |
| 前端逻辑 | app.js `assistantState`(L4472) → `sendAssistantMessage`(L4669) | `apiJson POST /api/assistant/chat`，`slice(-12)` 条消息，**同步 JSON、非流式**；回复含 `actions` 时渲染预览卡 → 用户点「执行操作」→ `POST /api/assistant/exec` |
| 服务端代理 | server.py `/api/assistant/chat`(L1648) | `ai_config(uid)`(L1288) 解析密钥（用户自配 `user_settings.ai_key` Fernet 密文 → DOUBAO_* env → AI_* env）；`ai_complete()`(L1319) urllib **同步非流式**调 `/chat/completions` |
| 动作执行 | server.py `/api/assistant/exec`(L1696) | 服务端写：create_task / complete_task / delete_task / update_task；client 动作：set_theme / set_background / navigate / open_checkins |
| 模型 | .env `AI_MODEL=deepseek-chat`、`AI_API_KEY=sk-…`、`AI_BASE_URL` | 无工具调用（function calling），靠 ASSISTANT_SYSTEM_PROMPT(L58) 里的 JSON 动作规范 |
| 历史存储 | 无 | **数据库无任何 AI/会话表**，对话仅前端内存 slice(-12)，刷新即失 |

### 2. 数据库（改动前）
users / tasks / quit_habits / quit_failures / user_settings / daily_progress，全部带 `user_id` 外键（隔离整改已审计 P2）。无 AI 相关表。

### 3. 与四能力 agent 的差距清单

| 能力 | 改动前差距 |
|---|---|
| 教练式对话（记忆四层 + 读工具） | 无会话持久化（L1）、无用户档案（L2）、无摘要归档（L3）、无周度画像（L4）；无结构化读工具，靠把任务列表拼进 system 提示 |
| 自动建/改任务（T2/T3 写工具） | 无 function calling；动作需用户在预览卡二次确认，非 agent 循环 |
| 日历复盘（done_dates 聚合读工具） | 无 T4 聚合工具（本期也未做，见映射表） |
| 主动规划提醒（cron + 推送 + SMTP） | 无计划表、提醒表、推送订阅表；无 cron job；无 Web Push / SMTP 基础设施 |

## 二、四能力 → 工具/基础设施映射表（路线图）

| 能力 | 工具/基础设施 | 状态 |
|---|---|---|
| 教练式对话 | T1 `list_tasks` 读工具 + 记忆四层（L1 ai_sessions/ai_messages、L2 ai_memories kind=profile、L3 kind=summary、L4 kind=weekly）+ SSE 编排循环 | **本期完成** |
| 自动建/改任务 | T2 `create_task`、T3 `update_task` 写工具（含落库回读确认） | **本期完成** |
| 日历复盘 | T4 聚合读工具：按月聚合全任务 done_dates + daily_progress，输出每日完成矩阵喂给模型 | 下期（weekly 接口已聚合本周数据作为雏形） |
| 主动规划提醒 | cron 计划生成 + cron 提醒触发 → 写入站内通知（通知表）→ 前端站内通知中心展示。通知相关表本期只做设计预留，实现归后续切片。字段建议：`notifications(id BIGINT PK AI, user_id INT UNSIGNED NOT NULL + fk_notifications_user CASCADE, kind VARCHAR(20)（plan_reminder/weekly/system）, title VARCHAR(200), body VARCHAR(1000), remind_at BIGINT（触发时间戳）, read_at BIGINT NULL（已读时间）, created_at BIGINT, INDEX idx_notifications_owner (user_id, read_at, remind_at)）`。外发通道（SMTP 邮件、浏览器 Web Push/VAPID/Service Worker）**已取消，不设计不实现** | 下期；cron 挂载点见第四节 |
| 权限边界外（明确不做） | 打卡写工具、删除任务工具 | 本期 coach 提示词明确告知「做不了」，工具层未提供 |

## 三、第一片改动清单（文件与行号）

### server.py
| 内容 | 行号 |
|---|---|
| init_database 新增 4 张表：ai_sessions / ai_messages / ai_memories / api_keys（全带 user_id + `fk_ai_*_user`/`fk_api_keys_user` CASCADE） | L211-L268 |
| 常量：MAX_TOOL_ROUNDS=5、MAX_SESSION_MESSAGES=24、MAX_MEMORY_PROFILE_LINES=40 | L1978-L1980 |
| API key 加密入库（变更同步 2026-12-04）：算法开关 `API_KEY_ALGO="fernet-v1"`（复用既有敏感字段加密），AES-256-GCM 模块已按附录A实现（96-bit nonce、base64(nonce‖ct‖tag)、AAD 绑定 user_id:purpose、主密钥 KEY_ENCRYPTION_KEY）但**保持未启用**，附录A确认后改一行开关即生效 | L1983-L2083 |
| `save_api_key()` / `load_api_key()`：写流程（校验→加密→入库，按版本留痕支持轮换）/ 读流程（取最新密文→内存解密，明文不落盘不写日志不缓存） | L2038 / L2061 |
| `resolve_api_key(user_id)`：api_keys 表该账号 key → 系统/管理员默认 key（user_id NULL）→ .env 过渡回退（附录A确认并初始导入后删除该分支） | L2086 |
| `ai_chat_stream()`：urllib 流式调 chat/completions，tool_calls 按 index 合并 arguments | L2123-L2197 |
| COACH_SYSTEM_PROMPT（教练人设：目标拆解/复盘追问/简洁；任务状态必先调 T1 禁编造；阅读 days=总页数语义） | L2200-L2215 |
| COACH_TOOLS（T1/T2/T3 的 function calling schema） | L2218-L2288 |
| T1 `tool_list_tasks()`：任务列表 + doneToday（与前端 isDoneToday 同口径） | L2335 |
| T2 `tool_create_task()`：清洗 + clamp（学习/锻炼 days 1-365，阅读 1-9999；minutes 0-600；per_day 1-100，阅读强制 1）→ INSERT(user_id) → 回读返回 task_json | L2354 |
| T3 `tool_update_task()`：白名单 title/url/days/minutes/unit/per_day/mode/start_date/end_date/sort，逐字段校验，done/day_count/done_dates 拒改 → UPDATE WHERE id AND user_id → 回读 | L2407 |
| `run_coach_tool()`：统一执行入口 + 摘要 | L2521 |
| `coach_memory()`（L2/L3 注入）、`finalize_session()`（L3 摘要 + L2 profileUpdates 追加/截断40条 + 会话置 ended） | L2553 / L2591 |
| `coach_history()`、`coach_sse()` | L2677 / L2692 |
| `POST /api/ai/coach`：SSE 编排循环（≤5 轮工具，超限强制总结；事件 meta/delta/tool/done/error；`print("[ai:coach] model=… uid=…", flush=True)`） | L2698 |
| `POST /api/ai/session/end`（显式收尾）、`GET /api/ai/session`（刷新恢复）、`GET /api/ai/memory`、`POST /api/ai/weekly`（L4，手动触发） | L2872 / L2897 / L2938 / L2985 |
| 旧路由 `/api/assistant/chat`、`/api/assistant/exec` 保留未动（兼容，已被 coach 取代） | — |

### 前端（仅 assistant 板块）
| 文件 | 内容 | 行号 |
|---|---|---|
| index.html | assistant 视图：kicker/副标题改教练口径；chips 换成四能力场景；新增 `assistant-ops` 三按钮（本周画像/结束会话/新会话） | L212-L232 |
| app.js | `assistantState` 增加 sessionId/restored | L4472 |
| app.js | `loadAssistant()` 增加 GET /api/ai/session 刷新恢复 | L4511 |
| app.js | `assistantToolName` / `assistantToolRow`（工具过程行：名称+参数摘要+完成/失败） | L4685-L4703 |
| app.js | `sendAssistantMessage` 重写：fetch 流式读 `response.body.getReader()`，按 `\n\n` 分帧解析 SSE，打字机渲染 delta、工具行、done 后刷新任务视图 | L4705-L4826 |
| app.js | 三按钮绑定（weekly/end/new） | L4937-L4993 |
| style.css | 末尾追加 `.assistant-tool`、`.assistant-ops`、`.assistant-op`（用 `var(--accent)/var(--stone)/var(--ink)/var(--ws-border)` 现有 token，自动跟随亮/暗/赛博皮肤；未触碰 L3792 起赛博段与 L4143 起聚焦段） | L4085 起 |

### 数据库迁移
幂等 `CREATE TABLE IF NOT EXISTS`，重启即生效，无需手工 SQL。回滚 SQL（如需）：

```sql
DROP TABLE IF EXISTS api_keys;
DROP TABLE IF EXISTS ai_messages;
DROP TABLE IF EXISTS ai_memories;
DROP TABLE IF EXISTS ai_sessions;
```

## 四、Linux 部署要点（供部署清单收录）

```bash
# 生产启动参考（沿用现有 gunicorn 形式）
# gunicorn -w 2 -b 127.0.0.1:5500 server:app   # 注意：SSE 长连接建议 -w 2 起步并加 --timeout 120
# .env 现状（过渡态）：仍含 DEEPSEEK_API_KEY 明文（resolve 回退通道）；附录A确认 + 初始导入后，
#   .env 仅保留 KEY_ENCRYPTION_KEY（32 字节 base64，权限 600）与数据库口令。
```

- 本期 L4 定时触发留 cron 挂载点：`POST /api/ai/weekly` 可被服务器本机 curl 调用（需带登录 cookie；下期实现为无需登录的内部 job 时再挂 crontab）。
- 下期主动提醒的 cron：`计划生成 job（每日晨间）`、`提醒触发 job（每分钟）` → 写入站内通知表，前端站内通知中心展示（无外发通道）；产出按 Linux 约定写入 crontab 清单。

## 五、验收记录

### 1. 语法
- `python -m py_compile server.py` → 通过
- `node --check app.js` → 通过

### 2. 场景验收（脚本 d:\TRAE\.tmp\verify_ai_coach.py，账号 coach_a_hmyjve / coach_b_hmyjve，29/29 PASS）

| # | 项 | 结果 | 证据 |
|---|---|---|---|
| a | 「我今天有哪些学习任务？」流式 + T1 | PASS | SSE 事件 meta/delta/done；tool 事件 `list_tasks · 学习 · 0 个任务 · ok`；meta.model=deepseek-chat |
| b | 「每天 20 页阅读任务从明天开始」T2 | PASS | 阅读页出现「每天阅读 20 页」：unit=day、per_day=1、mode=none、start_date=明天(12-05)、days=420 |
| c | 「改成每天 30 页」T3 | PASS | title 改名 + days=630（30×21），done_dates=[] 未受影响，start_date 仍为明天 |
| d | 「我这周完成得怎么样？」 | PASS | 先调 T1（`全部板块 · 1 个任务`），答复基于真实数据：「0 次打卡，本周没有记录」 |
| e | 记忆 L2/L3/L4 | PASS | session/end 后 L3 摘要「考研目标与任务规划」；L2 档案含「目标是考研，明年12月初试」；新会话答复引用「你的目标是考研」；weekly 画像生成且仅用注入数据 |
| f | 连续工具调用上限 | PASS | 6 步指令：5 轮工具执行后第 6 次按上限收尾，无 error，done 正常 |
| g | 隔离 | PASS | 未登录 coach → 401；B 的 memory 为空、session 不含 A 的会话 |
| h | 模型参数 | PASS | 代理日志：`[ai:coach] model=deepseek-chat uid=9`；meta.model=deepseek-chat |

### 3. 浏览器回归（?v=2000 强刷）
- AI 助手：登录后发送问题，回复流式出现，工具行「读取任务 — 学习 · 0 个任务 — 完成」渲染（截图 ai_assistant_tool_row.jpg）。
- 任务增删：学习板块新建「回归测试任务」→ 出现 → 删除 → 消失。PASS
- 日历：2026/12 渲染正常。PASS
- 主题：亮/暗切换正常，背景跟随。PASS
- Console：无 error（仅 2 条既有 warn：切换主题时自定义背景 id 不存在的容错提示，与本次改动无关）。
- 打卡 → doneDates → 日历链路（接口级）：打卡后 GET /api/tasks 回读 `doneDates=['2026-12-04']`、stats.studyDays=1。PASS
- 「每天阅读 30 页」在浏览器账号下不可见为新账号数据隔离的正常表现（该任务属于脚本账号）。

### 4. key 纪律（按变更同步 2026-12-04 新口径）
- 代码库 grep `sk-…` 无命中；key 不硬编码、不进代码库；前端/HTML/CSS/JS 零引用。
- key 密文入库：api_keys 表 ciphertext 为 `enc:v1:` 密文（fernet-v1），库中无明文（验证：save 后查 ciphertext 前缀）；明文仅内存解密使用，不落盘、不写日志、不缓存、不出现在接口响应/页面（coach 响应只含 meta.model / sessionId / reply / tools）。
- `.gitignore` 含 `.env`。
- 过渡态说明：`.env` 仍暂存 DEEPSEEK_API_KEY 明文作为回退通道（api_keys 表为空时生效）；附录A确认并跑初始导入脚本后从 .env 删除明文，届时 .env 仅存 KEY_ENCRYPTION_KEY 与数据库口令。

### 5. api_keys 加密入库验证（变更同步，脚本 9/9 PASS）
- 表结构：id/user_id/purpose/ciphertext/nonce/algo_version/created_at/updated_at 齐全，user_id NULL=系统默认 key，外键 CASCADE。
- 加密 roundtrip：save_api_key → 库中 ciphertext 无明文（`enc:v1:` 前缀）→ load_api_key 内存解密还原一致。
- 解析优先级：账号自己的 key（api_keys:user）> 系统默认 key（api_keys:system，user_id NULL）> .env 回退（过渡态）；三者切换实测正确。
- AES-256-GCM 模块已按附录A实现（96-bit nonce、base64(nonce‖ct‖tag)、AAD 绑定 user_id:purpose、KEY_ENCRYPTION_KEY 校验）但开关保持在 fernet-v1 未启用；附录A确认后改 `API_KEY_ALGO = "aes-256-gcm"` 即生效。
- HTTP 冒烟：coach 在 env 回退与 api_keys 两种状态下均正常完成 meta/delta/done。

## 六、遗留项与下一片建议

1. **阅读「每天 N 页」语义**：tasks 表无每日页数配额字段（前端阅读任务强制 per_day=1、days=目标总页数）。本期映射：days=N×21（默认周期估算），模型在回复中说明假设并向用户确认。若要精确承载「每天 20 页」，需要给阅读任务加每日配额字段（涉及前端卡片渲染口径，属任务 CRUD 范围，本期不动）。任务书里的 `unit_kind=pages / per_amount=20` 字段在现有 schema 中不存在，验收以实际代码语义为准。
2. **会话摘要触发**：显式 end 与消息数≥24 已实现；后续可加「距上次对话超过 N 天的 active 会话自动收尾」（cron）。
3. **L4 定时**：weekly 目前手动触发，cron 挂载点已列（第四节）。
4. **日历复盘 T4**：weekly 已有本周聚合雏形，下期做按月聚合 + 独立工具。
5. **主动规划提醒（站内通知）**：通知表 notifications 本期只做设计预留（字段建议见映射表）；下期实现 cron 计划生成 + cron 提醒触发 → 写入站内通知 → 前端通知中心展示。外发通道（SMTP/浏览器推送）已取消，不设计不实现。
6. **API key 加密（附录A待确认）**：表结构、save/load 读写流程、resolve_api_key 三级解析已落地（算法开关 fernet-v1）；AES-256-GCM 模块已实现未启用。待「附录A方案确认」后：切换开关 → 跑初始导入脚本（读 .env 明文 key → 加密入库 → 提示删除明文）→ 主密钥轮换脚本（全表重加密）。主密钥丢失密文不可恢复，.env 与数据库备份分开保存。现有 AI 配置 UI 与 /api/ai/config（user_settings.ai_key，Fernet 密文）原样保留，其与 api_keys 表的归并待附录A确认后一并处理。
7. **临时验收脚本**：d:\TRAE\.tmp\ 下三个脚本测完即删，不入库。
