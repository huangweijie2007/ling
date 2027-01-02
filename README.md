# 凌时

凌时帮助学生把课程表、学习计划和语音想法转成可执行的任务。用户可在学习、锻炼、阅读板块查看打卡记录，也可以管理待办与坚持目标。
后端为 FastAPI，业务逻辑集中在 `fastapi_app/core/logic.py`，前端为原生 HTML/CSS/JS（无构建步骤）。

当前版本：v3.2.0。打通任务、书架、训练日志、错题和待办。

### V3.2.0

- 任务卡可直接记录错题、训练或打开对应书籍。按任务编号显式关联，书架和阅读任务共用页数。
- 训练可选择同步打卡，独立日志也计入活跃日。到期错题从今天直接复习。待办转换会保留原记录与子项。

### V3.1.0

- 新账号默认进入今天。旧账号的首页和隐藏设置保持不变。学习、锻炼、阅读、到期错题和待办共用一份日程。
- 登录前可试用示例计划。入门模板支持修改、组合和跳过，直接复用任务和计时功能。

### V3.0.1

- 任务按变更保存，冲突时可下载草稿。导入计划会检查重复任务、重复规则和每日容量。
- 按真实打卡日计算周月复盘。备份增加活动明细，恢复之前保留可回退的账号快照。
- 升级时由应用自动建表，旧页面需要刷新。成长中心沿用宽屏布局，成就和商店从我的账号进入。

### V3.0.0

- 成长中心的 AI 成长教练支持手动复盘和个性化建议。
- 可开启每天打开应用时自动复盘，并选择是否自动调整尚未开始的任务时长。调整幅度限制在原时长的 25% 内。

### V2.7.0

- 错题支持间隔复习提醒日期，书架支持页数进度，训练日志记录组数、重量、时长和距离。

### V2.6.0

- 在成长中心领取成就奖励、查看金币余额并兑换装备称号。任务完成记录由服务端结算金币。

### V2.5.0

- 在成长中心的 AI 排期中输入计划或上传视频，预览并编辑任务后确认导入。
- 排期参考已有任务和每日容量。视频转写需要服务器安装 FFmpeg 并配置语音识别服务，计划整理需要可用的 AI 模型。

### V2.4.0

- 从侧栏进入成长中心，按年份查看学习、锻炼和阅读记录。
- 备份导出 JSON 文件。恢复会替换当前账号的任务、待办、坚持、打卡和成长记录，账号密码与密钥不包含在备份中。
- 修正任务完成经验结算及下拉菜单交互。

### V2.3.0 使用说明

- 学习和锻炼的按天任务可选择每天、工作日、指定星期、每周任意 N 天或每隔 N 天。每周按周一至周日计算。
- 在任务卡片选择补签或请假，填写日期及原因。补签可填写次数和实际学习分钟，达到每日次数后累计一天。修改记录可先撤销再填写，经验不会重复发放。请假日从计划中排除，目标天数可在编辑任务时调整。
- 在设置中开启智能提醒，配置每日时间、截止日提醒与免打扰时段。提醒需要页面保持打开，浏览器通知需授权。设置保存在当前浏览器的账号下。

上一期末提交版本：[v2.1.1](https://github.com/huangweijie2007/ling/tree/v2.1.1)。本版移除独立日历入口，保留三个打卡面板，新增核心请求校验与 AI 建任务回执检查。

## 功能

- **学习 / 锻炼 / 阅读三个板块**：任务增删改、逐日打卡、每日配额、重复规则（每天 / 每周指定日 / 间隔 N 天）、步骤清单
- **账号统计**支持按月查看学习、锻炼和综合打卡记录。历史导航中的独立日历会被过滤，旧查询链接会打开首个可见板块。
- **常驻打卡日历**：学习 / 锻炼 / 阅读右侧常驻面板，可拖动或滚轮翻月，显示每日未完成数与「累计 / 连续」天数
- **待办**：圆形分类色勾选、子待办、重复推进（每天 / 每周 / 每月）、优先级、地点、搜索与「进行中 / 今天 / 已完成」筛选、拖拽排序
- **坚持天数与连续性统计**：学习天数、连续天数、锻炼天数、旅程天数
- **账号与个性化**：注册 / 登录 / 头像上传、深浅色主题、背景切换、导航顺序自定义
- **AI 教练**通过 `POST /api/ai/coach` 流式对话，最多调用 5 轮工具，可查询任务、新建任务、修改计划字段、复盘统计和检索本地知识库。完成打卡与删除任务由用户在任务界面操作。
- **图片识别**：教练对话可附图（jpeg / png / webp，解码后 ≤ 5MB），历史只存 `[图片]` 占位，图片不入库
- **视频识别**：教练对话可附视频（mp4 / webm / ogg / mov，本地 ≤ 10MB 或公网 URL），复用视觉模型仅解析画面（无音轨），历史只存 `[视频]` 占位，视频不入库
- **多会话与长期记忆**：会话列表 / 归档 / 重开、单会话 200 条截断、L2 档案 + L3 摘要 + L4 周月画像
- **本地知识库（K2）**：`knowledge/` 下 Markdown 离线分块 + 向量入库（`kb_chunks`），系统提示要求教练遇到资料性问题时调用 `search_knowledge` 检索，回复末尾标注来源文件名；库为空时如实说明未找到
- **语音朗读（TTS）**：助手回复完成后用浏览器 Web Speech Synthesis 朗读（`zh-CN`，默认开启，开关存 `localStorage`）
- **语音输入**：点麦克风录音（最长 60 秒）→ 上传 `POST /api/asr` → 服务端 `qwen3-asr-flash` 转文字填入输入框；服务端不可用时回退浏览器识别
- **修改密码**：账号页填旧密码 + 新密码（8–64 位、不能全数字）即可更新

## 技术栈

| 层 | 选型 |
|---|---|
| Web 框架 | FastAPI + uvicorn（44 条路由：41 API + 1 头像文件 + 2 静态） |
| 数据校验 | Pydantic v2 校验注册、登录、任务批量保存、待办创建与更新、教练对话。业务层继续检查日期、白名单和媒体内容 |
| 数据库 | MySQL 8（PyMySQL 直连，启动时 `init_database()` 幂等建表补列） |
| 会话 | itsdangerous 签名 Cookie（`ridebook.sid`，7 天，与旧 Flask 版本逐字节兼容） |
| 密钥存储 | AES-256-GCM（`KEY_ENCRYPTION_KEY`），兼容存量 `enc:v1:` 密文 |
| 前端 | 原生 HTML / CSS / JS，无构建 |
| 语音 | Web Speech Synthesis（朗读）+ `qwen3-asr-flash`（语音输入） |

依赖清单见 [requirements.txt](requirements.txt)：`pymysql`、`cryptography`、`werkzeug`、`itsdangerous`、`fastapi`、`uvicorn`、`pydantic`、`python-multipart`。

## 目录结构

```
ling/
├─ fastapi_app/
│  ├─ main.py              # 应用入口：44 条路由 + 静态资源
│  ├─ models.py            # 六个写入或对话接口的请求模型
│  └─ core/
│     ├─ logic.py          # 任务、统计、工具编排与数据表定义
│     ├─ kb.py             # 知识库切分、嵌入和检索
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

# 模型（系统级 key 的 base/model 从这里读；账号自配 key 时以设置页保存的 base/model 为准）
AI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
AI_MODEL=qwen3-vl-plus
# 语音识别模型（可选，默认 qwen3-asr-flash）
# ASR_MODEL=qwen3-asr-flash
# 知识库 embedding（可选，默认 text-embedding-v4 / 1024 维，复用系统级 key）
# KB_EMBED_MODEL=text-embedding-v4
# KB_EMBED_DIM=1024
# 仅过渡期临时填写，导入 api_keys 后即删除
# AI_API_KEY=sk-...

# 可选
REGISTER_MODE=open          # open / invite / closed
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
| `AI_BASE_URL` / `AI_MODEL` | 否 | `https://api.deepseek.com` / `deepseek-chat` | 系统级 key 的 base/model 来源；账号自配 key 时改用设置页保存的 base/model（留空回落此处）。需要视觉时填支持 `image_url` 的通道（如 `qwen3-vl-plus`） |
| `ASR_MODEL` | 否 | `qwen3-asr-flash` | 语音输入使用的 DashScope 原生 ASR 模型 |
| `AI_API_KEY` | 否 | 空 | 过渡期明文 key（导入后删除） |
| `AI_SECRET_KEY` | 否 | 回退到 `SESSION_SECRET` | 旧版 Fernet 密文解密用 |
| `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / `DEEPSEEK_API_KEY` | 否 | 空 | 优先级高于 `AI_*` |
| `DOUBAO_BASE_URL` / `DOUBAO_MODEL` / `DOUBAO_API_KEY` | 否 | 空 | 豆包通道 |
| `REGISTER_MODE` | 否 | `open` | `open` / `invite` / `closed` |
| `PORT` / `HOST` / `LING_RELOAD` | 否 | `5500` / `127.0.0.1` / 关 | 仅 `python -m fastapi_app.main` 生效 |
| `KB_EMBED_MODEL` / `KB_EMBED_DIM` | 否 | `text-embedding-v4` / `1024` | 知识库向量模型与维度，走系统级 key |
| `KB_EMBED_BASE_URL` | 否 | 同 `AI_BASE_URL` | embedding 接口地址，一般不用改 |

模型 key 优先级：
- **coach（`/api/ai/coach`）**：`api_keys` 账号自配 key（`user_id` 非空）→ 系统级 key（`user_id IS NULL`）。base/model：账号自配 key 时优先用设置页保存的 `user_settings.ai_base` / `ai_model`（留空回落 `.env`）；用系统级 key 时只读 `.env` 的 `DEEPSEEK_*` → `AI_*`。
- **旧 assistant 兼容路由**：账号 key → 系统 key → `DOUBAO_*` → `.env AI_API_KEY`。
- 页面「AI 配置」保存 key 与 base/model；「测试」按钮用页面填写的值做一次性探测，保存后对 coach 生效（仅限账号自配 key 的场景）。

## 证据边界与未验证项

- 已验证事实只包括仓库内可复现的代码、请求契约与本项目记录的自动化/真机验收；没有验证过的体验结论不能写成用户证据。
- 当前没有已留存的结构化用户访谈、问卷或定量使用数据，也没有可引用的竞品对照测试数据。目标用户、商业假设和竞品定位均是设计假设，不是已验证结论。
- 平台与媒体测试仍有限：Firefox、Safari 和移动端浏览器未完成跨平台实机验证；本项目的浏览器回归主要依赖当前 Chromium 环境；音频、视频和图片能力受所用模型、浏览器编解码、网络及媒体格式限制。
- 任务中的「第一步」、计时反馈和待办挪期持久化属于可回归的产品行为，但最终体验仍需在目标设备上做真实用户测试和可用性抽查。

## AI 配置与已知限制

| 主题 | 说明 |
|---|---|
| base/model 生效方式 | 账号自配 key 时以设置页保存的 base/model 为准（留空回落 `.env`）；用系统级 key 时只认 `.env`，页面里改 base/model 不影响系统级通道 |
| 系统级 key | 加密存于 `api_keys`（`user_id IS NULL`），全站可用；新 key 按 id 递增读取，旧行保留可回滚 |
| 语音输入 | 走服务端 `qwen3-asr-flash`；未配置 key 时回退浏览器识别（国内网络通常 `network` 失败） |
| 视频识别 | 复用系统视觉模型（`qwen3-vl-plus`），仅解析画面、不处理音轨；本地文件 ≤ 10MB 或公网 URL，抽帧 fps 默认 2；超出上游时长/大小限制时返回可读错误并清理本轮占位 |
| 改密入口 | 账号页提供「修改密码」（校验旧密码 + 8–64 位、不能全数字）；忘记密码仍需直接改库或重置脚本 |
| 知识库 | **共享范围与边界**：只索引 `knowledge/` 下的 `.md` / `.txt`，全站共享（`scope=shared`）——任何登录账号的 AI 教练都能检索到同一批片段，**不按账号隔离**。`u:<uid>` 私有 scope 是代码层面预留，但**尚未实现**（没有写库路径；当前数据库 `u:*` 为 0 行）。`knowledge/` 是运维手动构建（`python scripts/build_kb.py`），没有用户上传/编辑入口；改文档后必须重跑脚本才生效。**隐私提醒**：不要把个人隐私（账号、密钥、私人笔记）放进 `knowledge/`，任何账号都能检索到。向量以 JSON 文本存 `kb_chunks.embedding`，检索为全量余弦计算（片段数达数千时需换向量库）；embedding 失败时工具返回空结果、不阻塞对话 |
| 测试账号 | 回归用临时账号需自行清理（`users` 外键级联），上线前确认未混入真实数据 |

## 数据库

启动时 `init_database()` 幂等完成下列动作，不需要手工迁移：

- 建表：`users`、`tasks`、`daily_progress`、`quit_habits`、`quit_failures`、`todos`、`user_settings`、`ai_sessions`、`ai_messages`、`ai_memories`、`ai_plans`、`api_keys`、`kb_chunks`
- 补列：`tasks` 的 `url` / `last_done_at` / `start_date` / `end_date` / `done_dates`、`ai_sessions` 的 `title` 等
- 账号数据通过 `user_id` 关联用户。系统凭据可不绑定用户，知识库用 `scope` 区分可见范围。

## 运维脚本

```bash
# 计划生成（当日 / 当周）与记忆维护；支持 --dry-run 预演、--user 指定账号
python cron_jobs.py plan --scope day
python cron_jobs.py memory
python cron_jobs.py plan --scope week --dry-run

# API key 加密入库（幂等，导入后自动删除 .env 明文行）
python import_api_key.py

# 知识库构建（改完 knowledge/ 文档后重跑；--dry-run 只看分块统计）
python scripts/build_kb.py --dry-run
python scripts/build_kb.py

# 主密钥轮换（先 --dry-run 校验，再实跑）
NEW_KEY_ENCRYPTION_KEY=<新主密钥> python rotate_master_key.py --dry-run
NEW_KEY_ENCRYPTION_KEY=<新主密钥> python rotate_master_key.py
```

Linux 生产部署（systemd + Nginx + cron + 备份 + 安全处置）见 [deploy/deploy_checklist.md](deploy/deploy_checklist.md)，需要提前准备的配置项见 [deploy/deploy-input-checklist.md](deploy/deploy-input-checklist.md)。

## 运行检查

在项目根目录激活虚拟环境，然后执行以下命令。单元测试无需启动数据库或调用在线模型。

```sh
python -m unittest discover -s tests -v
node --check app.js
```

新环境首次启动应使用上面的常规启动命令，让 FastAPI 运行数据库初始化。准备测试账号，确认学习页能打开。未登录请求 `/api/me` 应返回 401。测试智能体前需要配置相应模型和知识库，测试结果见[验收记录](docs/SDD/03-任务清单.md#final-acceptance)。

当前主导航有学习、锻炼、阅读、待办、坚持和 AI 助手，另有账号与设置。旧路径 `/calendar` 返回 404，`/?section=calendar` 由前端回退。模型回复中的建任务结果应与工具回执、任务列表一致。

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
- 标签：`v2.0.0` = FastAPI 版本；`v2.1.0` = 待办板块 + 常驻打卡日历；`v2.1.1` = 导航精简 + 请求校验 + 教练回执核对

- `v2.2.0` = 主题与边框动效、设置和账号界面优化、每日次数进度修复
