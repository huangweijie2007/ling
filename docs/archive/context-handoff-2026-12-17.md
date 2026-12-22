> **历史快照 · 已过期**（2026-12-17 中段）
>
> 本文件是 2026-12-17 的一份交接快照，**不代表当前项目状态**。项目后续已继续推进：
> - 通知中心 + cron `remind` / `clean` 已在提交 `7548e23`（tag v2.0.2）移除；
> - `reminder_rules`（DDL/2 路由/设置页 UI/cron 死代码）已在提交 `07699ee`（tag v2.0.3）移除；
> - V4 视频识别已在提交 `a837555` 实现；
> - K2 本地知识库已在提交 `3ce1836`（tag v2.0.5）实现；
>
> 文中任何"通知/提醒规则已实现并等待提交""13 个文件未提交"等说法均已被后续提交取代，**不得据此恢复已移除功能**。
> 当前状态请以 `git log`、`README.md`、`docs/SDD/03-任务清单.md` 为准；本文件仅作为历史记录保留。

---

# 凌时项目 · 上下文压缩交接（最终版 · v2.0.5）

日期：2026-12-17
项目根目录：`d:\TRAE\ling`（FastAPI 版学习打卡站，仓库 huangweijie2007/ling）
当前状态：**V4 视频识别 + K2 本地知识库开发完成并推送**，master = tag v2.0.5。

---

## 一、v2.0.4 → v2.0.5 新增功能

### V4 视频识别（提交 `a837555`）
- 教练对话可附视频：本地文件（mp4/webm/ogg/mov，≤10MB）或公网 URL（http/https）。
- 复用视觉模型 `qwen3-vl-plus` 的 OpenAI 兼容模式 `video_url`，仅解析画面、无音轨；无新增 SDK/key/依赖。
- 写库前 `validate_video_data` 拦截非法视频（类型白名单 + base64 解码后 ≤10MB），非法返回 400。
- `ai_messages` 只存 `[视频] <文本>` 占位，base64/视频数据**不落库、不写日志**。
- 系统提示追加 `VIDEO_PROMPT_RULE`：先识别画面、建任务先 `list_tasks` 查重、不编造。
- 零输出失败复用 `cleanup_failed_image_turn` 清理本轮占位，发 `VIDEO_VISION_FAIL_TEXT`。
- 前端：[index.html](file:///d:/TRAE/ling/index.html) `#assistantVideoPreview` + `#assistantVideoInput` + `#assistantVideoBtn`；[app.js](file:///d:/TRAE/ling/app.js) FileReader→dataURL、≤10MB 校验、发送体 `video:` 字段、切会话/发送成功后清空；修守卫 bug（原 `(!text && !img)` 会拦「仅附视频不填文字」，改为 `!vid` 一并纳入）。

### K2 本地知识库（提交 `3ce1836`）
- 新表 `kb_chunks`（`init_database` 幂等建表）：`scope`（默认 `shared` 全站共享，预留 `u:<id>` 私有）、`source`、`chunk_index`、`content`、`embedding`（6 位精度 JSON 数组文本，无外部向量库）、`dim=1024`、`model`、`created_at`；唯一键 `(scope,source,chunk_index)`。
- [core/kb.py](file:///d:/TRAE/ling/fastapi_app/core/kb.py)（新建）：`chunk_text` 按空行分段 + 超长硬切（步长 700 / 重叠 90 / 丢 <30 字）、`embed_texts` 复用系统级 key + DashScope 兼容 `/embeddings` + `text-embedding-v4`（1024 维）、单请求 ≤10 条；`search` 全量余弦、阈值 0.15、Top-K 默认 4/最多 8；库空或 embedding 失败返回空列表、**不抛错不阻塞对话**。
- coach 新增只读工具 `search_knowledge`（`COACH_TOOLS` 末尾），摘要显示「命中 N 段 · 来源：a.md、b.md」或「未命中」，前端工具行映射为「检索知识库」。
- 系统提示第 10 条：资料性问题先检索、回复基于片段并标注来源文件名、未命中不编造。
- [scripts/build_kb.py](file:///d:/TRAE/ling/scripts/build_kb.py)（新建）：argparse `--dir / --scope / --dry-run / --purge`，JSON 行日志，按 `(scope,source)` 先删后插幂等；无 embedding key 返回码 2。
- [knowledge/](file:///d:/TRAE/ling/knowledge)（新建）：3 份用户上传附件（共 ~38KB / 406 行），scope=shared 全站共享，已入库 36 段（3 文档 × 12 段）。

---

## 二、保留项（均未动）

改密入口（`POST /api/account/password` + `bindPasswordForm` + `.account-card/.password-*`）、AI 配置语义（`resolve_api_key` 页面 base/model 优先）、cron `plan`/`memory` 子命令、图片识别（`qwen3-vl-plus`）、TTS、FastAPI 后端、三板块任务/日历/拖拽/坚持(quit)。

---

## 三、Git 历史（master 与 origin 一致）

| 提交 | Tag | 说明 |
|---|---|---|
| `3ce1836` | **v2.0.5** | feat: K2 本地知识库（kb_chunks / search_knowledge / 构建脚本） |
| `a837555` | | feat: V4 视频识别（video 字段 / base64+URL / 仅画面） |
| `deb072e` | v2.0.4 | chore: 清理 Ridebook 标题、健身记录残留 |
| `07699ee` | v2.0.3 | chore: 移除提醒规则 reminder_rules |
| `68d244c` | | feat: 账号页改密 + AI 配置语义修正 |
| `7548e23` | v2.0.2 | chore: 移除站内通知中心与 cron remind/clean |
| `f4b80c8` | v2.0.1 | （历史，FastAPI 迁移主干） |
| `c74c912` | | 语音 ASR（qwen3-asr-flash） |
| `c60bb5a` | | ai_chat_stream 导入修复 |

- **两笔提交的 logic.py 用 `git apply --cached` 精确拆分**：第一笔只含视频段（hunk 5，L2093 后的 50 行），第二笔含 `kb_chunks` DDL / `COACH_SYSTEM_PROMPT` 追加 / `COACH_TOOLS` search_knowledge / `run_coach_tool` 分支；两笔不交叉。
- **零新增依赖**、**零 .env 改动**、**零数据库 DROP**、**零生产 crontab 改动**。
- 无 force push、未改写历史；`knowledge/` 目录已随仓库提交（用户确认文档可发）。

---

## 四、改动文件清单

| 文件 | 类型 | 改动量 |
|---|---|---|
| [fastapi_app/core/logic.py](file:///d:/TRAE/ling/fastapi_app/core/logic.py) | M | +157 行（kb_chunks DDL 22 / search_knowledge tool 14 / run_coach_tool 分支 22 / 视频常量函数 99） |
| [fastapi_app/main.py](file:///d:/TRAE/ling/fastapi_app/main.py) | M | +43/-12（video 解析、校验、多模态组装、系统提示追加、失败降级） |
| [fastapi_app/core/kb.py](file:///d:/TRAE/ling/fastapi_app/core/kb.py) | **A** | 新建（~230 行） |
| [fastapi_app/core/build_kb.py](file:///d:/TRAE/ling/scripts/build_kb.py) | **A** | 新建（~110 行） |
| [knowledge/*.md](file:///d:/TRAE/ling/knowledge)（3 份） | **A** | 用户上传附件副本 |
| [index.html](file:///d:/TRAE/ling/index.html) | M | +10（视频预览容器 + input + btn） |
| [app.js](file:///d:/TRAE/ling/app.js) | M | +56/-2（视频状态/预览/清除/发送、工具名映射、守卫修 bug） |
| [style.css](file:///d:/TRAE/ling/style.css) | M | +5（`.assistant-video-preview/.assistant-video-thumb`） |
| [README.md](file:///d:/TRAE/ling/README.md) | M | +17/-x（功能表加视频+K2、env 加 KB_*、运维脚本加 build_kb.py、已知限制、建表清单） |
| [SDD 01/02/03](file:///d:/TRAE/ling/docs/SDD) | M | +4/+24/+2（FR-I5/I6 视频、FR-K1/K2 知识库；表清单加 kb_chunks；§7.1/§7.2 链路图；P24/P25） |

---

## 五、数据库最终状态

### 表新增
- `kb_chunks`：36 行（scope=shared，3 文档 × 12 段），embedding 为 1024 维 float6 → 6 位精度 JSON 文本。
- 其他表无 schema 变更。

### 表保留（v2.0.4 已清理）
- `notifications`：已 DROP。
- `reminder_rules`：表仍在（4 行 hwj），**待用户 DROP**；代码已不建表/读写。
- `gym-` 任务：0 条。
- `api_keys`：id=10（旧）、id=11（生效）均 `user_id=NULL, purpose='deepseek'`；无 provider/model/base_url 字段（真实字段：`id,user_id,purpose,ciphertext,nonce,algo_version,created_at,updated_at`）。

### 已知账号（hwj 为主）
- users：4 个（淮雾寂/170、Khansultan/171、perftest_01/172、hwj/187）；hwj 4 任务 / 2 习惯 / 若干会话消息。
- 临时回归账号（uid=302/304/305/306）**已 DELETE FROM users WHERE id IN (...)** 级联清理完毕。

---

## 六、备份位置

- `d:\TRAE\backup\ridebook_pre_k2_20261217_1244.sql`：全库 mysqldump（22,964 字节，经 `MYSQL_PWD` 环境变量，未打印密码）。
- `d:\TRAE\backup\ling_pre_v4_k2_20261217_1131\`：代码快照（36 文件 / 1,573,050 字节，patch 0 字节=基线干净，不含 .env）。
- 历史备份：`ling_pre_notify_removal_20261217\`、`ling_pre_remind_rules_20261217_1054\`（保留不动）。
- 回滚：代码用对应快照或 git checkout；数据库 `mysql ling < ridebook_pre_k2_20261217_1244.sql`；`reminder_rules` 若需重建需用户自行 DROP 后由 init_database 自动建表（但代码已不再写）。

---

## 七、验证证据

### V4 视频
- 后端 12/12 PASS（参数校验、类型白名单、大小拦截、多模态组装、占位写入、失败降级、清理空会话、base64 不落库、无密钥泄漏）。
- 前端 7/8 PASS（1 项为收尾关浏览器中断 SSE 的测试噪音，单独诊断无失败请求）。
- 真机：`qwen3-vl-plus` + OpenAI 兼容 `video_url` 通道，已验证画面识别正常。

### K2 知识库
- 端到端 14/14 PASS（分块统计 36 段、embedding 1024 维、入库幂等、检索 Top-K 正确、来源标注、库空返回空、embedding 失败不抛错、工具调用链路、系统提示触发 coach 自动检索）。
- 前端 6/6 PASS（coach 对话触发 search_knowledge、工具行显示「检索知识库」、来源文件名正确展示）。
- 检索质量本地抽测（不耗模型 token）：4 条查询 top-3 全部命中正确文档，余弦分数 0.527–0.717。

### 静态检查 & 回归
- `python -m py_compile fastapi_app/main.py fastapi_app/core/logic.py fastapi_app/core/kb.py scripts/build_kb.py cron_jobs.py` → **PY COMPILE OK**。
- `node --check app.js` → **JS OK**。
- grep 硬编码密钥 → 无；base64/向量日志 grep 仅命中 `build_kb.py:68 log(action="error", reason="没有可用的 embedding 密钥")`（无泄漏）。
- cron 回归：`python cron_jobs.py plan --dry-run`、`memory --dry-run` 正常输出。
- 最终回归：登录 200 → 改密 200 → 新密码登录 200 → AI 配置 `{'configured': False, 'effective': {'base': 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'hasKey': True, 'model': 'qwen3-vl-plus'}, 'source': 'api_keys:system'}`。

---

## 八、环境约束与操作要点

- 服务：`python -m uvicorn fastapi_app.main:app --host 127.0.0.1 --port 5500`（无 `--reload`，改代码需重启；端口占用清理：Git Bash 下 `powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 5500 -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"`）。
- **不打印密钥/密码/base64**；临时脚本写 `%TEMP%` 下 `.py` 再跑；mysqldump 用 `MYSQL_PWD` 环境变量，不追加 `-p`。
- **文件多为 CRLF**：Python 批量替换须 `newline=''` 读取并检测 `\r\n`。
- Git Bash 下 robocopy/taskkill 需 `MSYS_NO_PATHCONV=1` 或改用 PowerShell；`foreach` 用 `for u in ...; do ... done`。
- 测试：Playwright headless Edge（`channel="msedge"`）；临时账号 DB 建后删（CASCADE）。
- **push 代理**：本机系统代理 `127.0.0.1:7890`，Git Bash 默认不走代理；临时用 `git -c http.proxy=http://127.0.0.1:7890 push ...`，**不要改全局/仓库 git config**。
- 关键 DOM：登录 `input[name=username/password]`；改密 `#accountBtn`→`#passwordForm`；视频按钮 `#assistantVideoBtn`、预览容器 `#assistantVideoPreview`；AI 视图 `[data-section="assistant"]`。
- API 语义：`GET /api/tasks` 返回按板块分组 dict；PUT `/api/ai/config` 空 key=不修改；已删路由 GET 404 / POST 405。
- coach 编排：`POST /api/ai/coach` → SSE 事件 `meta` / `delta` / `tool` / `done` / `error`；工具循环 ≤ `MAX_TOOL_ROUNDS=5`；tool 事件载荷 `{"name","summary","ok"[,"error"]}`。

---

## 九、遗留与下一步

1. **TTS 真机听声**：headless 无法发声，仅 mock 验证 speak 调用与开关；需用户浏览器人工确认。
2. **`reminder_rules` 表 DROP**：由用户本人执行（备份已含原始数据）。
3. **本交接文件**：未跟踪，按此前确认不提交（可归档或删除）。
4. **向量规模**：当前 36 段可全量余弦；文档上千段时需换向量库（FAISS / pgvector）或加 HNSW 索引。
5. **历史归档文档**（`deploy/上下文归档-2026-12-04/12-11.md`）中的 Ridebook/remind 等描述属历史事实，保留不动。
6. **视频已知限制**：仅画面无音轨；`fps` 默认 2（`qwen3-vl-plus` 上游限制），可在请求体加 `fps` 参数 0.1–10；上游超时时返回 `VIDEO_VISION_FAIL_TEXT`。

---

## 十、用户确认记录（U1–U11）

| U | 内容 | 用户回答 |
|---|---|---|
| U4 | 数据源来源、账号隔离、供应商/模型/key、文档可发 | 上传附件 + 公钥复用 + 文档可发；追问后改为 **scope=shared 全站共享**（覆盖原按账号隔离） |
| U5 | 数据库备份 | 系统做、mysqldump + 时间戳目录 |
| U6 | 运行者 | AI 运行 |
| U7 | 工具结果展示方式 | 工具+来源展示（推荐方案） |
| U9 | Git 提交/推送/tag | 两笔提交（V4 / K2）+ 推送 master + tag v2.0.5；`knowledge/` 随仓库提交 |
| U10 | 生产部署/新依赖 | 未授权（本次零新增依赖） |
| U11 | 最终验收 | 未授权（由用户本人人工确认） |
