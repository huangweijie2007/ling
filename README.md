# 凌时（Ridebook）

学习 / 锻炼 / 阅读打卡站，带日历、坚持天数、健身记录与 AI 教练（支持图片识别与语音朗读）。
后端为 FastAPI，业务逻辑集中在 `fastapi_app/core/logic.py`，前端为原生 HTML/CSS/JS（无构建步骤）。

当前版本：**v2.0.0**（入口 `fastapi_app/main.py`，Flask 版本已移除）

## 功能

- **学习 / 锻炼 / 阅读三个板块**：任务增删改、逐日打卡、每日配额、重复规则（每天 / 每周指定日 / 间隔 N 天）、步骤清单
- **日历**：按月查看打卡分布，按板块筛选（学习 / 锻炼 / 全部）
- **坚持天数与连续性统计**：学习天数、连续天数、锻炼天数、旅程天数
- **健身记录**：以 `gym-` 前缀的独立任务体系，与普通任务隔离
- **账号与个性化**：注册 / 登录 / 头像上传、深浅色主题、背景切换、导航顺序自定义
- **AI 教练**（`POST /api/ai/coach`，SSE 流式）：模型 ↔ 工具循环（最多 5 轮），可代你新建 / 完成 / 修改 / 删除任务、切换主题与背景、跳转页面
- **图片识别**：教练对话可附图（jpeg / png / webp，解码后 ≤ 5MB），历史只存 `[图片]` 占位，图片不入库
- **多会话与长期记忆**：会话列表 / 归档 / 重开、单会话 200 条截断、L2 档案 + L3 摘要 + L4 周月画像
- **语音朗读（TTS）**：助手回复完成后用浏览器 Web Speech Synthesis 朗读（`zh-CN`，默认开启，开关存 `localStorage`）
- **站内通知**：铃铛 + 未读角标 + 通知中心

## 技术栈

| 层 | 选型 |
|---|---|
| Web 框架 | FastAPI + uvicorn（38 条路由：35 API + 3 静态） |
| 数据校验 | Pydantic v2 |
| 数据库 | MySQL 8（PyMySQL 直连，启动时 `init_database()` 幂等建表补列） |
| 会话 | itsdangerous 签名 Cookie（`ridebook.sid`，7 天，与旧 Flask 版本逐字节兼容） |
| 密钥存储 | AES-256-GCM（`KEY_ENCRYPTION_KEY`），兼容存量 `enc:v1:` 密文 |
| 前端 | 原生 HTML / CSS / JS，无构建 |
| 语音 | 浏览器 Web Speech Synthesis |

依赖清单见 [requirements.txt](requirements.txt)：`pymysql`、`cryptography`、`werkzeug`、`itsdangerous`、`fastapi`、`uvicorn`、`pydantic`、`python-multipart`。

## 目录结构

```
ling/
├─ fastapi_app/
│  ├─ main.py              # 应用入口：38 条路由 + 静态资源
│  └─ core/
│     ├─ logic.py          # 业务实现唯一来源（60 个业务函数 + 全部常量）
│     ├─ http.py           # 统一 JSON 响应（与旧版逐字节一致）
│     └─ session.py        # 会话 Cookie 签发 / 校验
├─ index.html              # 单页应用外壳
├─ app.js                  # 前端逻辑（视图、任务、日历、AI 教练、TTS）
├─ auth.js                 # 登录 / 注册页逻辑
├─ style.css               # 样式
├─ assets/                 # 背景等静态素材
├─ uploads/avatars/        # 用户头像（运行时生成，不入库）
├─ data/                   # 本地数据（不入库）
├─ cron_jobs.py            # 定时任务：plan / memory
├─ import_api_key.py       # API key 加密入库（导入后自动删除 .env 明文行）
├─ rotate_master_key.py    # 主密钥轮换（全表重加密）
├─ requirements.txt
├─ deploy/                 # 部署清单、决策单、阶段归档文档
└─ docs/SDD/               # 规格说明书 / 技术设计 / 任务清单
```

## 快速开始

### 1. 准备环境

- Python 3.10+
- MySQL 8.x（或 5.7+），已建库建账号

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -U pip
pip install -r requirements.txt
```

### 2. 配置 `.env`（放在项目根目录，权限 600）

```ini
# 数据库（必填）
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=ling
DB_USER=ling
DB_PASSWORD=<数据库口令>

# 会话签名密钥（必填，随机串）：openssl rand -hex 32
SESSION_SECRET=<64 位 hex>
SESSION_COOKIE_SECURE=0

# API key 加密主密钥（必填，32 字节 base64）：openssl rand -base64 32
KEY_ENCRYPTION_KEY=<base64>

# 模型（可选，缺省走 deepseek-chat）
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-chat
# 仅过渡期临时填写，导入 api_keys 后即删除
# AI_API_KEY=sk-...

# 可选
REGISTER_MODE=open          # open / invite / closed
NOTIFY_RETENTION_DAYS=30
PORT=5500
HOST=127.0.0.1
LING_RELOAD=0
```

> 明文 API key 不写进 `.env`：临时填 `AI_API_KEY`（或 `DEEPSEEK_API_KEY`）后跑 `python import_api_key.py`，脚本会加密入库并删除明文行。

### 3. 启动

```bash
# 方式一：模块启动（读 .env 的 PORT / HOST / LING_RELOAD）
python -m fastapi_app.main

# 方式二：uvicorn 直启（多进程，生产用）
uvicorn fastapi_app.main:app --host 127.0.0.1 --port 5500 --workers 2 --timeout-keep-alive 120
```

打开 <http://127.0.0.1:5500> 即可。首次启动会自动建表并补齐缺失列，无需手工执行 SQL。

## 环境变量

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `DB_HOST` / `DB_PORT` | 是 | `127.0.0.1` / `3306` | 数据库地址 |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | 是 | `ridebook` / `root` / 空 | 数据库账号 |
| `SESSION_SECRET` | 是 | `ridebook-dev-secret` | 会话签名密钥，生产必须换随机值 |
| `SESSION_COOKIE_SECURE` | 否 | 关 | HTTPS 就绪后设 1 |
| `KEY_ENCRYPTION_KEY` | 是 | 无 | API key 加密主密钥（32 字节 base64），丢失则 `api_keys` 不可恢复 |
| `AI_BASE_URL` / `AI_MODEL` | 否 | `https://api.deepseek.com` / `deepseek-chat` | 模型服务 |
| `AI_API_KEY` | 否 | 空 | 过渡期明文 key（导入后删除） |
| `AI_SECRET_KEY` | 否 | 回退到 `SESSION_SECRET` | 旧版 Fernet 密文解密用 |
| `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / `DEEPSEEK_API_KEY` | 否 | 空 | 优先级高于 `AI_*` |
| `DOUBAO_BASE_URL` / `DOUBAO_MODEL` / `DOUBAO_API_KEY` | 否 | 空 | 豆包通道 |
| `REGISTER_MODE` | 否 | `open` | `open` / `invite` / `closed` |
| `NOTIFY_RETENTION_DAYS` | 否 | `30` | 通知保留天数 |
| `PORT` / `HOST` / `LING_RELOAD` | 否 | `5500` / `127.0.0.1` / 关 | 仅 `python -m fastapi_app.main` 生效 |

模型 key 优先级：`api_keys` 表（用户自配，AES-256-GCM 解密）→ `DEEPSEEK_*` → `DOUBAO_*` → `AI_*`。

## 数据库

启动时 `init_database()` 幂等完成下列动作，不需要手工迁移：

- 建表：`users`、`tasks`、`daily_progress`、`quit_habits`、`user_settings`、`reminder_rules`、`ai_sessions`、`ai_messages`、`ai_memories`、`ai_plans`、`api_keys`、`notifications`
- 补列：`tasks` 的 `url` / `last_done_at` / `start_date` / `end_date` / `done_dates`、`ai_sessions` 的 `title` 等
- 全表 `user_id` 归属 + `fk_*_user` 外键级联

## 运维脚本

```bash
# 计划生成（当日 / 当周）与记忆维护；支持 --dry-run 预演、--user 指定账号
python cron_jobs.py plan --scope day
python cron_jobs.py memory
python cron_jobs.py plan --scope week --dry-run

# API key 加密入库（幂等，导入后自动删除 .env 明文行）
python import_api_key.py

# 主密钥轮换（先 --dry-run 校验，再实跑）
NEW_KEY_ENCRYPTION_KEY=<新主密钥> python rotate_master_key.py --dry-run
NEW_KEY_ENCRYPTION_KEY=<新主密钥> python rotate_master_key.py
```

Linux 生产部署（systemd + Nginx + cron + 备份 + 安全处置）见 [deploy/deploy_checklist.md](deploy/deploy_checklist.md)，需要提前准备的配置项见 [deploy/deploy-input-checklist.md](deploy/deploy-input-checklist.md)。

## 文档

- [01 规格说明书](docs/SDD/01-规格说明书.md)：用户角色、功能需求、接口契约
- [02 技术设计文档](docs/SDD/02-技术设计文档.md)：分层结构、数据模型、SSE 与图片识别流程
- [03 任务清单](docs/SDD/03-任务清单.md)：阶段划分与提交映射
- [部署清单](deploy/deploy_checklist.md)：Linux 上线步骤
- [配置项清单](deploy/deploy-input-checklist.md)：上线前需填写的参数

## 分支与版本

- `master`：发布分支
- `feature/tts`：语音朗读
- `feature/fastapi`：FastAPI 迁移（已合入 `master`）
- 标签：`v2.0.0` = FastAPI 版本
