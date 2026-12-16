# AI 助手第三片：日历复盘 T4 + 部署清单（2026-12-04）

## 一、T4 工具改动清单（含行号）

### server.py

| 内容 | 行号 | 说明 |
|---|---|---|
| COACH_SYSTEM_PROMPT 规则 3a（复盘提示词） | L2255 | 「用户要复盘或问本周/本月表现时，先调用 review_stats（period=week 或 month）拿真实聚合数据，数字必须与工具输出完全一致，禁止心算或编造」 |
| COACH_TOOLS 增加 `review_stats` schema | L2341 | 参数 `period`，enum `["week", "month"]`，描述要求必须通过该工具取数 |
| `tool_review_stats(cur, uid, period="week")` | L2592-L2718 | 只读聚合：按日历视图同源口径逐日判定完成态，输出三板块 tasks/expected/done/rate/streak/daily/missDays + totals（expected/done/rate/activeDays）。全程仅 SELECT，不写任何表 |
| `run_coach_tool` 增加 review_stats 分支 | L2729-L2741 | 摘要格式：`"{label}复盘（start~end）：完成 {done}/{expected}（{rate}%），活跃 {activeDays} 天"`，随 SSE `tool` 事件展示给用户 |

### app.js

| 内容 | 行号 | 说明 |
|---|---|---|
| `assistantToolName` 增加 `review_stats → "复盘统计"` | L4694 | 工具过程行显示中文名 |
| `refreshAssistantViews` 守卫收窄（crash 修复） | L4609-L4621 | 见「四、回归问题记录」 |

### 复盘提示词约束（规则 3a 原文要点）

- 触发：用户要复盘，或问「这周 / 本周 / 这个月 / 本月表现」；
- 必须先调 `review_stats`（period=week 或 month）取真实聚合数据；
- 回答中的数字（完成率、完成/应做、连续天数、缺失日期）必须与工具输出完全一致；
- 禁止心算、禁止编造；无数据时如实说明。

## 二、口径说明（对齐日历视图 calCollect）

`tool_review_stats` 的逐日完成判定与前端 `calCollect`（app.js）同源：

| 情形 | 判定 |
|---|---|
| 任务整体完成（done >= days） | 其 [start_date, end_date] 区间内每天计完成 |
| 学习/锻炼按次任务（unit=times） | 单次点击不算某日完成，仅整体完成后区间逐日计 |
| 其余任务 | done_dates 命中该日计完成；无 done_dates 的旧数据兜底 last_done_at 当日 |
| 完成率 | 任务日期区间 ∩ 复盘周期内，完成天 / 应做天（区间外不计入分母） |
| 连续天数 streak | 从今天往回数「板块当日有任务且当日全部完成」；今天未完成不打断（从昨天起算）；板块当日无任务的日子跳过不算断；只在复盘周期内数 |
| missDays | 周期内「当日有任务但未全部完成」的日期（含今天未完成） |
| activeDays | 周期内至少有一项完成的天数（totals 层） |

周期定义：week = 本周一至今天；month = 本月 1 号至今天（滚动到今天，非完整自然周/月）。

## 三、验收记录

### 1. T4 聚合 + 模型复盘（脚本直调 + 手算对照，17/17 PASS）

测试数据：账号 t4_a_ufnufh（uid 22）三板块各 2 个任务，覆盖最近两周打卡。

| 断言 | 结果 |
|---|---|
| week·study expected=5 done=4 rate=80% streak=4（missDays 含今天） | PASS |
| week·exercise expected=5 done=2 rate=40% streak=1 | PASS |
| week·reading expected=5 done=5 rate=100% streak=5 | PASS |
| week·totals expected=15 done=11 rate=73% activeDays=5 | PASS |
| month·study 4/3、month·exercise 4/2、month·reading 4/4 | PASS |
| 模型复盘答复：73%、11/15、80%、40%、100%、连续天数、缺失日期全部与工具输出一致 | PASS |
| 账号 B（t4_b_ufnufh，uid 23）复盘看不到 A 的数据（只返回 B 自己的空数据） | PASS |
| 未登录调 /api/ai/coach → 401 拦截 | PASS |

### 2. 清单自检（deploy_checklist.md，20/20 PASS）

- 章节 A-J 十节齐全；
- cron 5 条（计划生成/提醒触发/数据库备份/记忆维护/通知清理），每条含 crontab 行模板、执行用户、日志路径；
- 全文 grep 无 SMTP / Web Push / VAPID / Service Worker 等废止外发通道字样；
- 正文 19 处 [待填]，文末待填写表覆盖全部配置项（含站内推送轮询间隔/保留天数/单用户上限、KEY_ENCRYPTION_KEY 等）。

### 3. 命令可执行性抽验（3 条）

| 命令 | 核对方式 | 结果 |
|---|---|---|
| systemd 单元文件（ExecStart/Restart/WantedBy 等键） | INI 结构解析 | PASS |
| .env 样例 | KEY=VALUE 格式断言（无空格、无引号残留） | PASS |
| mysqldump + find -mtime +7 -delete 备份脚本行 | 结构断言（本机 bash 不在 PATH，bash -n 退化记录） | PASS |

### 4. 浏览器回归（4 项）

| 项 | 结果 |
|---|---|
| 「帮我复盘这周」→ 工具过程行「复盘统计 · 完成」渲染 | PASS |
| 流式复盘答复含真实百分比（73%、11/15 等） | PASS |
| 学习/日历/主题切换正常 | PASS |
| 助手回复 done 到达时停在非任务板块 → Console crash | **FAIL → 已修复**（见下） |

## 四、回归问题记录（第一片遗留缺陷，属教练对话功能面内）

**现象**：浏览器回归中，AI 复盘回复流式完成（done 事件）时若用户已切到日历板块，Console 报
`Unhandled Promise rejection: Cannot read properties of undefined (reading 'slice')`。

**根因链**：`refreshAssistantViews()`（app.js）原守卫为 `if (SECTIONS[current]) renderSection(current)`，
current 为 calendar / quit / assistant 时也会命中 → `renderStats(section)`（L329-330）**在 wrap 守卫之前**
调用 `getTasks(section)` → `tasksCache["calendar"]` 为 undefined → `.slice` 崩溃，且该 promise 无 catch。

**修复（最小守卫收窄）**：L4609-L4621，仅任务板块重渲染列表；calendar 走 `renderCalendar()`，
quit/assistant 不重渲染（无任务缓存）：

```js
function refreshAssistantViews() {
  return loadTasks().then(function () {
    updateNavCounts();
    // 仅任务板块重渲染列表：日历/坚持/助手没有任务缓存，
    // renderStats 会在守卫前调 getTasks(section) 导致 tasksCache[section] 为 undefined
    if (current === "calendar") {
      renderCalendar();
    } else if (ORDER.indexOf(current) >= 0) {
      renderSection(current);
    }
    if (current === "account") loadAccountStats();
  });
}
```

**验证**：node --check app.js 通过；python -m py_compile server.py 通过；app.js 为静态文件，刷新即生效，无需重启服务。

## 五、deploy_checklist.md 交付说明

- 路径：`deploy/deploy_checklist.md`，Linux 照做版，章节 A-J：
  - A 前提（Linux 云主机、域名、HTTPS；无外发依赖）
  - B 应用部署（上传、venv+requirements.txt、gunicorn、systemd 单元模板）
  - C 配置与密钥（.env chmod 600，仅含 DB 口令与 KEY_ENCRYPTION_KEY；.gitignore 覆盖）
  - D 数据库与迁移（MySQL 仅监听本机/内网、建库建账号、迁移执行与回滚：done_dates、user_id 整改、api_keys 表）
  - E cron 定时任务 5 条（计划生成/提醒触发/数据库备份 mysqldump 每日+7 份滚动/记忆维护/通知清理），每条含 crontab 行模板、执行用户、日志路径
  - F 站内推送配置（轮询间隔、通知保留天数、单用户上限、通知类型清单、未读角标行为）
  - G 密钥管理（KEY_ENCRYPTION_KEY 生成与轮换、key 初始导入、全表重加密、.env 与 DB 备份分开保存）
  - H 备份与回滚（代码快照、DB 恢复演练、回滚顺序：代码→迁移→配置）
  - I 上线安全处置（测试账号删除/强口令、弱口令重置、注册策略与限流预留）
  - J 上线验收（双账号隔离交叉验证、agent 用例、通知收发、cron dry-run、备份恢复演练）
- 所有服务器配置值一律 [待填] 留空，文末汇总「待填写表」（配置项/含义/示例格式/当前值留空）；
- 外发通道已废止：本清单不含任何外发配置，也无 SMTP/浏览器推送字样。

## 六、遗留项与上线顺序建议

### 遗留项（待用户指令）

1. **附录A方案确认后的三步**：算法开关 `API_KEY_ALGO` 切 `aes-256-gcm` → key 初始导入脚本 → .env 删明文 key + 全表重加密脚本执行（当前 fernet-v1 过渡态，resolve_api_key 仍保留 .env 回退分支）；
2. deploy_checklist.md 待填写表全部配置项需用户确认后填写；
3. 上线前 I 章节处置：本地测试账号（t4_a_ufnufh / t4_b_ufnufh / browser_notify 等）在生产库删除或重置强口令。

### 建议上线顺序（与清单章节对应）

1. **C 配置与密钥**：先落 .env（DB 口令 + KEY_ENCRYPTION_KEY）与 .gitignore；
2. **D 数据库与迁移**：MySQL 监听收紧 → 建库建账号 → 跑迁移（done_dates、user_id、api_keys）；
3. **B 应用部署**：venv + gunicorn + systemd 守护开机自启；
4. **E cron**：5 条任务先 --dry-run 验证再挂载；
5. **J 上线验收**：双账号隔离交叉验证 → agent 各用例 → 通知收发 → 备份恢复演练；
6. **I 安全处置**最后执行（删除测试账号、弱口令重置、限流确认）。
