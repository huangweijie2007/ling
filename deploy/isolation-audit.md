# 凌时 · 多用户数据隔离审计与部署清单素材

> 审计日期：2026-12-04 · 范围：server.py（全部 API 路由与 SQL）、auth.js、数据库 schema、密钥纪律
> 结论先行：**代码层隔离判定 P2（完整）**；发现并修复 1 个响应正确性缺陷；2 个部署配置项需在 Linux 生产环境落实（清单见第 6 节）。

---

## 1. 隔离现状结论（逐条证据）

### 判定：P2 —— 隔离完整，无跨用户读写路径

**a. Schema 层（server.py `init_database()` L141-L214）**

| 表 | 用户归属 | 约束 |
|---|---|---|
| `users` | 自身（id 主键） | username UNIQUE |
| `tasks` | `user_id INT UNSIGNED NOT NULL` | `INDEX idx_tasks_owner(user_id, section)` + `fk_tasks_user` CASCADE |
| `quit_habits` | 同上 | `idx_quit_owner` + `fk_quit_user` CASCADE |
| `quit_failures` | 同上 | `idx_quit_fail_owner` + `fk_quit_fail_user` CASCADE |
| `user_settings` | `user_id` 即主键 | `fk_settings_user` CASCADE |
| `daily_progress` | `user_id` 复合主键首列 | `fk_daily_user` CASCADE |

归档文档中"未见用户归属字段"的说法与代码不符——所有业务表均已带 `user_id` 且有外键级联，无需补列迁移。

**b. 路由层（server.py，逐条核对）**

- 全部 `/api/*` 受保护路由第一行都是 `uid, err = require_user()`，未登录统一 `401`：
  `/api/me`、`/api/account/stats`、`/api/account/checkins`、`/api/settings`(GET/PUT)、`/api/tasks`(GET/PUT)、`/api/quit`(GET/POST)、`/api/quit/<id>/{start,fail,DELETE}`、`/api/ai/config`(GET/PUT)、`/api/ai/test`、`/api/assistant/chat`、`/api/assistant/exec`、`/api/avatar`
- 公开路由仅 3 个（设计使然）：`/api/register`、`/api/login`、`/api/logout`
- 全部 SQL 逐条核查：**每一处 SELECT/UPDATE/DELETE 均带 `user_id = %s` 参数化过滤**，无字符串拼接注入点。AI 执行助手（`/api/assistant/exec`）的写动作同样在服务端按 `uid` 重查重校（`find_task(cur, uid, ...)`、`WHERE id = %s AND user_id = %s`），不接受前端指定的归属。
- 无任务级资源 ID 端点（PUT /api/tasks/<section> 是整节同步，天然按会话用户操作）。

**c. 会话机制（auth.js + server.py）**

- 形态：**服务端签名 cookie 会话**（Flask session，非 JWT、无前端 token）。cookie 名 `ridebook.sid`，`HttpOnly` + `SameSite=Lax`，有效期 7 天（`PERMANENT_SESSION_LIFETIME`）。
- 前端 `auth.js` 所有请求 `credentials: "same-origin"`，无 localStorage 存凭证。
- 服务端校验位置：每次请求 `require_user()` 读 `session["user_id"]`，签名密钥为 `SESSION_SECRET`。
- 密码存储：werkzeug `scrypt` 单向哈希 + 16 位随机盐（`hash_password()`），不可还原。
- 用户 AI Key 存储：`enc:v1:` Fernet 密文入库（`encrypt_secret()`），解密仅在本服务内存中发生，从不回传明文（接口只回 `keyHint` 掩码）。

### 过程中发现的缺陷（已修复）

| 级别 | 问题 | 修复 |
|---|---|---|
| P2-响应正确性 | `DELETE /api/quit/<id>` 对不属于自己的 habit 返回 `200 ok`（DELETE 因 user_id 过滤实际删了 0 行，**数据未被破坏**，但响应误导） | `server.py` `api_quit_delete`：检查 `cur.rowcount`，0 行时回滚并返回 `404 习惯不存在` |
| P1-部署配置 | `SESSION_SECRET` 未设置时回退内置开发密钥 → 会话 cookie 可被伪造（生产漏配即等于绕过登录） | 启动时打印安全警告；生产部署必须配置（第 6 节清单 D-1） |
| P1-部署配置 | HTTPS 部署默认未开 `SESSION_COOKIE_SECURE` | 新增环境项 `SESSION_COOKIE_SECURE=1`（第 6 节清单 D-2） |

明确保留项：`/uploads/avatars/<file>` 无鉴权公开（头像属公开资源，文件名含 uid+毫秒时间戳不可枚举，业界惯例）；`/api/register` 可枚举用户名（409）——低风险，未改动，如需可后续统一模糊文案。

---

## 2. 整改代码（本次实际改动）

均为「加过滤、加鉴权、加配置」范围内的最小改动，未重构路由、未动前端结构：

1. `server.py` L297：新增 `SESSION_COOKIE_SECURE` 环境项（默认关，`.env` 设 `1` 启用）。
2. `server.py` L1914-L1920：启动时 `SESSION_SECRET` 缺失打印 `[安全警告]`。
3. `server.py` `api_quit_delete`：`rowcount == 0` 时 `rollback()` + 返回 `404`（修复跨用户删除假成功）。

**无需 schema 迁移**：所有表已有 `user_id` + 外键。因此本次没有可执行的"补列迁移 SQL"，也就不存在需要回滚的 schema 变更；生产库验证脚本见 `deploy/sql/verify_isolation.sql`。

---

## 3. 双账号交叉验收记录（2026-12-04，本地测试库 `ling`，28/28 PASS）

```
PASS 服务可达 / 注册 isotest_a / 注册 isotest_b
PASS A 创建任务 (PUT /api/tasks/study 200)
PASS B 看不到 A 的任务（B GET /api/tasks 任务列表为空）
PASS A 自己能看到任务
PASS A 写设置 dark/dark-swallower；B 写设置 light —— A/B 各自读回自己的值，未串号
PASS B 创建坚持习惯
PASS A 操作 B 的习惯 start -> 404
PASS A 删除 B 的习惯 -> 404（修复后）
PASS B 的习惯仍在（未被 A 破坏）
PASS AI exec：A 会话 complete_task("B的习惯") -> 「没找到任务」
PASS 未登录 8 个受保护端点全部 401（GET tasks/settings/me/quit/ai-config，PUT settings，POST assistant/exec，POST avatar）
PASS 归档明文口令登录全部失败（401）：testuser2026/testuser2026、testuser2026/123456、ling/ling123、ling/ling
PASS 测试账号已清理（外键级联清空全部关联数据，残留 0）
```

说明：验收用临时账号 `isotest_a` / `isotest_b`（随机强口令，测试完即删），脚本未落盘到工作区。

---

## 4. 测试库 SQL 验证记录（verify_isolation.sql 的本地执行输出）

```
== 1. 孤儿数据 ==        orphan_tasks/quit_habits/quit_failures/user_settings/daily_progress = 全 0
== 2. 外键完整性 ==      5 张业务表全部挂上 fk_*_user
== 3. user_id 非空 ==    全 0 异常
== 4. 账号清单 ==        （本地库为空，无账号）
== 5. ai_key 入库形态 ==  0 行明文，全部 enc:v1: 密文或空串
```

> 回滚说明：本审计**未做任何 schema 变更**，无回滚对象。未来若新增迁移，先备份再执行：
> `mysqldump -u <user> -p <db名> > backup_$(date +%F).sql`（回滚即 `mysql -u <user> -p <db名> < backup_<日期>.sql`）。

---

## 5. 账号口令卫生

**本地（Windows 开发库）**：`ling` 库当前为空（无 users 表数据——本地数据已被重置）。归档中的 `testuser2026`、`ling/ling123` 在本地已不存在，明文口令登录实测全部 401。

**生产（Linux 云主机，需你确认后执行）**：无法从服务端确认线上口令强度（哈希不可逆）。请照下面清单核对并处置：

```bash
# 1) 列出全部账号（看哈希方法与创建时间；scrypt 为合格）
mysql -u <user> -p <db名> -e "SELECT id, username, created_at FROM users;"

# 2) 若存在 testuser2026 / ling 这类测试账号：确认后直接删除（级联清数据）
mysql -u <user> -p <db名> -e "DELETE FROM users WHERE username IN ('testuser2026','ling');"

# 3) 若需重置某真实用户口令为随机强口令（在项目目录下执行，密码只打印一次）：
python3 -c "from werkzeug.security import generate_password_hash; import secrets; p=secrets.token_urlsafe(14); print('NEW PASSWORD:', p); print('HASH:', generate_password_hash(p, method='scrypt', salt_length=16))"
mysql -u <user> -p <db名> -e "UPDATE users SET password_hash='<上面的HASH>' WHERE username='<账号>';"
# 然后把 NEW PASSWORD 通过私密渠道交给该账号用户，要求首次登录后自行修改。
```

**存量弱口令重置方案（需你确认）**：注册侧已强制 `6-64` 位；建议把最低长度提高到 8 并在 `api_register` 与 `api_login` 加同一套简单强度规则（如禁纯数字/禁与用户名相同）。此项涉及行为变更，等你确认后我再实施，本次未动。

---

## 6. 部署清单素材（供你的清单 D/I 节收录）

**D. 服务端配置（一次性）**
- D-1 `.env` 必须含随机 `SESSION_SECRET`（≥48 字符；缺失时服务启动会打 `[安全警告]`）。生成：`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`
- D-2 若走 HTTPS/反代：`.env` 加 `SESSION_COOKIE_SECURE=1`
- D-3 `.env` 权限收紧：`chmod 600 .env`，且确认 `.gitignore` 已含 `.env`（已确认包含）
- D-4 `AI_API_KEY`（deepseek）只存 `.env`；DB 口令同上；两者均不得出现在任何代码/提交中

**I. 上线后验证（照序执行）**
- I-1 隔离验证 SQL：`mysql -u <user> -p <db名> < deploy/sql/verify_isolation.sql` —— 第 1/3/5 节应为 0 行，第 2 节应见 5 条外键
- I-2 未登录拦截：`curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5500/api/tasks` → 期望 401
- I-3 明文口令封堵：`curl -s -X POST http://127.0.0.1:5500/api/login -H 'Content-Type: application/json' -d '{"username":"testuser2026","password":"testuser2026"}'` → 期望 401
- I-4 双账号交叉：注册两个账号互查任务/设置（与第 3 节记录同步骤）

---

## 7. 用户归属规范（供 agent 工具层新表沿用）

**一句话规范**：凡是存放"某个用户的数据"的新表，必须带 `user_id INT UNSIGNED NOT NULL` 并建外键 `CONSTRAINT fk_<表名>_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`，全部查询按会话 `uid` 过滤；跨用户共享表（如全局配置/字典）除外。

---

## 8. 密钥纪律自检结果

- ✅ `.env` 存在且包含 `DB_PASSWORD`、`SESSION_SECRET`（64 字符）、`AI_API_KEY`（sk-…）；代码通过 `load_env()` + `os.environ` 读取，无硬编码
- ✅ `.gitignore` 已含 `.env`、`uploads/`、`__pycache__/`（本地无 `.git` 目录，首次 git init 时即生效）
- ✅ grep 扫描（模式：`sk-` 长串 / `api_key=` 字面量 / `Bearer <token>` / `password='…'`）：**0 处残留**
- ✅ 数据库 `ai_key` 列全部为 `enc:v1:` 密文或空串，无明文 key 入库

---

## 9. 变更同步（2026-12-04 · 口径更新，已完成部分保持原样）

原「密钥纪律自检」（第 8 节）与验收按下列新口径对齐：

1. **API key 改为加密入库**（原「key 只存 .env、不得写入数据库」约束废止）：
   - 仍然禁止：硬编码进代码、提交进代码库、日志与接口响应泄露明文；
   - key 存储走 `api_keys` 表（密文 + algo_version + nonce + 归属，`fk_api_keys_user` CASCADE），解析层 `resolve_api_key()`：账号 key → 系统默认 key（user_id NULL = 系统/管理员归属）→ .env 过渡回退；
   - 加密算法按附录A（AES-256-GCM）实现但未启用，当前开关为 fernet-v1（复用既有 `enc:v1:` 加密）；实现与验证详见 [ai-assistant-slice1.md](ai-assistant-slice1.md) 第五节；
   - 目标态（附录A确认 + 初始导入后）：`.env` 仅存 `KEY_ENCRYPTION_KEY`（32 字节 base64 主密钥，权限 600）与数据库口令，key 明文不再长期驻留 .env。
2. **第 8 节验收项替换**：`AI_API_KEY 在 .env` 一条改为过渡态说明（上条第 4 点）；其余（grep 无 key 残留、.gitignore 覆盖 .env、密文入库无明文）保持有效。
3. **提醒触达渠道变更**：SMTP 邮件、浏览器推送（Web Push/VAPID）相关内容（如部署清单中引用）一律作废，改为站内通知（cron 触发 → 通知表 → 前端通知中心），见 ai-assistant-slice1.md 映射表。
