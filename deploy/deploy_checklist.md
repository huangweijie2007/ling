# 凌时（Ridebook）Linux 部署清单 · 照做版

> 生成日期：2026-12-04。所有 `<占位符>` 与 [待填] 处需部署前确认填写；文末附「待填写表」汇总。
> 通道口径：提醒触达 = 站内推送（铃铛 + 角标 + 通知中心），外发通道已废止，本清单不含任何外发配置。HTTPS 仅用于登录会话安全。
> 代码目录假设 `/var/www/ling`（下文统一，实际路径见待填写表）。

## A. 前提

- [ ] Linux 云主机（Ubuntu 22.04+ / Debian 12+ 均可），规格建议 1C2G 起
- [ ] 域名一枚，A 记录指向主机公网 IP：`<域名>`
- [ ] HTTPS 证书（推荐 Let's Encrypt，`certbot` 签发自动续期）；登录 Cookie 带 `SESSION_COOKIE_SECURE` 时必须 HTTPS
- [ ] MySQL 8.x（或 5.7+）已安装；Python 3.10+
- [ ] 防火墙：仅开放 80/443（SSH 端口按现状）；MySQL **不对公网开放**
- [ ] 部署执行用户：`<部署用户>`（建议专用低权账号，与代码目录属者一致，能读 `.env`）

## B. 应用部署

```bash
# 1. 上传代码（本机执行，或用 git pull；.env 与 data/ 不入库，另行传输）
rsync -av --exclude '.env' --exclude '.git' --exclude 'data/' --exclude 'uploads/' \
  ./ling/ <部署用户>@<服务器IP>:/var/www/ling/

# 2. venv + 依赖（requirements.txt 已随代码提供）
cd /var/www/ling
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -r requirements.txt

# 3. 首次启动验证（前台跑一次，确认建表与 .env 读取正常，Ctrl+C 退出）
.venv/bin/python -m fastapi_app.main

# 4. uvicorn 手动验证（SSE 长连接：workers 2 起步 + 显式超时）
.venv/bin/uvicorn fastapi_app.main:app --host 127.0.0.1 --port <应用端口> --workers 2 --timeout-keep-alive 120

# 5. systemd 单元（守护 + 开机自启）：写入 /etc/systemd/system/ling.service
```

`/etc/systemd/system/ling.service` 模板：

```ini
[Unit]
Description=Ling (Ridebook) web app
After=network.target mysql.service

[Service]
Type=simple
User=<部署用户>
WorkingDirectory=/var/www/ling
EnvironmentFile=/var/www/ling/.env
ExecStart=/var/www/ling/.venv/bin/uvicorn fastapi_app.main:app --host 127.0.0.1 --port <应用端口> --workers <worker数> --timeout-keep-alive <超时秒>
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ling
sudo systemctl status ling          # 应为 active (running)
curl -I http://127.0.0.1:<应用端口>/   # 应返回 200
```

- [ ] Nginx/Caddy 反代 443 → 127.0.0.1:`<应用端口>`（反代需关闭缓冲以支持 SSE：Nginx 加 `proxy_buffering off;`，或 Caddy 默认即可）

  **C1 登录限流（Nginx limit_req）**：
  ```nginx
  # 在 server {} 内部，location /api/login /api/register 之前声明：
  limit_req_zone $binary_remote_addr zone=login_limit:10m rate=10r/m;

  location ~ ^/api/(login|register)$ {
      limit_req zone=login_limit burst=5 nodelay;
      limit_req_status 429;
      proxy_pass http://127.0.0.1:<应用端口>;
      proxy_set_header Host $host;
      proxy_set_header X-Real-IP $remote_addr;
  }
  ```
  应用层无额外限流。
- [ ] 静态目录 uploads/avatars 与 data/ 属主为 `<部署用户>` 且可写

## C. 配置与密钥

`.env`（`/var/www/ling/.env`，`chmod 600`，属主 `<部署用户>`）：

```ini
# 数据库（必填）
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=<数据库名>
DB_USER=<数据库账号>
DB_PASSWORD=<数据库口令>

# 会话（必填，32 字节以上随机串）
SESSION_SECRET=<openssl rand -hex 32 生成>

# 会话 Cookie 安全标记（HTTPS 就绪后设 1）
SESSION_COOKIE_SECURE=<0 或 1>

# key 加密主密钥（附录A已实施：写侧一律 AES-256-GCM；主密钥丢失则 api_keys 密文不可恢复）
KEY_ENCRYPTION_KEY=<openssl rand -base64 32 生成，32 字节 base64>

# 模型（非密配置；key 明文不入 .env——先临时填 DEEPSEEK_API_KEY 跑 import_api_key.py，
# 导入成功后脚本自动删除明文行，.env 目标态不含任何 API key 行）
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat

# 可选：通知保留天数（默认 30）
NOTIFY_RETENTION_DAYS=<天数>

# 可选：注册策略（open=开放 / invite=邀请制 / closed=关闭；默认 open）
# 见 decisions.md b) 决策单；invite 模式需预置 invite_code 白名单
REGISTER_MODE=<open 或 invite 或 closed>
```

- [ ] `chmod 600 .env && chown <部署用户> .env`
- [ ] `.gitignore` 已覆盖 `.env`（随代码提供，部署后 `git check-ignore .env` 确认）
- [ ] `.env` 不进任何备份仓库/代码仓库；数据库口令与主密钥记录在离线密码管理器

## D. 数据库与迁移

```bash
# 1. MySQL 仅监听本机/内网：确认 bind-address
sudo grep bind-address /etc/mysql/mysql.conf.d/mysqld.cnf   # 应为 127.0.0.1 或内网 IP

# 2. 建库建账号（root 进 mysql 后执行）
CREATE DATABASE `<数据库名>` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER '<数据库账号>'@'127.0.0.1' IDENTIFIED BY '<数据库口令>';
GRANT ALL PRIVILEGES ON `<数据库名>`.* TO '<数据库账号>'@'127.0.0.1';
FLUSH PRIVILEGES;
```

迁移说明：应用启动时 `init_database()` 幂等建表/补列，**首次启动自动完成全部迁移**，无需手工 SQL。涉及的历史整改均已内置：

| 整改项 | 机制 | 回滚 SQL（如需） |
|---|---|---|
| tasks 补列 url / last_done_at / start_date / end_date | 启动时 `SHOW COLUMNS` 检测后 `ALTER TABLE` | 见下方 |
| tasks 补列 **done_dates TEXT**（逗号分隔逐日完成态，日历修复核心） | 同上 | `ALTER TABLE tasks DROP COLUMN done_dates;` |
| ai_sessions 补列 **title**（多会话首条用户消息时幂等 UPDATE 写入） | 同上 | `ALTER TABLE ai_sessions DROP COLUMN title;` |
| 全表 user_id 归属 + `fk_*_user` 外键 CASCADE | 建表语句内置 | `DROP TABLE <表>;`（重建后需重导数据） |
| AI 表：ai_sessions / ai_messages / ai_memories / api_keys / notifications / ai_plans / reminder_rules | `CREATE TABLE IF NOT EXISTS` | `DROP TABLE api_keys; DROP TABLE ai_messages; DROP TABLE ai_memories; DROP TABLE ai_sessions; DROP TABLE reminder_rules; DROP TABLE ai_plans; DROP TABLE notifications;` |

- [ ] 迁移演练：在测试库跑一次启动 + 回滚 + 再启动，记录输出
- [ ] 存量数据回填（如从旧库导入）：user_id 归属方案执行前先备份（见 H）

## E. cron 定时任务（cron_jobs.py 现有 plan / memory 两个子命令 + 1 条 mysqldump 备份，频率/时刻 [待填]）

> **口径说明（2026-12-16 核对）**：`cron_jobs.py` 实际只实现 `plan` 与 `memory` 两个子命令；`remind` 与 `clean` **尚未实现**，本文中相关条目已标注「待实现」，上线前不要启用，待补齐后再解注释。

执行用户：`<部署用户>`（与 Web 应用同属者，能读 `/var/www/ling/.env`）。
日志目录：先 `sudo mkdir -p /var/log/ling && sudo chown <部署用户> /var/log/ling`。

```crontab
# 1. 计划生成（建议每日晨间；周计划另加一条 --scope week）
[待填] [待填] * * * <部署用户> cd /var/www/ling && /var/www/ling/.venv/bin/python3 cron_jobs.py plan >> /var/log/ling/plan.log 2>&1

# 2. 提醒触发（建议每分钟：保证计划条目时间点与未打卡提醒的分钟级精度）
# 【待实现】cron_jobs.py 尚无 remind 子命令，先不要启用：
# [待填] * * * * <部署用户> cd /var/www/ling && /var/www/ling/.venv/bin/python3 cron_jobs.py remind >> /var/log/ling/remind.log 2>&1

# 3. 记忆维护（建议每日：收尾超期会话生成摘要 + 周度画像每周一自动生成）
[待填] [待填] * * * <部署用户> cd /var/www/ling && /var/www/ling/.venv/bin/python3 cron_jobs.py memory >> /var/log/ling/memory.log 2>&1

# 4. 通知清理（建议每周；保留期默认 30 天，.env NOTIFY_RETENTION_DAYS 可配）
# 【待实现】cron_jobs.py 尚无 clean 子命令，先不要启用：
# [待填] [待填] * * [待填] <部署用户> cd /var/www/ling && /var/www/ling/.venv/bin/python3 cron_jobs.py clean >> /var/log/ling/clean.log 2>&1

# 5. 数据库备份（建议每日凌晨；7 份滚动由 find -mtime 清理）
[待填] [待填] * * * <部署用户> mysqldump --defaults-extra-file=/etc/ling/backup.my.cnf <数据库名> | gzip > /var/backups/ling/ling-$(date +\%F).sql.gz && find /var/backups/ling -name 'ling-*.sql.gz' -mtime +7 -delete
```

备份凭据 `/etc/ling/backup.my.cnf`（`chmod 600`，root:root 或 `<部署用户>`）：

```ini
[client]
host=127.0.0.1
user=<备份专用数据库账号>
password="<数据库口令>"
```

- [ ] `sudo mkdir -p /var/backups/ling && chown <部署用户> /var/backups/ling`
- [ ] 每条 cron 先以 `--dry-run` 手动跑通再上表（见 J）
- [ ] `crontab -e -u <部署用户>` 写入后 `crontab -l -u <部署用户>` 核对

## F. 站内推送配置（值 [待填]，代码现状见备注）

| 配置项 | 含义 | 代码现状 / 备注 | 值 |
|---|---|---|---|
| 轮询间隔 | 前端拉取未读通知的周期 | app.js `NOTIFY_POLL_MS` 常量，默认 30000ms | [待填] |
| 通知保留天数 | 超期通知由 cron clean 删除 | .env `NOTIFY_RETENTION_DAYS`，默认 30；**clean 子命令待实现，当前无自动清理** | [待填] |
| 单用户通知上限 | 列表接口分页上限 | 现状 limit≤50/次，无总量上限；如需总量上限需新增 cron 收口 | [待填] |
| 通知类型清单 | 触达来源 | task_start / task_end_near / task_not_checked / plan_item / plan_ready / system | 固定 6 类 |
| 未读角标行为 | 展示与清除 | 点击单条标记已读并跳转关联板块；「全部已读」一键清零；401 停止轮询 | 固定行为 |

## G. 密钥管理（附录A：API key 加密入库 · **已确认实施 2026-12-04**）

- **现状**：写侧一律 AES-256-GCM（`API_KEY_ALGO = "aes-256-gcm"`，96-bit nonce、base64(nonce‖ct‖tag)、AAD 绑定 user_id:purpose）；读侧双算法兼容，存量 fernet-v1（`enc:v1:`）密文仍可解
- **key 初始导入**（幂等脚本 `import_api_key.py` 已交付）：
  ```bash
  cd /var/www/ling
  # 前置：.env 已有 KEY_ENCRYPTION_KEY；临时在 .env 填 DEEPSEEK_API_KEY=<明文>
  python3 import_api_key.py
  # → {"ok":true,"imported":N,"skipped":N,"removed":["AI_API_KEY"|"DEEPSEEK_API_KEY"]}
  # 脚本自动从 .env 删除明文 key 行；重复执行安全（库中已有相同 key → skipped；.env 无明文 → 0 操作）
  ```
  兼容旧变量名 AI_API_KEY（本地库 2026-12-04 实跑：imported=1，removed=["AI_API_KEY"]）
- **主密钥轮换**（全表重加密脚本 `rotate_master_key.py` 已交付，支持 --dry-run）：
  ```bash
  cd /var/www/ling
  NEW=$(openssl rand -base64 32)
  NEW_KEY_ENCRYPTION_KEY="$NEW" python3 rotate_master_key.py --dry-run   # 全表逐行解密校验，不写库
  NEW_KEY_ENCRYPTION_KEY="$NEW" python3 rotate_master_key.py            # 实跑：解密→新主密钥重加密回写→回读校验
  # 实跑成功后：把 $NEW 写入 .env 的 KEY_ENCRYPTION_KEY（chmod 600）并 sudo systemctl restart ling；旧主密钥作废
  # 新主密钥也可经 --new-key-file 传入，避免出现在进程列表/命令历史
  ```
  脚本输出 JSON（total / by_algo / decrypt_errors / reencrypted / verify_ok），明文不打印不落盘
- **纪律**（不变）：明文只存在于内存；不落盘、不写日志、不进接口响应；`.env` 与数据库备份**分开保存**——主密钥丢失则 api_keys 密文不可恢复
- [ ] 上线前确认：`grep -rn "sk-" --include="*.py" --include="*.js" /var/www/ling` 无命中

## H. 备份与回滚

```bash
# 代码快照（每次发布前）
cd /var/www/ling && git stash list && git tag pre-<版本号>  # 或 tar 打包：
tar czf /var/backups/ling/code-$(date +%F).tgz --exclude=.venv --exclude=.git /var/www/ling

# DB 恢复演练（每季度或大版本前，在测试库做）
gunzip < /var/backups/ling/ling-<日期>.sql.gz | mysql -h127.0.0.1 -u<数据库账号> -p <测试库名>

# 回滚顺序：代码 → 迁移 → 配置
# 1) 代码：git checkout <上一个tag> && sudo systemctl restart ling
# 2) 迁移：新表为幂等 IF NOT EXISTS，回滚执行 DROP（见 D 节表）；补列为增列，回滚可保留不动
# 3) 配置：还原 .env 备份（cp /var/backups/ling/env-<日期>.bak .env && chmod 600 .env），restart
```

- [ ] 首次上线前完成一次完整恢复演练并记录恢复耗时
- [ ] `/var/backups/ling` 与数据库备份另存异机/对象存储（主密钥与 DB 备份分离保存）

## I. 上线安全处置

- [ ] 删除/禁用测试账号（本次开发验收产生的 t4_*、notify_*、coach_*、regress_*、browser_notify 等前缀账号）：
  ```sql
  SELECT id, username FROM users WHERE username REGEXP '^(t4_|notify_|coach_|regress_|browser_notify|coach_ui_)';  -- 先核对
  DELETE FROM users WHERE username REGEXP '^(t4_|notify_|coach_|regress_|browser_notify|coach_ui_)';              -- 确认后执行（外键 CASCADE 清理归属数据）
  ```
- [ ] 生产真实账号弱口令重置：`<账号清单>`（用 `generate_password_hash` 生成新哈希 UPDATE users；重置前先备份 users 表）[待填]
- [ ] 注册策略：按 B2 决策，邀请制（REGISTER_MODE=invite）；公开注册入口关闭，已建账号登录不受影响
- [ ] 登录限流：按 C1 决策，Nginx limit_req rate=10r/m burst=5 nodelay（反代节已附片段）；应用层无额外限流
- [ ] SESSION_SECRET 已设随机值；SESSION_COOKIE_SECURE=1（HTTPS 就绪后）

## J. 上线验收

1. **双账号隔离交叉验证**：注册 A/B → A 建任务/打卡/通知后，B 的 GET /api/tasks、/api/notifications、复盘统计均看不到 A 数据；A 的会话凭证访问 B 资源返回 401/403；未登录一律 401
2. **Agent 各用例**：问今日任务（T1）/ 建任务（T2）/ 改任务（T3）/ 复盘本周本月（T4）/ 记忆（L2/L3/L4）/ 5 轮工具上限收尾
3. **通知收发**：cron remind 实跑（**remind 待实现，补齐后执行**）→ 铃铛角标 +1 → 点击跳转 → 标记已读 -1 → 全部已读；重复触发不重复通知
4. **cron dry-run**：`cron_jobs.py` 现有子命令 `plan` / `memory` 各跑一次 `--dry-run`，核对 JSON 行日志后实跑一次；`remind` / `clean` 待实现后再补跑
5. **备份恢复演练**：mysqldump 备份 → 测试库恢复 → 抽查 users/tasks/notifications 行数一致
6. **HTTPS 与登录**：HTTPS 访问、登录/登出、`SESSION_COOKIE_SECURE=1` 下浏览器 cookie Secure 属性生效
7. **key 加密验收（附录A，2026-12-04 已在本地库全部通过，上线后复跑）**：
   - a) 密文 roundtrip：save → 库中 ciphertext 为 base64(nonce‖ct‖tag) 且无明文片段 → load 解密还原一致；AAD 换用途/归属解密必须失败
   - b) 存量 `enc:v1:` 密文仍可解（双读兼容）；`rotate_master_key.py --dry-run` 与实跑各一次后解密一致（verify_ok=true）
   - c) 初始导入后 `.env` 无 DEEPSEEK_API_KEY/AI_API_KEY 明文；coach SSE 冒烟正常（meta/delta/done，走 api_keys 系统默认 key）；`cron_jobs.py plan` 与 `memory` 的 `--dry-run` 冒烟正常（`remind` / `clean` 待实现）
   - d) `grep` 代码库无 key/口令残留；接口响应（仅 keyHint 掩码）、页面、运行日志无明文
   - e) 遗留 user_settings.ai_key 读取时一次性迁移入 api_keys 且旧值清空；AI 配置 UI 保存（save_api_key 路径）与掩码回显（keyHint）正常；clear 语义 = 删除该用户 api_keys 行并清空遗留字段

## 待填写表

| 配置项 | 含义 | 示例格式 | 当前值 |
|---|---|---|---|
| 域名 | HTTPS 访问入口 | app.example.com | |
| 服务器 IP | 云主机公网 IP | 203.0.113.10 | |
| 部署用户 | cron/systemd/文件属主 | ling | |
| 代码目录 | 应用根目录 | /var/www/ling | |
| 应用端口 | uvicorn 监听 | 5500 | |
| worker 数 | uvicorn workers | 2 | |
| 超时秒 | uvicorn timeout-keep-alive（SSE 建议≥120） | 120 | |
| 数据库名 | MySQL 库名 | ling | |
| 数据库账号 | 应用连接账号 | ling_app | |
| 数据库口令 | 应用连接口令 | （强随机，离线保存） | |
| 备份专用数据库账号 | mysqldump 用 | ling_backup | |
| SESSION_SECRET | 会话签名密钥 | openssl rand -hex 32 | |
| SESSION_COOKIE_SECURE | HTTPS 后设 1 | 0 / 1 | |
| KEY_ENCRYPTION_KEY | key 加密主密钥 | openssl rand -base64 32 | |
| DEEPSEEK_API_KEY | 过渡期模型 key（导入后删除） | sk-… | |
| NOTIFY_RETENTION_DAYS | 通知保留天数 | 30 | |
| REGISTER_MODE | 注册策略（见 decisions.md b） | open / invite / closed | |
| 轮询间隔 | 前端通知轮询 ms | 30000 | |
| cron 五条时刻 | 计划/提醒/记忆/清理/备份 | 分 时 日 月 周 | |
| 单用户通知上限 | 总量收口（如需） | 200 | |
| 登录限流 | Nginx limit_req 参数 | rate=10r/m burst=5 | |
| 测试账号清单 | 上线前删除对象 | REGEXP 前缀见 I 节 | |
| 弱口令重置账号清单 | 生产真实账号 | username 列表 | |
