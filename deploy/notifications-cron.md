# 站内通知中心 + cron 入口（第二片，2026-12-04）

> **状态说明（2026-12-16 复核）**：本文是设计/验收历史记录。`cron_jobs.py` 目前只有 `plan` 与 `memory` 两个子命令；`remind` 与 `clean` 已在 2026-12-11 移除，本文中相关命令与 crontab 行均已标注【待实现】，仅作回溯参考，**不要在生产启用**。上线以 `deploy_checklist.md` 为准。

前置：多用户隔离整改、Agent 第一片（教练式对话+自动建/改任务）已验收。本轮在其基础上新增站内通知中心与 cron 可调用入口。

## 一、改动文件与行号

### server.py
| 内容 | 行号 |
|---|---|
| init_database 新增 3 张表：notifications / ai_plans / reminder_rules（全带 user_id + fk CASCADE） | L270 / L288 / L302 |
| T1 `tool_list_tasks` 输出补 `section` / `sectionLabel`（task_json 是前端形状无板块字段；cron 与模型需要板块归属） | L2395 |
| `api_ai_weekly` 重构：主体抽为 `generate_weekly_report(uid)`（HTTP 路由与 cron 记忆维护共用），路由变薄 | L3035 / L3139 |
| 站内通知中心：`create_notification`（INSERT IGNORE 唯一键去重）、`notifications_unread` | L3155 / L3172 |
| `GET /api/notifications`（未读数+分页列表，limit≤50/offset）、`POST /api/notifications/<id>/read`、`POST /api/notifications/read_all`（全部 require_user，SQL 全带 user_id） | L3180 / L3224 / L3245 |

### cron_jobs.py（新增，独立 CLI）
| 内容 | 行号 |
|---|---|
| 常量：DEFAULT_END_NEAR_DAYS=3、DEFAULT_NOT_CHECKED_TIME="21:00"、保留期 NOTIFY_RETENTION_DAYS（env，默认30）、STALE_SESSION_HOURS=48 | L35-L41 |
| 结构化日志 `log()`（JSON 行到 stdout）、`resolve_users`（--user=用户名/数字id，缺省全部账号）、`load_rules`（用户规则覆盖内置默认）、`notify()` | L43-L102 |
| 计划生成：PLAN_PROMPT_HEADER（禁编造约束）+ `collect_plan_context`（T1 真实任务+累计数据+L2/L3）+ `job_plan`（deepseek-chat→结构化 JSON 存 ai_plans→plan_ready 通知；同 scope 同日已存在则跳过） | L105-L208 |
| 提醒触发 `job_remind`：4 类来源扫描（start_date 到来 / end_date 临近 / 当日未打卡到点汇总 / 计划条目时间点）→ 去重写通知 | L211-L319 |
| 记忆维护 `job_memory`：收尾超期 active 会话（finalize_session 生成 L3 摘要）+ L4 周度画像（本周已有则跳过，--force 重生成） | L322-L362 |
| 通知清理 `job_clean`、`main()`（argparse 子命令 plan/remind/memory/clean，--user/--dry-run/--force/--scope） | L365 / L385 |

### 前端（仅新增通知中心 UI，既有板块零改动）
| 文件 | 内容 | 行号 |
|---|---|---|
| index.html | 铃铛按钮+角标+下拉面板（nav 之后、账号按钮之前） | L83-L97 |
| app.js | 通知模块：NOTIFY_POLL_MS=30000（轮询间隔常量，可配）、渲染角标/列表、轮询（401 停止、登录后重启）、点击标记已读+跳转关联板块、全部已读 | L4997-L5117 |
| app.js | init() 挂载 initNotifications() | L5139 |
| style.css | 末尾追加 .notify-* 样式（自带 dark/light 两态背景，未触碰赛博段 L3792 起与聚焦段 L4143-L4182） | 文件末尾 |

## 二、表 DDL（幂等 CREATE TABLE IF NOT EXISTS，重启即生效）

```sql
-- 站内通知（提醒触达唯一通道；dedupe_key 命中唯一键 = 同一事件只提醒一次）
CREATE TABLE IF NOT EXISTS notifications (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id INT UNSIGNED NOT NULL,
  type VARCHAR(32) NOT NULL,            -- task_start/task_end_near/task_not_checked/plan_item/plan_ready/system
  title VARCHAR(200) NOT NULL,
  body VARCHAR(1000) NULL,
  related_type VARCHAR(32) NULL,        -- section（点击跳转板块）
  related_id VARCHAR(64) NULL,          -- study/exercise/reading/calendar/assistant
  dedupe_key VARCHAR(120) NULL,
  created_at BIGINT NOT NULL,
  read_at BIGINT NULL,
  UNIQUE KEY uq_notifications_dedupe (user_id, dedupe_key),
  INDEX idx_notifications_owner (user_id, read_at, id),
  CONSTRAINT fk_notifications_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Agent 计划（cron 计划生成产出；content 为结构化 JSON：{"summary","items":[{time,text,related}]}）
CREATE TABLE IF NOT EXISTS ai_plans (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id INT UNSIGNED NOT NULL,
  scope VARCHAR(10) NOT NULL DEFAULT 'day',   -- day / week
  plan_date DATE NOT NULL,
  content MEDIUMTEXT NOT NULL,
  model VARCHAR(60) NOT NULL DEFAULT '',
  created_at BIGINT NOT NULL,
  INDEX idx_plans_owner (user_id, plan_date, id),
  CONSTRAINT fk_plans_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 提醒规则（用户级开关与参数；未配置的 kind 用 cron 内置默认）
CREATE TABLE IF NOT EXISTS reminder_rules (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id INT UNSIGNED NOT NULL,
  kind VARCHAR(32) NOT NULL,            -- task_start/task_end_near/task_not_checked/plan_item
  enabled TINYINT NOT NULL DEFAULT 1,
  days INT NULL,                        -- end_date 临近提前量（task_end_near）
  time_of_day VARCHAR(5) NULL,          -- HH:MM（task_not_checked 触发时刻）
  created_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  INDEX idx_reminder_rules_owner (user_id, kind),
  CONSTRAINT fk_reminder_rules_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

回滚 SQL（如需）：

```sql
DROP TABLE IF EXISTS reminder_rules;
DROP TABLE IF EXISTS ai_plans;
DROP TABLE IF EXISTS notifications;
```

## 三、cron 入口使用说明（Linux）

```bash
# 统一格式：python3 cron_jobs.py <job> [--user 用户名或id] [--dry-run] ...
cd /path/to/ling && python3 cron_jobs.py <job> [options]

# 1) 计划生成（当日/当周；同 scope 同日期已生成则跳过；产生 plan_ready 通知）
python3 cron_jobs.py plan --user alice --scope day            # 当日计划
python3 cron_jobs.py plan --scope week --dry-run              # 周计划预演（不写库不调模型）

# 2) 提醒触发（4 类来源；同一事件只提醒一次；未打卡提醒默认 21:00 触发）
# 【待实现】cron_jobs.py 无 remind 子命令（2026-12-11 已移除），以下命令仅作历史参考，勿执行
# python3 cron_jobs.py remind --user alice --dry-run            # 先看将触发清单
# python3 cron_jobs.py remind                                   # 全部账号

# 3) 记忆维护（收尾超过 48h 的会话生成 L3 摘要 + L4 周度画像，本周已有则跳过）
python3 cron_jobs.py memory --user alice --dry-run
python3 cron_jobs.py memory --force                           # 本周画像强制重新生成

# 4) 通知清理（默认保留 30 天；.env 设 NOTIFY_RETENTION_DAYS=天数 可配）
# 【待实现】cron_jobs.py 无 clean 子命令，以下命令勿执行
# python3 cron_jobs.py clean --dry-run
# python3 cron_jobs.py clean
```

- 日志：JSON 行输出 stdout（ts/job/user/action/…），crontab 重定向到日志文件。
- --dry-run 全程只读：不写库、不调模型。
- 密钥走 resolve_api_key（api_keys 密文 → 系统默认 → .env 过渡回退），明文不落盘/不写日志/不进响应。
- 时区：按服务器本地时间（与 Web 应用一致）。

## 四、crontab 规格素材（5 条，频率/时刻 [待填] 由部署确认）

```crontab
# 凌时 cron 素材 —— 部署在 Linux 云主机
# 执行用户：建议专用低权账号（与 Web 应用同属者，能读 .env）；工作目录按实际部署路径调整
# 日志目录建议 /var/log/ling/（mkdir -p + chown 给执行用户）

# 1. 计划生成（建议每日晨间一次；如需周计划另加一条 --scope week）
[待填] [待填] * * * <user> cd /var/www/ling && /usr/bin/python3 cron_jobs.py plan >> /var/log/ling/plan.log 2>&1

# 2. 提醒触发（【待实现】remind 子命令已移除，补齐前不要启用这一行）
# [待填] * * * * <user> cd /var/www/ling && /usr/bin/python3 cron_jobs.py remind >> /var/log/ling/remind.log 2>&1

# 3. 记忆维护（建议每日一次：收尾超期会话 + 周度画像每周一自动生成）
[待填] [待填] * * * <user> cd /var/www/ling && /usr/bin/python3 cron_jobs.py memory >> /var/log/ling/memory.log 2>&1

# 4. 通知清理（【待实现】clean 子命令已移除，补齐前不要启用这一行）
# [待填] [待填] * * [待填] <user> cd /var/www/ling && /usr/bin/python3 cron_jobs.py clean >> /var/log/ling/clean.log 2>&1

# 5. 数据库备份（建议每日凌晨；凭据放 /etc/ling/backup.my.cnf，chmod 600，勿写进代码库）
[待填] [待填] * * * <user> mysqldump --defaults-extra-file=/etc/ling/backup.my.cnf ling | gzip > /var/backups/ling/ling-$(date +\%F).sql.gz
```

backup.my.cnf 模板（部署时手工创建，权限 600）：

```ini
[client]
host=127.0.0.1
user=<备份专用账号>
password="<数据库口令>"
```

## 五、验收记录

### 1. 语法
- `python -m py_compile server.py cron_jobs.py` 通过；`node --check app.js` 通过。

### 2. 接口/CLI 验收（脚本 25/25 PASS，账号 notify_a_* / notify_b_*）
| # | 项 | 结果 | 证据 |
|---|---|---|---|
| 2a-c | remind --dry-run：结构化清单含 task_end_near「临期回归任务还有 1 天到期」，不写库 | PASS | wouldSend=2（start+end 双源命中），GET notifications unread=0 |
| 2d-f | 实跑 sent=2；站内 unread=2；字段正确（type=task_end_near，relatedId=study，body 含任务名与截止日期） | PASS | JSON 日志 + GET /api/notifications |
| 4a-b | 重复触发去重：sent=0 deduped=2，条数不变 | PASS | 唯一键 (user_id, dedupe_key) |
| 2g | 标记已读后角标减一（changed=1） | PASS | POST /read |
| 3a-d | plan --dry-run 输出真实数据上下文；实跑创建计划（planId=1，model=deepseek-chat），summary 引用真实任务名「临期回归任务」，items related∈合法板块 | PASS | JSON 日志 + ai_plans 内容检查 |
| 3e | plan_ready 站内通知产生 | PASS | unread 含 plan_ready |
| 4c-e | 保留策略：插一条 31 天前通知 → clean --dry-run wouldDelete → clean deleted → 通知消失 | PASS | JSON 日志 + GET 列表 |
| 5a-e | 隔离：B 看不到 A 的通知/计划（plans=0 notes=0）；未登录 GET/read_all 均 401；全账号模式可运行 | PASS | |

### 3. 浏览器验收（?v=2001，账号 browser_notify，6/6 PASS，截图 notification_panel.jpg）
1. 登录后侧栏铃铛显示红色角标「2」；
2. 点击铃铛展开面板，2 条通知（任务临近到期/任务今天开始），未读标题 accent 色；
3. 点击「任务临近到期」→ 跳转学习板块、标记已读、角标 2→1；
4. 「全部已读」→ 角标消失。

### 4. 回归（接口级脚本全过）
- 打卡 → doneDates 回读 `['2026-12-04']`、stats.studyDays=1（日历数据源正常）；
- 主题 light/dark 切换正常；
- `/api/ai/weekly`（重构后）正常出画像且仅用真实数据；
- coach 冒烟 meta→done 正常（第一片回归）。

### 5. key 纪律
- cron 与计划生成全部走 resolve_api_key；日志/CLI 输出无 key（grep 脚本日志确认）；ai_plans.model 仅存模型名。

## 六、遗留项与建议
1. **提醒规则管理 UI**：reminder_rules 表已就位，本期无编辑入口（内置默认 3 天/21:00）；后续可在设置板块加规则编辑。
2. **plan 展示**：计划目前存 ai_plans 并经通知触达，AI 助手板块暂无「查看今日计划」入口；建议下期在 assistant 视图或通知详情展示计划全文。
3. **weekly 频控**：/api/ai/weekly HTTP 入口每次调用都重新生成（cron memory 路径有周内去重）；如需 HTTP 侧去重可复用 title LIKE 检查。
4. **通知点击跳转**：related_id 仅支持板块跳转；plan 详情跳转（通知点开看计划全文）待 plan 展示一起做。
5. **未打卡提醒聚合上限**：通知正文最多列 5 个任务名（多则「等 N 项」），如需完整清单可考虑结构化 body。
6. **NOTIFY_RETENTION_DAYS**：读 .env 环境变量，生产部署时按需配置；备份脚本保留份数由服务器侧自行管理（如 find -mtime +N -delete）。
