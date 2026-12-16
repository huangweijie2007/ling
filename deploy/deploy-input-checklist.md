# 部署输入清单（deploy-input-checklist）

> 用途：从 `deploy_checklist.md` 提取全部 `[待填]` 与 `<占位符>`，逐项列出**含义 / 示例 / 获取方式 / 放回清单哪一节**。你填好后直接拷回清单对应位置即可。
> 生成日期：2026-12-04 ｜ 总项数：**37**（含 cron 5 条共 10 个时刻槽位）

---

## A. 前置资源（你需要先拿到，填回清单 A 节 / 待填写表）

| # | 配置项 | 含义 | 示例格式 | 怎么拿 / 怎么生成 | 放回 |
|---|---|---|---|---|---|
| A-1 | 域名 | HTTPS 访问入口 | `app.example.com` | 注册域名 + DNS A 记录指向主机公网 IP | 待填写表 / A 节 L10 |
| A-2 | 服务器 IP | 云主机公网 IP | `203.0.113.10` | 云服务商控制台 / `curl ifconfig.me` | 待填写表 |
| A-3 | HTTPS 证书 | Let's Encrypt 签发 | `certbot certonly --standalone -d app.example.com` | 证书签发自动续期；`SESSION_COOKIE_SECURE=1` 必须 HTTPS | A 节 L11 |
| A-4 | 部署用户 | 低权系统账号 | `ling`（或专用 `ling_deploy`） | `useradd -m -s /bin/bash ling`；与代码目录属者一致，能读 `.env` | 待填写表 / A 节 L14 |
| A-5 | 代码目录 | 应用根目录 | `/var/www/ling` | 约定值，若不同需调整 systemd / cron 路径 | 待填写表 |
| A-6 | 应用端口 | uvicorn 监听 | `5500`（默认） | systemd 模板 `<应用端口>`；反代 443 → 此端口 | 待填写表 / systemd 模板 L34/51 |
| A-7 | worker 数 | uvicorn workers | `2`（SSE 长连接 ≥ 2 起步） | systemd 模板 `<worker数>` | 待填写表 / systemd 模板 L51 |
| A-8 | 超时秒 | uvicorn timeout-keep-alive（SSE 建议 ≥ 120） | `120` | systemd 模板 `<超时秒>` | 待填写表 / systemd 模板 L51 |

## B. 数据库（填回清单 C/D 节 + 待填写表）

| # | 配置项 | 含义 | 示例格式 | 怎么拿 / 怎么生成 | 放回 |
|---|---|---|---|---|---|
| B-1 | 数据库名 | MySQL 库名 | `ling` | `CREATE DATABASE ling CHARACTER SET utf8mb4` | `.env DB_NAME` / 待填写表 |
| B-2 | 数据库账号 | 应用连接账号 | `ling_app` | `CREATE USER 'ling_app'@'127.0.0.1' IDENTIFIED BY '<口令>'; GRANT ALL ON ling.* TO 'ling_app'@'127.0.0.1';` | `.env DB_USER` |
| B-3 | 数据库口令 | 应用连接口令 | 32+ 字符强随机 | `python3 -c "import secrets; print(secrets.token_urlsafe(24))"` | `.env DB_PASSWORD` / 离线密码管理器 |
| B-4 | 备份专用数据库账号 | mysqldump 用（只读即可） | `ling_backup` | `CREATE USER 'ling_backup'@'127.0.0.1' IDENTIFIED BY '<口令>'; GRANT SELECT ON ling.* TO 'ling_backup'@'127.0.0.1';` | `/etc/ling/backup.my.cnf` |

## C. 会话与安全密钥（填回清单 C 节）

| # | 配置项 | 含义 | 示例格式 | 怎么拿 / 怎么生成 | 放回 |
|---|---|---|---|---|---|
| C-1 | SESSION_SECRET | 会话签名密钥（≥ 48 字符） | 64 位 hex 随机串 | `openssl rand -hex 32` | `.env SESSION_SECRET` |
| C-2 | SESSION_COOKIE_SECURE | HTTPS 就绪后设 1 | `0`（HTTPS 部署后改 `1`） | 手动填；HTTPS 未就绪填 0 | `.env` |
| C-3 | KEY_ENCRYPTION_KEY | API key 加密主密钥（32 字节 base64） | base64 编码的 32 字节随机 | `openssl rand -base64 32` | `.env KEY_ENCRYPTION_KEY`；**chmod 600 与 .env 同步** |
| C-4 | DEEPSEEK_API_KEY（过渡） | 临时填进 .env、跑 `import_api_key.py` 后脚本自动删除 | `sk-…`（deepseek 控制台签发） | 首次部署：临时填 → 跑脚本 → 脚本自动删明文行；**目标态 .env 不含任何 API key 行** | 过渡期 .env / 导入后清空 |

## D. 通知与 cron（填回清单 E/F 节 + 待填写表）

| # | 配置项 | 含义 | 示例格式 | 怎么拿 / 怎么填 | 放回 |
|---|---|---|---|---|---|
| D-1 | NOTIFY_RETENTION_DAYS | 通知保留天数（.env） | `30`（默认） | `.env` 直接填整数；cron clean 按此删除超期行（**clean 子命令待实现**） | `.env NOTIFY_RETENTION_DAYS` |
| D-2 | 前端轮询间隔 | 前端拉未读通知的周期（app.js `NOTIFY_POLL_MS`） | `30000`（默认 30s，代码常量） | 改 app.js 第 5011 行附近 `NOTIFY_POLL_MS = 30000`；默认即 30s 无需填 | 待填写表（备注已写默认） |
| D-3 | 单用户通知总量上限 | 通知表 per-user 总行数上限 | `200` | **现状无**；如需需加 cron 收口脚本；默认留空 = 不设上限 | checklist F L168 「值」列（默认空） |
| D-4 | cron ① plan：计划生成 | 建议每日晨间一次，周计划另加 `--scope week` | `0 7`（每日 07:00） | `* * * *` 五列分 时 日 月 周；照用户日常节奏确认 | checklist E L156 前两槽位 |
| D-5 | cron ② remind：提醒触发（**待实现**） | 建议每分钟（保证分钟级精度） | `* * * *`（每分钟） | **固定**，分钟级精度要求；`cron_jobs.py` 暂无 remind 子命令，实现后再启用 | E L160 第一槽位（必为 `*`） |
| D-6 | cron ③ memory：记忆维护（超期收尾 + L4 周度） | 建议每日；周度画像是周一优先 | `0 6 * * 1`（每晨 06:00，周一必跑） | L4 周度画像固定周一；超期收尾每日足够 | E L163 前两槽位 |
| D-7 | cron ④ clean：通知清理（**待实现**） | 建议每周日凌晨 | `0 3 * * 0`（周日 03:00） | 一周一次足够；清理量小；`cron_jobs.py` 暂无 clean 子命令，实现后再启用 | E L167 前两槽位+最后槽位 共 3 槽 |
| D-8 | cron ⑤ DB 备份 | 建议每日凌晨，7 份滚动 | `0 2 * * *`（每日 02:00） | 和 cron ① 错开时间，避免数据库压力重叠 | E L170 前两槽位 |
| D-9 | 备份滚动份数 | find -mtime +N | `7` | checklist E L170 里 `+7` 即保留 7 份；改此处数字即可 | E L170（默认 +7） |

## E. 安全处置（填回清单 I 节 + 待填写表）

| # | 配置项 | 含义 | 示例格式 | 怎么拿 / 怎么填 | 放回 |
|---|---|---|---|---|---|
| E-1 | 测试账号清单 | 上线前 SQL DELETE 目标 | REGEXP 前缀 `^(t4_\|notify_\|coach_\|regress_\|browser_notify\|coach_ui_)` | 生产库先 `SELECT` 核对再 DELETE（见 `cleanup-test-accounts.sql`） | checklist I L218 |
| E-2 | 弱口令重置账号清单 | 生产真实账号中口令较弱者 | `['alice','bob','carol']` | **需要先盘点**：生产库无明文口令；口径 1 = 全部真实账号重置 + 私密渠道下发随机强口令；口径 2 = 只重置注册时间早于某日期 / 纯数字口令用户（需改表） | checklist I L223 + decisions.md a) |
| E-3 | 注册策略 | 开放 / 邀请 / 关闭 | `invite`（**B2 决策建议**） | 见 decisions.md b)；`open` 本地开发用，生产 invite 控制规模 | checklist I L224 + decisions.md |
| E-4 | 登录限流 | Nginx limit_req 参数 | `rate=10r/m burst=5 nodelay` | 见 decisions.md c) | checklist I L225 + decisions.md |

---

## 填完后的操作顺序（与 deploy_checklist.md 对齐）

```
1. 填好本文档 → 逐项拷回 deploy_checklist.md 对应 [待填] / <占位符>
2. 生产库：备份 users 表 → 跑 cleanup-test-accounts.sql 第一段 SELECT 核对 → DELETE
3. 生产 .env：填 KEY_ENCRYPTION_KEY + 临时 DEEPSEEK_API_KEY → 跑 import_api_key.py → 脚本自动删明文 → 重启
4. 生产 .env 最终态核对：无 DEEPSEEK_API_KEY 明文行、KEY_ENCRYPTION_KEY 已填、SESSION_SECRET 已填
5. 生产 .env chmod 600 + chown 部署用户
6. cron 5 条按 D-4…D-8 时刻写入 crontab -u 部署用户
7. deploy_checklist.md G 节 L195 跑 grep -rn "sk-" 无命中确认
8. checklist J 节 7 项逐一跑验收 → 记录结果
9. checklist H 节做一次恢复演练并记录耗时
10. 主密钥 + DB 口令 + 真实账号新口令 → 写入离线密码管理器；.env 与数据库备份分开保存
```

---

## 与清单各节 `[待填]` 对数（必过）

| 清单节 | `[待填]` 数量 | 本表覆盖行 |
|---|---|---|
| E-1 cron plan（分 + 时） | 2 | D-4 |
| E-2 cron remind（分）**待实现** | 1 | D-5 |
| E-3 cron memory（分 + 时） | 2 | D-6 |
| E-4 cron clean（分 + 时 + 周）**待实现** | 3 | D-7 |
| E-5 cron 备份（分 + 时） | 2 | D-8 |
| F 站内推送：轮询间隔 | 1 | D-2 |
| F 站内推送：通知保留天数 | 1 | D-1 |
| F 站内推送：单用户上限 | 1 | D-3 |
| I-1 弱口令重置账号清单 | 1 | E-2 |
| I-2 注册策略 | 1 | E-3 |
| I-3 登录限流 | 1 | E-4 |
| **合计** | **17** | **全部覆盖** |

> 注：cron 5 条一共 10 个 `[待填]` 槽位，已在 D-4…D-8 逐项写明；待填写表末尾 19 个配置项与上表 A–E 完全重合（域名/IP/部署用户/端口/DB 名/DB 账号/DB 口令/SESSION_SECRET/KEY_ENCRYPTION_KEY/NOTIFY_RETENTION_DAYS/轮询间隔/cron 五条时刻/通知上限/测试账号清单/弱口令清单）。
