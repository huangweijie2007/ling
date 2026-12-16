# AI 助手多会话支持（修复「新会话顶掉旧会话」）

日期：2026-12-04 ｜ 版本基线：?v=2100

## 一、根因与方案

- 根因：GET /api/ai/session 只回最新 active 会话；前端「新会话」只清内存；ended 会话被 status='active' 过滤彻底不可见。数据未丢，UI 不可达。
- 方案：后端补会话列表/指定会话接口 + 会话标题落库；前端 assistant 板块加「会话历史」下拉面板，支持新建（真新建）、切换、续聊、ended 只读回看、刷新停留。

## 二、接口说明

### 1. GET /api/ai/sessions —— 会话列表（新增，server.py L3155-3206）

- 鉴权：require_user（未登录 401）；仅查当前用户（user_id 过滤）。
- 参数：无。上限 50 条，按 updated_at 倒序。
- 响应：
```json
{"sessions":[{"id":"as-xxx","title":"首条用户消息前30字或「新会话」","status":"active|ended","createdAt":毫秒,"updatedAt":毫秒,"messageCount":4}]}
```
- 标题兜底：title 列为空的存量会话，读该会话首条用户消息前 30 字（去换行）；完全无消息显示「新会话」。

### 2. GET /api/ai/session —— 会话消息（改造，server.py L3209-3291）

- 不带 id：保持旧行为（最新 active 会话 + 最近 30 条消息），响应结构兼容并新增 title/status/messageCount 字段。
- 带 `id=<sid>`：返回指定会话（含 ended）。跨用户/不存在一律 404（不泄露存在性）。
- **长会话截断方案：上限 200 条（SESSION_HISTORY_LIMIT，server.py L2069），按最新 200 条返回（即最新优先截断）；响应带 `total`（消息总数）与 `truncated`（bool）标记。** 已验证 210 条会话返回第 11-210 条共 200 条 + truncated=true。

### 3. POST /api/ai/coach（不变，兼容性说明）

- 传入 ended/不存在/他人的 sessionId 时自动新建会话（server.py L2960-2966 校验 active），meta/done 事件回新 sessionId。这即「ended 会话下发言自动开新会话」的机制，旧会话保持 ended 不变。
- 新增标题落库：写首条用户消息后 `UPDATE ai_sessions SET title=… WHERE id AND user_id AND title=''`（幂等，server.py L3006-3013）。归档新建的会话与存量空标题会话在下次发言时也会补上标题。

### 4. POST /api/ai/session/end（不变）

- require_user；他人会话 404（已验证）。finalize_session 生成 L3 摘要与 L2 档案更新的机制未动。

## 三、迁移说明

- ai_sessions 表补列：`title VARCHAR(200) NOT NULL DEFAULT '' AFTER status`。
- 实现位置：init_database 内幂等补列（server.py L386-391，SHOW COLUMNS → ALTER TABLE），建表语句同步更新（L217-226，新装环境直接带列）。启动即生效，无需手工执行。
- 存量数据：不回填、不改行；标题在列表接口兜底显示 + 下次发言时落库。

## 四、改动文件与行号

### server.py
| 内容 | 行号 |
|---|---|
| 常量 SESSION_HISTORY_LIMIT=200 | L2069 |
| 迁移：ai_sessions.title 幂等补列 | L386-391 |
| 建表语句加 title 列 | L217-226 |
| coach 标题落库（幂等） | L3006-3013 |
| 新增 GET /api/ai/sessions | L3155-3206 |
| 改造 GET /api/ai/session（id 参数 + 200 条截断） | L3209-3291 |

### app.js（assistant 板块）
| 内容 | 行号 |
|---|---|
| assistantState 扩展（status/sessions）+ localStorage sid 读写 | L4472-4484 |
| 会话列表拉取/渲染/开关/输入区状态 | L4524-4579 |
| assistantOpenSession（切换/加载/失败回退） | L4581-4606 |
| assistantRenderSession（气泡重放 + 工具行 + ended 提示） | L4608-4631 |
| assistantRestoreLatest + loadAssistant（刷新停留：localStorage sid → 失效回退最近 active） | L4633-4652 |
| sendAssistantMessage：meta 事件（ended→新会话提示 + 保存 sid）、done 事件（保存 sid + 刷新列表） | L4876-4885、4897-4910 |
| 结束会话按钮（保留 sid、status=ended、刷新列表） | L5101-5125 |
| 新会话按钮（真新建：清视图不动旧会话、清 sid、刷新列表） | L5127-5145 |
| 会话历史面板交互（开关/选择/外点关闭/Esc） | L5147-5172 |

### index.html
- assistant 视图区顶部栏 + 会话列表面板结构：L234-252（原 .assistant-ops 三个按钮移入顶部栏，行为不变）。

### style.css
- 文件末尾追加「AI 助手 · 会话历史」段：L4913-5132。纯新增段，不动既有段落；暗色=赛博切角（clip-path/--cy-*/--fx/--cut）+ 霓虹徽标，亮色=浅玻璃（blur+阴影）；含空态、滚动条、aria-expanded 态、prefers-reduced-motion 降级。

## 五、验收记录

语法：`python -m py_compile server.py` 通过；`node --check app.js` 通过；style.css `{`/`}` 计数 1244/1244 相等。

功能用例（browser_notify 账号，暗色主题，?v=2100 强刷）：
- a. 会话 A 对话 → 「新会话」→ 会话 B 对话 → 列表同时显示 A、B，标题/时间/消息数/状态正确，当前会话高亮。✓
- b. 切回 A：4 条历史 + 2 个工具行（复盘统计/读取任务）完整重放；续问「我们刚才聊到哪了」回答基于 A 历史（sessionId 不变）。✓
- c. 刷新页面：停留上次所在会话 A，6 条消息完整恢复（localStorage sid → 指定会话接口）。✓
- d. 结束会话 A：列表标记「已结束」仍可查看，输入区 placeholder「该会话已结束…」；在其下发言自动开新会话 C（列表出现且 current），A 数据与 ended 状态不变。✓
- e. 24 条消息触发自动归档：C 转 ended（24 条可见），新会话自动开启；打开 C 完整回看 24 条；finalize_session 的 L3 摘要已生成（/api/ai/memory summaries 可见「归档压测会话」）。✓
- f. 隔离：未登录 GET /api/ai/sessions、GET /api/ai/session?id=xxx → 401；账号 B（t4_a_ufnufh）列表只见自己的 4 个会话；伪造账号 A 的两个会话 id 访问详情与 end 均 404。✓
- 长会话：210 条消息会话 → 返回最新 200 条 + total=210 + truncated=true（截断方案见第二节）。✓

回归：
- T1 读任务（读取工具行）、T2 建任务（AI 直接创建成功）、T3 改任务（days=5 生效）、T4 复盘（复盘统计工具行）均正常；流式渲染正常；L2/L3/L4 记忆接口正常。
- 任务 CRUD/打卡/日历 doneDates、通知中心代码零改动；通知轮询日志正常；Console 无 error。
- 备注：coach 工具集本就不含删除任务（旧 assistant/exec 通道才有），非本次回归。

截图（deploy/sessions-accept/）：
- dark-sessions-panel.jpg：暗色赛博切角面板，徽标霓虹/灰阶两态，当前会话左侧霓虹条高亮。
- light-sessions-panel.jpg：亮色浅玻璃面板，无霓虹，对比度达标。

## 六、遗留项（可选化）

1. 会话删除 / 重命名 / 搜索：列表接口与 UI 已预留 data-sid 结构，后续可加 DELETE /api/ai/sessions/<id> 与重命名接口（均需 user_id 过滤）。
2. ended 会话续聊策略：当前固定为「在其下发言自动开新会话（旧会话保持 ended）」；如需「重新打开 ended 会话继续聊」，可在后端加 status 回置接口，前端去掉只读提示即可。
3. 列表分页：当前上限 50 条（updated_at 倒序），更早的会话不可见；如需全量可加 before/offset 游标分页。
4. 指定会话消息 200 条截断：前端未展示 truncated 提示，后续可在面板加「仅显示最近 200 条 / 共 N 条」。
