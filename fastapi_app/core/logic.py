# -*- coding: utf-8 -*-
"""凌时 · 业务实现层（从 server.py 剥离 Flask 外壳，纯 Python，无框架依赖）。

FastAPI 路由（fastapi_app/main.py）与 cron_jobs.py 共用本模块；
会话/响应适配分别在 fastapi_app/core/session.py 与 core/http.py。
"""
import logging

_LOG = logging.getLogger("ling")
# ============================================================
# Ridebook 后端（Python）
# Flask + PyMySQL：注册 / 登录 / 会话 / 头像 / 按账号存任务
# ============================================================
import base64
import gzip
import hashlib
import json
import os
import re
import time
import urllib.error
import uuid
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pymysql
from cryptography.fernet import Fernet, InvalidToken
from werkzeug.security import check_password_hash, generate_password_hash

from .experience import experience_levels

ROOT = Path(__file__).resolve().parents[2]  # 项目根：fastapi_app/core/logic.py → ling


# ---------- 读取 .env ----------
def load_env(path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


load_env(ROOT / ".env")

PORT = int(os.environ.get("PORT", "5500"))
DB_NAME = os.environ.get("DB_NAME", "ridebook")
DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", ""),
    "charset": "utf8mb4",
}

UPLOAD_DIR = ROOT / "uploads" / "avatars"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
AI_FILE = ROOT / "data" / "ai_profile.json"

ASSISTANT_SYSTEM_PROMPT = (
    "你是凌时内的 AI 执行助手，既能制定计划，也能直接完成软件内的操作。"
    "语气安静克制，说人话，不用夸张词。"
    "只输出一个 JSON 对象，不要使用 markdown 代码块，不要输出 JSON 以外的任何文字。格式："
    '{"reply": "给用户的一句简短说明", "actions": [动作对象]}'
    " 可用动作："
    '{"type":"create_task","section":"study|exercise|reading","title":"任务名","days":21,"minutes":30,"mode":"countup"}；'
    '{"type":"update_task","title":"用于查找的任务名","section":"可选","newTitle":"可选","days":可选,"minutes":可选,"mode":"可选"}；'
    '{"type":"delete_task","title":"用于查找的任务名","section":"可选"}；'
    '{"type":"complete_task","title":"用于查找的任务名","section":"可选"}；'
    '{"type":"set_theme","theme":"dark|light|grove|dusk|linen|harbor"}；'
    '{"type":"set_background","bg":"gym|street|desk|ridge|light-gym|light-street|light-desk|light-ridge"}；'
    '{"type":"navigate","target":"study|exercise|reading|assistant|account|settings"}；'
    '{"type":"open_checkins","kind":"all|study|exercise"}。'
    "规则：actions 最多 8 个；只是咨询、闲聊或问统计时 actions 为空数组；"
    "改任务、完成任务、删除任务前，必须从系统给出的任务列表里找最匹配的一项，不要编造标题；"
    "用户说全部完成时，为每个未完成任务各给一个 complete_task；"
    "新建任务 title 不超过 40 字，days 在 1 到 365 之间，minutes 在 0 到 600 之间，mode 只能是 countup、countdown 或 none；"
    "reply 用一句话说明你准备做什么或回答了什么，不要重复列出全部动作。"
)

SECTIONS = {"study", "exercise", "reading"}
MODES = {"countup", "countdown", "none"}
NAV_SECTIONS = ["study", "exercise", "reading", "todo", "quit", "assistant", "hub"]
BORDER_EFFECTS = {"orbit", "spectrum", "soft", "particles", "nebula", "neon"}
THEMES = {"dark": "暗色", "light": "亮色", "grove": "林间苔影", "dusk": "暮紫星云",
          "linen": "琥珀手札", "harbor": "海盐蓝调"}
DARK_BGS = {"dark-swallower", "dark-deep-sea", "dark-nebula", "dark-darth-vader", "custom"}
LIGHT_BGS = {"light-sky", "light-snow-forest", "light-saber", "light-mountain-evening", "custom"}
DEFAULT_DARK_BG = "dark-swallower"
DEFAULT_LIGHT_BG = "light-sky"
NAV_TARGETS = set(NAV_SECTIONS) | {"account", "settings"}
# 未配置模型时默认使用豆包的免费模型（火山方舟 OpenAI 兼容接口）
DEFAULT_AI_BASE = "https://ark.cn-beijing.volces.com/api/v3"
DEFAULT_AI_MODEL = "doubao-seed-1-6-flash-250715"
USERNAME_RE = re.compile(r"^[\w\u4e00-\u9fa5.-]{3,24}$")
PASSWORD_MIN_LEN = 8
PASSWORD_MAX_LEN = 64
REGISTER_MODE = os.getenv("REGISTER_MODE", "open").strip().lower()
AVATAR_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MAX_AVATAR_BYTES = 8 * 1024 * 1024
STATIC_EXT = {
    ".html", ".css", ".js", ".mjs", ".svg", ".png", ".jpg", ".jpeg",
    ".webp", ".gif", ".ico", ".mp4", ".webm", ".woff2", ".ttf",
}
BLOCKED_PREFIX = ("uploads/", "node_modules/", ".git/", "__pycache__/", "data/")
BLOCKED_FILES = {"server.py", "server.js", ".env", "requirements.txt", "package.json", "package-lock.json"}


# ---------- 数据库 ----------
def connect(with_db=True):
    cfg = dict(DB_CONFIG)
    if with_db:
        cfg["database"] = DB_NAME
    return pymysql.connect(
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
        **cfg,
    )


def init_database():
    # 云服务器上的库通常已由面板创建，且账号只有该库权限，不能执行全局 CREATE DATABASE
    try:
        conn = connect()
    except pymysql.err.OperationalError as exc:
        if not exc.args or exc.args[0] != 1049:  # 仅“数据库不存在”时尝试创建
            raise
        boot = connect(with_db=False)
        try:
            with boot.cursor() as cur:
                cur.execute(
                    "CREATE DATABASE IF NOT EXISTS `{}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci".format(
                        DB_NAME
                    )
                )
            boot.commit()
        finally:
            boot.close()
        conn = connect()

    try:
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS users ("
                "id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "username VARCHAR(32) NOT NULL UNIQUE,"
                "password_hash VARCHAR(255) NOT NULL,"
                "avatar VARCHAR(255) NULL,"
                "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS tasks ("
                "id VARCHAR(40) NOT NULL PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "section VARCHAR(16) NOT NULL,"
                "title VARCHAR(255) NOT NULL,"
                "first_step VARCHAR(160) NOT NULL DEFAULT '',"
                "days INT NOT NULL DEFAULT 1,"
                "minutes INT NOT NULL DEFAULT 0,"
                "mode VARCHAR(16) NOT NULL DEFAULT 'none',"
                "done INT NOT NULL DEFAULT 0,"
                "last_done_at BIGINT NOT NULL DEFAULT 0,"
                "created_at BIGINT NOT NULL,"
                "repeat_rule VARCHAR(64) NOT NULL DEFAULT '',"
                "steps TEXT NULL,"
                "INDEX idx_tasks_owner (user_id, section),"
                "CONSTRAINT fk_tasks_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS quit_habits ("
                "id VARCHAR(40) NOT NULL PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "title VARCHAR(120) NOT NULL,"
                "target_days INT NOT NULL DEFAULT 0,"
                "start_at BIGINT NOT NULL DEFAULT 0,"
                "created_at BIGINT NOT NULL,"
                "sort BIGINT NOT NULL DEFAULT 0,"
                "INDEX idx_quit_owner (user_id, created_at),"
                "CONSTRAINT fk_quit_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS quit_failures ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "habit_id VARCHAR(40) NOT NULL,"
                "title VARCHAR(120) NOT NULL,"
                "days INT NOT NULL DEFAULT 0,"
                "failed_at BIGINT NOT NULL,"
                "INDEX idx_quit_fail_owner (user_id, failed_at),"
                "CONSTRAINT fk_quit_fail_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS user_settings ("
                "user_id INT UNSIGNED NOT NULL PRIMARY KEY,"
                "nav_order VARCHAR(120) NOT NULL DEFAULT 'study,exercise,reading,assistant',"
                "nav_hidden VARCHAR(120) NOT NULL DEFAULT '',"
                "theme VARCHAR(8) NOT NULL DEFAULT 'dark',"
                "border_enabled TINYINT NOT NULL DEFAULT 1,"
                "border_effect VARCHAR(16) NOT NULL DEFAULT 'orbit',"
                "bg_dark VARCHAR(32) NOT NULL DEFAULT 'dark-swallower',"
                "bg_light VARCHAR(32) NOT NULL DEFAULT 'light-sky',"
                "custom_bg MEDIUMTEXT NULL,"
                "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,"
                "CONSTRAINT fk_settings_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            # 每个板块每天只记一行：学习累计分钟、阅读当日页数、打卡天数去重
            cur.execute(
                "CREATE TABLE IF NOT EXISTS daily_progress ("
                "user_id INT UNSIGNED NOT NULL,"
                "section VARCHAR(16) NOT NULL,"
                "day DATE NOT NULL,"
                "minutes INT NOT NULL DEFAULT 0,"
                "pages INT NOT NULL DEFAULT 0,"
                "PRIMARY KEY (user_id, section, day),"
                "CONSTRAINT fk_daily_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS task_experience ("
                "user_id INT UNSIGNED NOT NULL, section VARCHAR(16) NOT NULL,"
                "kind VARCHAR(8) NOT NULL, reward_key VARCHAR(64) NOT NULL,"
                "peak INT NOT NULL, earned INT NOT NULL,"
                "PRIMARY KEY (user_id,section,kind,reward_key),"
                "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            # 为旧版已完成的学习和锻炼卡片补记一次完成奖励。
            cur.execute(
                "INSERT IGNORE INTO task_experience (user_id, section, kind, reward_key, peak, earned) "
                "SELECT user_id, section, 'finish', id, 1, 1 FROM tasks "
                "WHERE section IN ('study','exercise') AND done >= days"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS task_adjustments ("
                "user_id INT UNSIGNED NOT NULL, task_id VARCHAR(40) NOT NULL, day DATE NOT NULL,"
                "kind VARCHAR(12) NOT NULL, note VARCHAR(240) NOT NULL DEFAULT '',"
                "count_units INT NOT NULL DEFAULT 0, minutes INT NOT NULL DEFAULT 0,"
                "PRIMARY KEY (user_id, task_id, day),"
                "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            # AI 教练：会话 / 消息 / 记忆（L1-L4），全部按账号隔离
            cur.execute(
                "CREATE TABLE IF NOT EXISTS ai_sessions ("
                "id VARCHAR(40) NOT NULL PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "status VARCHAR(12) NOT NULL DEFAULT 'active',"
                "title VARCHAR(200) NOT NULL DEFAULT '',"
                "created_at BIGINT NOT NULL,"
                "updated_at BIGINT NOT NULL,"
                "INDEX idx_ai_sessions_owner (user_id, status, updated_at),"
                "CONSTRAINT fk_ai_sessions_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS ai_messages ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "session_id VARCHAR(40) NOT NULL,"
                "user_id INT UNSIGNED NOT NULL,"
                "role VARCHAR(10) NOT NULL,"
                "content MEDIUMTEXT NULL,"
                "tools MEDIUMTEXT NULL,"
                "created_at BIGINT NOT NULL,"
                "INDEX idx_ai_messages_owner (session_id, user_id, id),"
                "CONSTRAINT fk_ai_messages_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS ai_memories ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "kind VARCHAR(10) NOT NULL,"
                "title VARCHAR(200) NOT NULL DEFAULT '',"
                "content MEDIUMTEXT NULL,"
                "session_id VARCHAR(40) NULL,"
                "created_at BIGINT NOT NULL,"
                "INDEX idx_ai_memories_owner (user_id, kind, id),"
                "CONSTRAINT fk_ai_memories_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            # API key 加密入库（变更同步 2026-12-04）：user_id 非空=该账号自己的 key，NULL=系统/管理员默认 key
            cur.execute(
                "CREATE TABLE IF NOT EXISTS api_keys ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "user_id INT UNSIGNED NULL,"
                "purpose VARCHAR(40) NOT NULL DEFAULT 'deepseek',"
                "ciphertext TEXT NOT NULL,"
                "nonce VARCHAR(64) NULL,"
                "algo_version VARCHAR(20) NOT NULL DEFAULT 'fernet-v1',"
                "created_at BIGINT NOT NULL,"
                "updated_at BIGINT NOT NULL,"
                "INDEX idx_api_keys_owner (user_id, purpose, id),"
                "CONSTRAINT fk_api_keys_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            # Agent 计划（cron 计划生成产出，content 为结构化 JSON：summary + items[time/text/related]）
            cur.execute(
                "CREATE TABLE IF NOT EXISTS ai_plans ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "scope VARCHAR(10) NOT NULL DEFAULT 'day',"
                "plan_date DATE NOT NULL,"
                "content MEDIUMTEXT NOT NULL,"
                "model VARCHAR(60) NOT NULL DEFAULT '',"
                "created_at BIGINT NOT NULL,"
                "INDEX idx_plans_owner (user_id, plan_date, id),"
                "CONSTRAINT fk_plans_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            # K2 本地知识库：文档分块 + 向量（scope=shared 为全站共享，u:<id> 为账号私有）
            cur.execute(
                "CREATE TABLE IF NOT EXISTS kb_chunks ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "scope VARCHAR(40) NOT NULL DEFAULT 'shared',"
                "source VARCHAR(255) NOT NULL,"
                "chunk_index INT NOT NULL DEFAULT 0,"
                "content MEDIUMTEXT NOT NULL,"
                "embedding MEDIUMTEXT NOT NULL,"
                "dim INT NOT NULL DEFAULT 1024,"
                "model VARCHAR(60) NOT NULL DEFAULT '',"
                "created_at BIGINT NOT NULL,"
                "UNIQUE KEY uk_kb_chunk (scope, source, chunk_index),"
                "INDEX idx_kb_scope (scope)"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS todos ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "title VARCHAR(160) NOT NULL,"
                "due_date DATE NULL,"
                "due_time VARCHAR(5) NOT NULL DEFAULT '',"
                "duration INT NOT NULL DEFAULT 0,"
                "repeat_rule VARCHAR(12) NOT NULL DEFAULT 'none',"
                "priority VARCHAR(8) NOT NULL DEFAULT 'none',"
                "category VARCHAR(12) NOT NULL DEFAULT 'yellow',"
                "location VARCHAR(160) NOT NULL DEFAULT '',"
                "subtasks TEXT NULL,"
                "done TINYINT NOT NULL DEFAULT 0,"
                "completed_at BIGINT NOT NULL DEFAULT 0,"
                "created_at BIGINT NOT NULL,"
                "updated_at BIGINT NOT NULL,"
                "sort BIGINT NOT NULL DEFAULT 0,"
                "INDEX idx_todos_owner (user_id, done, due_date, id),"
                "CONSTRAINT fk_todos_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
        conn.commit()
        # 旧表补列：任务打卡时间 / 账号自定义背景
        with conn.cursor() as cur:
            cur.execute("SHOW COLUMNS FROM tasks LIKE 'last_done_at'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE tasks ADD COLUMN last_done_at BIGINT NOT NULL DEFAULT 0 AFTER done"
                )
            cur.execute("SHOW COLUMNS FROM tasks LIKE 'url'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE tasks ADD COLUMN url VARCHAR(500) NOT NULL DEFAULT '' AFTER title"
                )
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'border_enabled'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE user_settings ADD COLUMN border_enabled TINYINT NOT NULL DEFAULT 1")
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'border_effect'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE user_settings ADD COLUMN border_effect VARCHAR(16) NOT NULL DEFAULT 'orbit'")
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'custom_bg'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE user_settings ADD COLUMN custom_bg MEDIUMTEXT NULL AFTER bg_light"
                )
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'nav_hidden'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE user_settings ADD COLUMN nav_hidden VARCHAR(120) NOT NULL DEFAULT '' AFTER nav_order"
                )
            cur.execute("SHOW COLUMNS FROM tasks LIKE 'sort'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE tasks ADD COLUMN sort BIGINT NOT NULL DEFAULT 0 AFTER created_at"
                )
            # 任务起止日期与计量单位（day=天，times=次）
            for col, ddl in (
                ("start_date", "DATE NULL AFTER days"),
                ("end_date", "DATE NULL AFTER start_date"),
                ("first_step", "VARCHAR(160) NOT NULL DEFAULT '' AFTER title"),
                ("duration_feedback", "TEXT NULL AFTER repeat_rule"),
                ("unit", "VARCHAR(10) NOT NULL DEFAULT 'day' AFTER minutes"),
                # 每天次数：按天任务可要求每天完成多次（如 21 天每天 5 次）
                ("per_day", "INT NOT NULL DEFAULT 1 AFTER unit"),
                ("day_count", "INT NOT NULL DEFAULT 0 AFTER per_day"),
                ("day_count_date", "DATE NULL AFTER day_count"),
                # 按天完成记录（YYYY-MM-DD 逗号分隔）：日历据此还原每天是否完成，避免次日打卡覆盖前一天
                ("done_dates", "TEXT NULL AFTER day_count_date"),
                # 重复规则：'' / daily / weekdays / weekly:1,3,5 / every:2（只在日历展开，不生成重复行）
                ("repeat_rule", "VARCHAR(64) NOT NULL DEFAULT '' AFTER done_dates"),
                # 子步骤：JSON 数组 [{id,text,done}]，避免为步骤单独建表
                ("steps", "TEXT NULL AFTER repeat_rule"),
            ):
                cur.execute("SHOW COLUMNS FROM tasks LIKE %s", (col,))
                if not cur.fetchone():
                    cur.execute("ALTER TABLE tasks ADD COLUMN %s %s" % (col, ddl))
            # 待办排序：sort 越小越靠前，组内顺序由拖动决定（幂等补列）
            cur.execute("SHOW COLUMNS FROM todos LIKE 'sort'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE todos ADD COLUMN sort BIGINT NOT NULL DEFAULT 0 AFTER updated_at"
                )
            # 「坚持」排序：sort 越小越靠前，新习惯取 MIN(sort)-1（幂等补列）
            cur.execute("SHOW COLUMNS FROM quit_habits LIKE 'sort'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE quit_habits ADD COLUMN sort BIGINT NOT NULL DEFAULT 0 AFTER created_at"
                )
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'ai_base'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE user_settings ADD COLUMN ai_base VARCHAR(300) NOT NULL DEFAULT ''"
                )
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'ai_model'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE user_settings ADD COLUMN ai_model VARCHAR(120) NOT NULL DEFAULT ''"
                )
            cur.execute("SHOW COLUMNS FROM user_settings LIKE 'ai_key'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE user_settings ADD COLUMN ai_key VARCHAR(400) NOT NULL DEFAULT ''"
                )
            # 加密后的 API Key 比明文长，放宽字段长度
            cur.execute(
                "SELECT CHARACTER_MAXIMUM_LENGTH AS l FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'user_settings' "
                "AND COLUMN_NAME = 'ai_key'"
            )
            col = cur.fetchone()
            if col and int(col.get("l") or 0) < 1024:
                cur.execute(
                    "ALTER TABLE user_settings MODIFY ai_key VARCHAR(1024) NOT NULL DEFAULT ''"
                )
            # AI 会话标题（多会话列表用）：首条用户消息前 30 字，幂等补列
            cur.execute("SHOW COLUMNS FROM ai_sessions LIKE 'title'")
            if not cur.fetchone():
                cur.execute(
                    "ALTER TABLE ai_sessions ADD COLUMN title VARCHAR(200) NOT NULL DEFAULT '' AFTER status"
                )
        conn.commit()
    finally:
        conn.close()


# ---------- 应用 ----------

# ---------- 敏感字段加密 ----------
ENC_PREFIX = "enc:v1:"


def _secret_fernet():
    """用 SESSION_SECRET（或 AI_SECRET_KEY）派生对称密钥，密文只能由本服务解开。"""
    raw = (os.environ.get("AI_SECRET_KEY") or (os.environ.get("SESSION_SECRET") or "") or "ridebook-dev-secret").encode("utf-8")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw).digest()))


def encrypt_secret(value):
    """把 API Key 之类的敏感串加密成可入库的文本。"""
    value = str(value or "")
    if not value:
        return ""
    return ENC_PREFIX + _secret_fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value):
    """解密；兼容历史明文数据，解不开时按未配置处理。"""
    value = str(value or "")
    if not value:
        return ""
    if not value.startswith(ENC_PREFIX):
        return value
    try:
        return _secret_fernet().decrypt(value[len(ENC_PREFIX):].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def hash_password(password):
    """密码只保存单向哈希（scrypt + 随机盐），不可还原。"""
    return generate_password_hash(password, method="scrypt", salt_length=16)


# ---------- 功能入口 ----------
# 用 /study、/reading 这样的路径直接打开对应功能（配合前端 ?section= 参数）
FEATURE_SECTIONS = ("study", "exercise", "reading", "todo", "assistant")










def public_user(row):
    return {"id": row["id"], "username": row["username"], "avatar": row["avatar"] or None}


def ensure_user_settings(cur, uid):
    """确保 user_settings 中存在该用户的行（不存在则插入空行）。"""
    cur.execute(
        "INSERT IGNORE INTO user_settings (user_id) VALUES (%s)",
        (uid,),
    )


def parse_steps_json(value):
    """子步骤存 TEXT(JSON)，读出时还原成数组；脏数据按空数组兜底。"""
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def task_json(row):
    start_date = row.get("start_date")
    end_date = row.get("end_date")
    count_date = row.get("day_count_date")
    duration_feedback = None
    try:
        duration_feedback = json.loads(row.get("duration_feedback") or "")
    except (TypeError, ValueError):
        duration_feedback = None
    if not isinstance(duration_feedback, dict):
        duration_feedback = None
    return {
        "id": row["id"],
        "title": row["title"],
        "firstStep": str(row.get("first_step") or "").strip(),
        "url": row.get("url") or "",
        "days": int(row["days"]),
        "minutes": int(row["minutes"]),
        "unit": row.get("unit") if row.get("unit") in ("day", "times") else "day",
        "perDay": int(row.get("per_day") or 1),
        "dayCount": int(row.get("day_count") or 0),
        "dayCountDate": count_date.strftime("%Y-%m-%d") if count_date else "",
        "mode": row["mode"],
        "done": int(row["done"]),
        "lastDoneAt": int(row["last_done_at"]),
        "createdAt": int(row["created_at"]),
        "sort": int(row.get("sort") or 0),
        "startDate": start_date.strftime("%Y-%m-%d") if start_date else "",
        "endDate": end_date.strftime("%Y-%m-%d") if end_date else "",
        "doneDates": [d for d in str(row.get("done_dates") or "").split(",") if d],
        "repeatRule": str(row.get("repeat_rule") or ""),
        "steps": parse_steps_json(row.get("steps")),
        "durationFeedback": duration_feedback,
    }


def todo_json(row):
    due_date = row.get("due_date")
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "date": due_date.strftime("%Y-%m-%d") if hasattr(due_date, "strftime") else str(due_date or ""),
        "time": row.get("due_time") or "",
        "duration": int(row.get("duration") or 0),
        "repeat": row.get("repeat_rule") or "none",
        "priority": row.get("priority") or "none",
        "category": row.get("category") or "yellow",
        "location": row.get("location") or "",
        "subtasks": parse_steps_json(row.get("subtasks")),
        "done": bool(row.get("done")),
        "completedAt": int(row.get("completed_at") or 0),
        "createdAt": int(row.get("created_at") or 0),
        "updatedAt": int(row.get("updated_at") or 0),
        "sort": int(row.get("sort") or 0),
    }


def clean_todo_input(raw, partial=False):
    if not isinstance(raw, dict):
        return {}, "待办数据格式不正确"
    cleaned = {}

    if not partial or "title" in raw:
        title = str(raw.get("title") or "").strip()
        if not title:
            return {}, "待办标题不能为空"
        if len(title) > 160:
            return {}, "待办标题不能超过 160 个字符"
        cleaned["title"] = title

    if not partial or "date" in raw:
        value = str(raw.get("date") or "").strip()
        if value:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                return {}, "待办日期格式应为 YYYY-MM-DD"
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                return {}, "待办日期格式应为 YYYY-MM-DD"
        cleaned["due_date"] = value or None

    if not partial or "time" in raw:
        value = str(raw.get("time") or "").strip()
        if value and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            return {}, "待办时间格式应为 HH:MM"
        cleaned["due_time"] = value

    if not partial or "duration" in raw:
        value = raw.get("duration", 0)
        try:
            if isinstance(value, bool):
                raise ValueError
            if isinstance(value, str) and not re.fullmatch(r"[+-]?\d+", value.strip()):
                raise ValueError
            duration = int(value)
            if isinstance(value, float) and value != duration:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            return {}, "待办时长需为 0 到 1440 的整数"
        if not 0 <= duration <= 1440:
            return {}, "待办时长需为 0 到 1440 的整数"
        cleaned["duration"] = duration

    if not partial or "repeat" in raw:
        value = str(raw.get("repeat", "none") or "").strip().lower()
        if value not in ("none", "daily", "weekly", "monthly"):
            return {}, "重复规则仅支持 none、daily、weekly、monthly"
        cleaned["repeat_rule"] = value

    if not partial or "priority" in raw:
        value = str(raw.get("priority", "none") or "").strip().lower()
        if value not in ("none", "high", "medium", "low"):
            return {}, "优先级仅支持 none、high、medium、low"
        cleaned["priority"] = value

    if not partial or "category" in raw:
        value = str(raw.get("category", "yellow") or "").strip().lower()
        if value not in ("yellow", "green", "blue", "purple", "red"):
            return {}, "分类仅支持 yellow、green、blue、purple、red"
        cleaned["category"] = value

    if not partial or "location" in raw:
        value = str(raw.get("location") or "").strip()
        if len(value) > 160:
            return {}, "地点不能超过 160 个字符"
        cleaned["location"] = value

    if not partial or "subtasks" in raw:
        value = raw.get("subtasks", [])
        if value is None:
            value = []
        if not isinstance(value, list):
            return {}, "子任务格式不正确"
        subtasks = []
        for item in value:
            if not isinstance(item, dict):
                return {}, "子任务格式不正确"
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            if len(text) > 120:
                return {}, "子任务文本不能超过 120 个字符"
            if len(subtasks) >= 20:
                return {}, "子任务最多 20 条"
            subtask_id = str(item.get("id") or "").strip()[:40]
            if not subtask_id:
                subtask_id = "s{:x}{:04x}".format(
                    int(time.time() * 1000), int(time.time_ns() % 0xFFFF)
                )
            subtasks.append({"id": subtask_id, "text": text, "done": bool(item.get("done"))})
        cleaned["subtasks"] = json.dumps(subtasks, ensure_ascii=False) if subtasks else None

    if not partial or "done" in raw:
        value = raw.get("done", False)
        if isinstance(value, bool):
            cleaned["done"] = int(value)
        elif value in (0, 1):
            cleaned["done"] = int(value)
        else:
            return {}, "完成状态仅支持布尔值或 0、1"

    return cleaned, None


def streak_from_days(days):
    """连续天数：从最近一次打卡往前逐日推，断一天即从 0 重新开始。"""
    ordered = sorted(set(days), reverse=True)
    if not ordered:
        return 0
    # 今天还没打卡时，昨天的连续记录仍然有效（当天结束前不清零）
    if ordered[0] < date.today() - timedelta(days=1):
        return 0
    expected = ordered[0]
    streak = 0
    for day in ordered:
        if day == expected:
            streak += 1
            expected -= timedelta(days=1)
        elif day < expected:
            break
    return streak


def progress_stats(cur, uid):
    """按天去重的累计数据：学习/锻炼天数、连续天数、学习分钟、今日阅读页数、征程天数。

    一次取回该用户的全部打卡记录，在内存中汇总，避免多次往返数据库。
    """
    cur.execute(
        "SELECT section, day, minutes, pages FROM daily_progress WHERE user_id = %s",
        (uid,),
    )
    today = date.today()
    study_days = 0
    study_minutes = 0
    study_day_list = []
    exercise_day_list = []
    reading_today = 0
    all_days = set()
    for row in cur.fetchall():
        section = row["section"]
        day = row["day"]
        all_days.add(day)
        if section == "study":
            study_days += 1
            study_minutes += int(row["minutes"] or 0)
            study_day_list.append(day)
        elif section == "exercise":
            exercise_day_list.append(day)
        elif section == "reading" and day == today:
            reading_today += int(row["pages"] or 0)

    cur.execute(
        "SELECT t.section, a.day, a.kind, a.minutes FROM task_adjustments a JOIN tasks t "
        "ON t.id COLLATE utf8mb4_unicode_ci = a.task_id COLLATE utf8mb4_unicode_ci "
        "AND t.user_id = a.user_id WHERE a.user_id = %s AND a.kind IN ('makeup','partial')", (uid,))
    for row in cur.fetchall():
        day = row["day"]
        if row["section"] == "study":
            study_minutes += int(row["minutes"] or 0)
        if row["kind"] == "partial" and not row["minutes"]:
            continue
        all_days.add(day)
        days = study_day_list if row["section"] == "study" else exercise_day_list
        if day not in days:
            days.append(day)
    study_days = len(study_day_list)
    return {
        "levels": experience_levels(cur, uid),
        "studyDays": study_days,
        "exerciseDays": len(exercise_day_list),
        "studyStreak": streak_from_days(study_day_list),
        "exerciseStreak": streak_from_days(exercise_day_list),
        "studyMinutes": study_minutes,
        "readingToday": reading_today,
        "journeyDay": max(len(all_days), 1),
    }


def record_daily_progress(cur, uid, section, task, delta):
    """任务完成量变化时写入当天记录；同一天多个任务只占一行。"""
    if not delta:
        return
    today = date.today()
    if section == "reading":
        cur.execute(
            "INSERT INTO daily_progress (user_id, section, day, minutes, pages) "
            "VALUES (%s, 'reading', %s, 0, %s) "
            "ON DUPLICATE KEY UPDATE pages = GREATEST(pages + VALUES(pages), 0)",
            (uid, today, delta),
        )
        return
    if delta < 0:
        return
    minutes = delta * int(task.get("minutes") or 0) if section == "study" else 0
    cur.execute(
        "INSERT INTO daily_progress (user_id, section, day, minutes, pages) "
        "VALUES (%s, %s, %s, %s, 0) "
        "ON DUPLICATE KEY UPDATE minutes = minutes + VALUES(minutes)",
        (uid, section, today, minutes),
    )


def normalize_nav_order(raw):
    """只保留合法且不重复的导航板块；缺失项由 settings_payload 按可见补齐。"""
    order = []
    if isinstance(raw, list):
        for item in raw:
            name = str(item).strip()
            if name in NAV_SECTIONS and name not in order:
                order.append(name)
    elif isinstance(raw, str):
        for item in raw.split(","):
            name = item.strip()
            if name in NAV_SECTIONS and name not in order:
                order.append(name)
    return order


def normalize_nav_hidden(raw, visible):
    """隐藏板块必须合法、不重复，且不能同时出现在可见列表里。"""
    hidden = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        items = raw.split(",")
    else:
        items = []
    for item in items:
        name = str(item).strip()
        if name in NAV_SECTIONS and name not in visible and name not in hidden:
            hidden.append(name)
    return hidden


def settings_payload(row):
    if not row:
        return {
            "navOrder": list(NAV_SECTIONS),
            "navHidden": [],
            "theme": "dark",
            "borderEffect": "orbit",
            "borderEnabled": True,
            "bgDark": DEFAULT_DARK_BG,
            "bgLight": DEFAULT_LIGHT_BG,
            "customBg": "",
        }
    visible = normalize_nav_order(row.get("nav_order") or "")
    hidden = normalize_nav_hidden(row.get("nav_hidden") or "", visible)
    # 缺失项默认归入可见，并放回默认顺序里前一个板块之后
    for idx, name in enumerate(NAV_SECTIONS):
        if name in visible or name in hidden:
            continue
        pos = len(visible)
        for prev in reversed(NAV_SECTIONS[:idx]):
            if prev in visible:
                pos = visible.index(prev) + 1
                break
        visible.insert(pos, name)
    theme = row.get("theme") if row.get("theme") in THEMES else "dark"
    bg_dark = row.get("bg_dark") if row.get("bg_dark") in DARK_BGS else DEFAULT_DARK_BG
    bg_light = row.get("bg_light") if row.get("bg_light") in LIGHT_BGS else DEFAULT_LIGHT_BG
    return {
        "navOrder": visible,
        "navHidden": hidden,
        "theme": theme,
        "borderEnabled": bool(row.get("border_enabled", 1)),
        "borderEffect": row.get("border_effect") if row.get("border_effect") in BORDER_EFFECTS else "orbit",
        "bgDark": bg_dark,
        "bgLight": bg_light,
        "customBg": row.get("custom_bg") or "",
    }


def clean_task_url(value):
    """任务网址：补全协议并只接受 http/https。"""
    url = str(value or "").strip()[:500]
    if not url:
        return ""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return url


def clean_task_date(value):
    """任务日期只接受 YYYY-MM-DD，非法值按未设置处理。"""
    text = str(value or "").strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", text):
        return None
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    return text


def clean_repeat_rule(value):
    """重复规则白名单：'' / daily / weekdays / weekly:1,3,5 / every:2（every 取 2-30）。"""
    rule = str(value or "").strip().lower().replace(" ", "")
    if rule in ("", "daily", "weekdays"):
        return rule
    m = re.fullmatch(r"weekly:([1-7](?:,[1-7]){0,6})", rule)
    if m:
        days = sorted({int(x) for x in m.group(1).split(",")})
        return "weekly:" + ",".join(str(d) for d in days)
    if re.fullmatch(r"weekquota:[1-7]", rule):
        return rule
    m = re.fullmatch(r"every:([2-9]|1[0-9]|2[0-9]|30)", rule)
    if m:
        return "every:" + m.group(1)
    return ""


def scheduled_on(day, start, rule):
    if not start or day < start:
        return False
    if rule == "weekdays":
        return day.isoweekday() <= 5
    if str(rule).startswith("weekly:"):
        return str(day.isoweekday()) in rule[7:].split(",")
    if str(rule).startswith("every:"):
        try:
            return (day - start).days % int(rule[6:]) == 0
        except (ValueError, ZeroDivisionError):
            return False
    return True


def clean_steps(value):
    """子步骤清洗：最多 50 条，文本去空并截断 120 字，结构 {id,text,done}。"""
    out = []
    if not isinstance(value, list):
        return out
    for item in value[:50]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()[:120]
        if not text:
            continue
        sid = str(item.get("id") or "").strip()[:40]
        if not sid:
            sid = "s{:x}{:04x}".format(int(time.time() * 1000), int(time.time_ns() % 0xFFFF))
        out.append({"id": sid, "text": text, "done": bool(item.get("done"))})
    return out


def clean_task(raw):
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or "").strip()[:120]
    if not title:
        return None

    def as_int(value, low, high, default):
        try:
            n = int(value)
        except (TypeError, ValueError):
            return default
        return max(low, min(high, n))

    task_id = str(raw.get("id") or "").strip()[:40]
    if not task_id:
        task_id = "{:x}{:04x}".format(int(time.time() * 1000), int(time.time_ns() % 0xFFFF))

    days = as_int(raw.get("days"), 1, 9999, 21)
    start_date = clean_task_date(raw.get("startDate"))
    end_date = clean_task_date(raw.get("endDate"))
    if start_date and end_date and end_date < start_date:
        end_date = start_date
    per_day = as_int(raw.get("perDay"), 1, 100, 1)
    done_dates = []
    raw_dd = raw.get("doneDates")
    if isinstance(raw_dd, list):
        for v in raw_dd:
            d = clean_task_date(v)
            if d and d not in done_dates:
                done_dates.append(d)
    steps = clean_steps(raw.get("steps"))
    first_step = str(raw.get("firstStep") or "").strip()[:160]
    duration_feedback = None
    raw_feedback = raw.get("durationFeedback")
    if isinstance(raw_feedback, dict):
        rating = str(raw_feedback.get("rating") or "")
        minutes = as_int(raw_feedback.get("minutes"), 1, 1440, 0)
        at = as_int(raw_feedback.get("at"), 0, 9999999999999, 0)
        if rating in ("easy", "right", "hard") and minutes > 0:
            duration_feedback = {"minutes": minutes, "rating": rating, "at": at}
    return {
        "id": task_id,
        "title": title,
        "first_step": first_step,
        "url": clean_task_url(raw.get("url")),
        "days": days,
        "minutes": as_int(raw.get("minutes"), 0, 1440, 0),
        "unit": "times" if raw.get("unit") == "times" else "day",
        "per_day": per_day,
        "day_count": as_int(raw.get("dayCount"), 0, per_day, 0),
        "day_count_date": clean_task_date(raw.get("dayCountDate")),
        "mode": raw.get("mode") if raw.get("mode") in MODES else "none",
        "done": as_int(raw.get("done"), 0, days, 0),
        "last_done_at": as_int(raw.get("lastDoneAt"), 0, 9999999999999, 0),
        "created_at": as_int(raw.get("createdAt"), 0, 9999999999999, int(time.time() * 1000)),
        "sort": as_int(raw.get("sort"), -100000000, 100000000, 0),
        "start_date": start_date,
        "end_date": end_date,
        "done_dates": ",".join(done_dates),
        "repeat_rule": clean_repeat_rule(raw.get("repeatRule")),
        "steps": json.dumps(steps, ensure_ascii=False) if steps else None,
        "duration_feedback": json.dumps(duration_feedback, ensure_ascii=False) if duration_feedback else None,
    }


# ---------- 账号 ----------






# ---------- 账号设置（导航顺序 / 主题 / 背景） ----------












# ---------- 任务（全部归属当前账号） ----------




# ---------- 坚持：戒除坏习惯 ----------
def quit_habit_json(row):
    return {
        "id": row["id"],
        "title": row["title"],
        "targetDays": int(row["target_days"] or 0),
        "startAt": int(row["start_at"] or 0),
        "createdAt": int(row["created_at"] or 0),
        "sort": int(row.get("sort") or 0),
    }


def quit_stats(cur, uid):
    now_ms = int(time.time() * 1000)
    cur.execute("SELECT start_at FROM quit_habits WHERE user_id = %s AND start_at > 0", (uid,))
    active = 0
    best = 0
    for row in cur.fetchall():
        ts = int(row["start_at"] or 0)
        if ts > 0:
            active += 1
            best = max(best, max(0, (now_ms - ts) // 86400000))
    cur.execute("SELECT COUNT(*) AS c FROM quit_failures WHERE user_id = %s", (uid,))
    failures = int((cur.fetchone() or {}).get("c") or 0)
    return {"active": active, "failures": failures, "bestDays": int(best)}














# ---------- AI 模型配置 ----------
def user_ai_row(uid):
    """读取账号自己的模型配置。"""
    if not uid:
        return {}
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ai_base, ai_model, ai_key FROM user_settings WHERE user_id = %s LIMIT 1",
                (uid,),
            )
            return cur.fetchone() or {}
    finally:
        conn.close()


def ai_config(uid=None):
    """账号配置优先；否则用服务端的豆包免费模型，最后回退到通用 AI_* 环境变量。"""
    row = user_ai_row(uid)
    base = str(row.get("ai_base") or "").strip()
    model = str(row.get("ai_model") or "").strip()
    key = decrypt_secret(row.get("ai_key"))
    if key:
        return {
            "base": (base or DEFAULT_AI_BASE).rstrip("/"),
            "key": key,
            "model": model or DEFAULT_AI_MODEL,
            "source": "user",
        }

    # 系统/管理员默认 key（api_keys 加密入库）；旧链路（assistant 兼容路由）与 coach 共用同一来源
    try:
        sys_key = load_api_key(None, "deepseek") or ""
    except Exception:  # noqa: BLE001  主密钥缺失等场景退回下方豆包/env
        sys_key = ""
    if sys_key:
        return {
            "base": os.environ.get("AI_BASE_URL", DEFAULT_AI_BASE).rstrip("/"),
            "key": sys_key,
            "model": os.environ.get("AI_MODEL", DEFAULT_AI_MODEL).strip() or DEFAULT_AI_MODEL,
            "source": "api_keys:system",
        }

    doubao_key = os.environ.get("DOUBAO_API_KEY", "").strip()
    if doubao_key:
        return {
            "base": os.environ.get("DOUBAO_BASE_URL", DEFAULT_AI_BASE).rstrip("/"),
            "key": doubao_key,
            "model": os.environ.get("DOUBAO_MODEL", DEFAULT_AI_MODEL).strip() or DEFAULT_AI_MODEL,
            "source": "doubao",
        }

    return {
        "base": os.environ.get("AI_BASE_URL", DEFAULT_AI_BASE).rstrip("/"),
        "key": os.environ.get("AI_API_KEY", "").strip(),
        "model": os.environ.get("AI_MODEL", DEFAULT_AI_MODEL).strip() or DEFAULT_AI_MODEL,
        "source": "env",
    }


def ai_complete(messages, cfg=None, temperature=0.6, timeout=90, max_tokens=None):
    cfg = cfg or ai_config()
    if not cfg.get("key"):
        raise RuntimeError("AI 尚未配置：请在设置里填写模型 API Key")
    body = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens:
        body["max_tokens"] = int(max_tokens)
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        cfg["base"] + "/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + cfg["key"],
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError("AI 服务返回错误：{}".format(detail or exc.code))
    except urllib.error.URLError as exc:
        raise RuntimeError("无法连接 AI 服务：{}".format(exc.reason))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("AI 调用失败：{}".format(exc))

    choice = (data.get("choices") or [{}])[0]
    content = ((choice.get("message") or {}).get("content") or "").strip()
    if not content:
        raise RuntimeError("AI 没有返回内容")
    return content


def mask_key(key):
    key = str(key or "")
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


def ai_config_payload(uid):
    """AI 配置 UI 读侧：自有 key 优先读 api_keys（内存解密后仅输出掩码）；
    命中遗留 user_settings.ai_key 时一次性迁移入 api_keys 并清空旧值，不再经该字段存 key。"""
    own_key = load_api_key(uid, "deepseek")
    row = user_ai_row(uid)
    if not own_key:
        legacy = decrypt_secret(row.get("ai_key"))
        if legacy:
            save_api_key(uid, "deepseek", legacy)
            conn = connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE user_settings SET ai_key = '' WHERE user_id = %s", (uid,))
                conn.commit()
            finally:
                conn.close()
            own_key = legacy
    cfg = resolve_api_key(uid)
    return {
        "configured": bool(own_key),
        "base": str(row.get("ai_base") or "").strip(),
        "model": str(row.get("ai_model") or "").strip(),
        "hasKey": bool(own_key),
        "keyHint": mask_key(own_key),
        "source": cfg["source"],
        "effective": {
            "base": cfg["base"],
            "model": cfg["model"],
            "hasKey": bool(cfg["key"]),
        },
        "defaults": {"base": DEFAULT_AI_BASE, "model": DEFAULT_AI_MODEL},
    }








# ---------- AI 执行助手 ----------
SECTION_LABELS = {"study": "学习", "exercise": "锻炼", "reading": "阅读"}
ACTION_LIMIT = 8
TASK_ACTIONS = {"update_task", "delete_task", "complete_task"}
BACKGROUNDS = (DARK_BGS | LIGHT_BGS) - {"custom"}


def parse_assistant_json(text):
    """尽量从模型输出里取出 JSON；失败时降级为纯文本回复。"""
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
        except (TypeError, ValueError):
            data = None
        if isinstance(data, dict):
            reply = str(data.get("reply") or "").strip()
            return {
                "reply": reply or "我按你的要求处理一下。",
                "actions": data.get("actions") if isinstance(data.get("actions"), list) else [],
            }
    return {
        "reply": raw or "我没太理解，可以说得再具体一点。",
        "actions": [],
    }


def clamp_int(value, default, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def clean_assistant_actions(raw):
    """校验模型给出的动作，只保留安全、可执行的字段。"""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or len(out) >= ACTION_LIMIT:
            continue
        kind = str(item.get("type") or "").strip()
        section = str(item.get("section") or "").strip()
        if kind == "create_task":
            if section not in SECTIONS:
                continue
            title = str(item.get("title") or "").strip()[:40]
            if not title:
                continue
            mode = str(item.get("mode") or "countup")
            if mode not in MODES:
                mode = "countup"
            out.append({
                "type": kind,
                "section": section,
                "title": title,
                "days": clamp_int(item.get("days"), 21, 1, 365),
                "minutes": clamp_int(item.get("minutes"), 0, 0, 600),
                "mode": mode,
            })
        elif kind in TASK_ACTIONS:
            title = str(item.get("title") or "").strip()[:40]
            if not title:
                continue
            action = {"type": kind, "title": title}
            if section in SECTIONS:
                action["section"] = section
            if kind == "update_task":
                changed = False
                if "newTitle" in item:
                    new_title = str(item.get("newTitle") or "").strip()[:40]
                    if new_title:
                        action["newTitle"] = new_title
                        changed = True
                if "days" in item:
                    action["days"] = clamp_int(item.get("days"), 21, 1, 365)
                    changed = True
                if "minutes" in item:
                    action["minutes"] = clamp_int(item.get("minutes"), 0, 0, 600)
                    changed = True
                if "mode" in item:
                    mode = str(item.get("mode") or "")
                    if mode in MODES:
                        action["mode"] = mode
                        changed = True
                if not changed:
                    continue
            out.append(action)
        elif kind == "set_theme":
            theme = str(item.get("theme") or "")
            if theme in THEMES:
                out.append({"type": kind, "theme": theme})
        elif kind == "set_background":
            bg = str(item.get("bg") or "")
            if bg in BACKGROUNDS:
                out.append({"type": kind, "bg": bg})
        elif kind == "navigate":
            target = str(item.get("target") or "")
            if target in NAV_TARGETS:
                out.append({"type": kind, "target": target})
        elif kind == "open_checkins":
            kind_value = str(item.get("kind") or "all")
            if kind_value not in ("all", "study", "exercise"):
                kind_value = "all"
            out.append({"type": kind, "kind": kind_value})
    return out


def assistant_context(cur, uid):
    """把当前任务和外观设置塞进提示词，方便模型找到要操作的对象。"""
    cur.execute(
        "SELECT section, title, days, minutes, mode, done FROM tasks "
        "WHERE user_id = %s ORDER BY section, sort, created_at LIMIT 60",
        (uid,),
    )
    rows = cur.fetchall()
    cur.execute(
        "SELECT theme, bg_dark, bg_light FROM user_settings WHERE user_id = %s LIMIT 1",
        (uid,),
    )
    pref = cur.fetchone() or {}
    lines = ["今天是 " + str(date.today()) + "。当前账号的任务："]
    if rows:
        for r in rows:
            label = SECTION_LABELS.get(r["section"], r["section"])
            line = "- [{}] {}（已完成 {}/{}".format(label, r["title"], r["done"], r["days"])
            if r["minutes"]:
                line += "，每次 {} 分钟".format(r["minutes"])
            lines.append(line + "）")
    else:
        lines.append("- 暂无任务")
    lines.append(
        "当前外观：主题 {}，暗调背景 {}，亮调背景 {}。".format(
            pref.get("theme") or "dark",
            pref.get("bg_dark") or DEFAULT_DARK_BG,
            pref.get("bg_light") or DEFAULT_LIGHT_BG,
        )
    )
    return "\n".join(lines)


def find_task(cur, uid, title, section=None):
    """按标题找最匹配的一条任务，先精确后模糊。"""
    sql = "SELECT id, section, title, days, minutes, mode, done, last_done_at, unit, per_day, day_count, day_count_date FROM tasks WHERE user_id = %s"
    args = [uid]
    if section in SECTIONS:
        sql += " AND section = %s"
        args.append(section)
    cur.execute(sql + " AND title = %s ORDER BY created_at LIMIT 1", tuple(args + [title]))
    row = cur.fetchone()
    if row:
        return row
    cur.execute(
        sql + " AND title LIKE %s ORDER BY created_at LIMIT 1",
        tuple(args + ["%" + title + "%"]),
    )
    return cur.fetchone()






# ---------- 静态资源 ----------




COMPRESSIBLE = (
    "text/html", "text/css", "application/javascript", "text/javascript",
    "application/json", "image/svg+xml", "text/plain",
)








# ============================================================
# AI 教练（第一片）：教练式对话 + 自动建/改任务
# - 工具层 T1/T2/T3 全部按 user_id 隔离
# - 记忆四层：L1 会话/消息持久化、L2 用户档案、L3 摘要归档、L4 周度画像
# - 模型 deepseek-chat；key 走 resolve_api_key：api_keys 表密文（用户 → 系统）内存解密，.env 不再存明文 key
# - 旧 /api/assistant/chat、/api/assistant/exec 保留兼容，已被本组接口取代
# ============================================================
MAX_TOOL_ROUNDS = 5            # 单次对话最多 5 轮工具调用，超限强制总结
MAX_SESSION_MESSAGES = 24      # 会话消息数阈值：超过则先归档收尾再开新会话
SESSION_HISTORY_LIMIT = 200    # 指定会话回看的消息上限：超出取最新 200 条（截断）
MAX_MEMORY_PROFILE_LINES = 40  # L2 用户档案最多保留的条目数
AI_SESSIONS_COLS = "id, title, status, created_at, updated_at"


# ---------- API key 加密入库（附录A已确认实施 2026-12-04：写侧一律 AES-256-GCM，读侧双算法兼容） ----------
# 归属规范：api_keys.user_id 非空 = 该账号自己的 key；user_id 为 NULL = 系统/管理员默认 key。
# 主密钥：KEY_ENCRYPTION_KEY（32 字节 base64）只存 .env（权限 600），不进代码库；主密钥丢失则密文不可恢复，
# .env 与数据库备份必须分开保存。每条 key 独立随机 96-bit nonce，存储 base64(nonce||ciphertext||tag)，
# AAD 绑定 "user_id:purpose"，防止密文被挪用到其它账号/用途。
# 读侧兼容：存量 fernet-v1（enc:v1: 前缀，密钥派生自 SESSION_SECRET/AI_SECRET_KEY）密文仍可解；
# 轮换 = rotate_master_key.py 全表逐行解密后用新主密钥重加密回写（algo_version 留痕）。
# 初始导入 = import_api_key.py：把 .env 明文 key 加密入库后从 .env 删除明文行（.env 仅留主密钥与数据库口令）。
API_KEY_ALGO = "aes-256-gcm"


def _api_key_aad(user_id, purpose):
    """AES-256-GCM 的 AAD：绑定 key 归属与用途，防止密文被挪用到其它账号/用途。"""
    owner = "system" if user_id is None else str(user_id)
    return "{}:{}".format(owner, purpose)


def _api_key_master():
    """读取并校验主密钥（仅 aes-256-gcm 路径使用）。"""
    master = os.environ.get("KEY_ENCRYPTION_KEY", "").strip()
    if not master:
        raise RuntimeError("KEY_ENCRYPTION_KEY 未设置：.env 需提供 32 字节 base64 主密钥")
    raw = base64.b64decode(master)
    if len(raw) != 32:
        raise RuntimeError("KEY_ENCRYPTION_KEY 必须是 32 字节的 base64")
    return raw


def encrypt_api_key(user_id, purpose, plaintext):
    """加密待入库的 API key；返回 (ciphertext, nonce, algo_version)。"""
    if API_KEY_ALGO == "aes-256-gcm":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = os.urandom(12)  # 96-bit，每条 key 独立随机
        ct = AESGCM(_api_key_master()).encrypt(
            nonce, str(plaintext).encode("utf-8"), _api_key_aad(user_id, purpose).encode("utf-8")
        )
        return (
            base64.b64encode(nonce + ct).decode("ascii"),
            base64.b64encode(nonce).decode("ascii"),
            "aes-256-gcm",
        )
    return encrypt_secret(plaintext), None, "fernet-v1"


def decrypt_api_key(ciphertext, nonce, algo_version, user_id, purpose):
    """在内存中解密 API key；明文只传给模型调用层，禁止落盘、写日志、写缓存。"""
    if algo_version == "aes-256-gcm":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        blob = base64.b64decode(ciphertext)
        return AESGCM(_api_key_master()).decrypt(
            blob[:12], blob[12:], _api_key_aad(user_id, purpose).encode("utf-8")
        ).decode("utf-8")
    return decrypt_secret(ciphertext)


def save_api_key(user_id, purpose, plaintext, cur=None):
    """写流程：格式校验 → 加密 → 入库。每次保存一条新版本，读取取最新，天然支持轮换。

    若传入 cur，则复用外部事务（不自行开/关连接、不提交）；否则独立连接并提交。
    """
    plaintext = str(plaintext or "").strip()
    if not plaintext:
        raise ValueError("API key 不能为空")
    if len(plaintext) > 200:
        raise ValueError("API key 过长")
    ciphertext, nonce, algo = encrypt_api_key(user_id, purpose, plaintext)
    now_ms = int(time.time() * 1000)
    sql = (
        "INSERT INTO api_keys (user_id, purpose, ciphertext, nonce, algo_version, "
        "created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s)"
    )
    args = (user_id, purpose, ciphertext, nonce, algo, now_ms, now_ms)
    if cur is not None:
        cur.execute(sql, args)
        return
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
        conn.commit()
    finally:
        conn.close()
    return algo


def load_api_key(user_id, purpose):
    """读流程：按归属取最新密文 → 内存解密 → 返回明文；查不到返回 None。"""
    conn = connect()
    try:
        with conn.cursor() as cur:
            if user_id is None:
                cur.execute(
                    "SELECT ciphertext, nonce, algo_version, user_id FROM api_keys "
                    "WHERE user_id IS NULL AND purpose = %s ORDER BY id DESC LIMIT 1",
                    (purpose,),
                )
            else:
                cur.execute(
                    "SELECT ciphertext, nonce, algo_version, user_id FROM api_keys "
                    "WHERE user_id = %s AND purpose = %s ORDER BY id DESC LIMIT 1",
                    (user_id, purpose),
                )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return decrypt_api_key(row["ciphertext"], row["nonce"], row["algo_version"], row["user_id"], purpose)


def resolve_api_key(user_id=None):
    """教练助手的模型密钥解析层。

    解析顺序（key 已全部加密入库，.env 不再存明文 key）：
    1. api_keys 表该账号自己的 key（user_id 非空，purpose='deepseek'）→ 内存解密；
    2. api_keys 表系统/管理员默认 key（user_id 为 NULL）→ 内存解密。
    读侧兼容存量 fernet-v1（enc:v1:）密文；明文只在内存中使用，禁止落盘、写日志或出现在接口响应/页面。
    """
    key = None
    source = ""
    if user_id is not None:
        key = load_api_key(user_id, "deepseek")
        if key:
            source = "api_keys:user"
    if not key:
        key = load_api_key(None, "deepseek")
        if key:
            source = "api_keys:system"
    base = (
        os.environ.get("DEEPSEEK_BASE_URL", "").strip()
        or os.environ.get("AI_BASE_URL", "").strip()
        or "https://api.deepseek.com"
    ).rstrip("/")
    model = (
        os.environ.get("DEEPSEEK_MODEL", "").strip()
        or os.environ.get("AI_MODEL", "").strip()
        or "deepseek-chat"
    )
    # 用自己的 key 时，设置页保存的 base/model 生效；否则（系统 key）跟随服务端 .env
    if source == "api_keys:user":
        row = user_ai_row(user_id)
        base = str(row.get("ai_base") or "").strip().rstrip("/") or base
        model = str(row.get("ai_model") or "").strip() or model
    return {"base": base, "key": key, "model": model, "source": source}


def ai_chat_stream(messages, cfg, tools=None, temperature=0.6, timeout=120):
    """流式调用 chat/completions：逐行读 SSE，累积正文与工具调用。

    返回 {"content": 累积正文, "tool_calls": [{"id","name","arguments"}], "finish_reason": str}
    """
    if not cfg.get("key"):
        raise RuntimeError("AI 尚未配置：服务端还没有可用的模型密钥（api_keys 表或 .env 回退）")
    body = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }
    if tools:
        body["tools"] = tools
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        cfg["base"] + "/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + cfg["key"],
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    try:
        res = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError("AI 服务返回错误：{}".format(detail or exc.code))
    except urllib.error.URLError as exc:
        raise RuntimeError("无法连接 AI 服务：{}".format(exc.reason))

    parts = []
    calls = {}
    finish = ""
    try:
        for raw_line in res:
            line = raw_line.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            data_text = line[5:].strip()
            if data_text == "[DONE]":
                break
            try:
                chunk = json.loads(data_text)
            except ValueError:
                continue
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            finish = choice.get("finish_reason") or finish
            delta = choice.get("delta") or {}
            if delta.get("content"):
                parts.append(delta["content"])
            # 工具调用按 index 分片到达，arguments 需要按序拼接
            for tc in delta.get("tool_calls") or []:
                slot = calls.setdefault(
                    tc.get("index") or 0, {"id": "", "name": "", "arguments": ""}
                )
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                slot["name"] += fn.get("name") or ""
                slot["arguments"] += fn.get("arguments") or ""
    finally:
        res.close()
    ordered = [calls[i] for i in sorted(calls)]
    return {
        "content": "".join(parts),
        "tool_calls": ordered,
        "finish_reason": finish or ("tool_calls" if ordered else "stop"),
    }


COACH_SYSTEM_PROMPT = (
    "你是凌时的自律教练，通过对话帮用户拆解目标、跟进执行、复盘调整。"
    "说话简洁克制，不堆形容词，一次回复尽量短，需要追问时只问一个最有价值的问题。"
    "规则："
    "1. 回答任何涉及任务、进度、今天完成了什么的问题前，必须先调用 list_tasks 拿真实数据，禁止编造；"
    "2. 用户要新建任务时调用 create_task；要修改任务时先用 list_tasks 确认任务名，再调用 update_task；"
    "一次只创建或修改一条任务；"
    "3. 打卡、删除任务做不了，直接说明，不要假装执行；"
    "3a. 用户要复盘或问本周/本月表现时，先调用 review_stats（period=week 或 month）拿真实聚合数据，"
    "复盘里的完成率、天数、连续天数、未完成日期必须与工具输出完全一致，禁止心算或编造；"
    "基于数据指出薄弱板块与具体未完成日期，给一到两条改进建议；"
    "4. 任务字段语义：section 必填（study 学习 / exercise 锻炼 / reading 阅读）。"
    "学习、锻炼的 days 是坚持天数（1-365），minutes 是每次分钟数，unit 选 day（按天）或 times（按次）；"
    "阅读的 days 是目标总页数（1-9999），per_day 是每天阅读页数配额（1-100），"
    "用户说每天读 N 页而没给总页数或周期时，按 21 天估算总页数（days=N×21，例如每天 20 页就是 420 页）并在回复里说明这个假设；"
    "mode：countup 正计时、countdown 倒计时、none 不计时；学习任务要计时时选 countup，锻炼、阅读用 none；"
    "5. start_date 用 YYYY-MM-DD；用户说从明天开始就传明天的日期，不传默认今天；"
    "6. 工具调用最多 5 轮，之后直接总结回答；"
    "7. 用户消息可能附带一张图片（课表、学习计划、错题、教材页或手写笔记）："
    "先说明你看懂了什么，再决定动作；只根据图片中实际可见的信息操作，"
    "无法确认的内容先向用户确认，不要编造；"
    "8. 需要创建任务前，先用 list_tasks 查看已有任务，避免重复创建；"
    "确认需要后再用现有工具创建或更新，创建或更新后在回复里简要列出做了哪些操作；"
    "只有本轮 create_task 返回 ok=true 才可以说任务已创建。需要写入时必须实际调用工具，不得只口头承诺。"
    "9. 用中文回答。"
    "10. 用户问学习方法、时间管理、阅读记忆、AI 使用规范等资料性问题时，先调用 search_knowledge 检索本地知识库；"
    "回答要基于检索到的片段，并在结尾用一句话标注来源文件名；"
    "检索结果为空或证据不足时，明确说明知识库中没找到，不要凭印象编造；"
    "此时可以给通用建议，但要说明这不是知识库内容。"
)

COACH_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_tasks",
            "description": "读取当前用户的任务列表与今日打卡状态。section 不传返回全部板块。",
            "parameters": {
                "type": "object",
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": ["study", "exercise", "reading"],
                        "description": "只看某个板块时传，可选",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "为当前用户创建一条任务。阅读的 days 是目标总页数；学习/锻炼的 days 是坚持天数。",
            "parameters": {
                "type": "object",
                "properties": {
                    "section": {"type": "string", "enum": ["study", "exercise", "reading"]},
                    "title": {"type": "string", "description": "任务名，40 字以内"},
                    "days": {"type": "integer", "description": "坚持天数或阅读目标总页数，默认 21"},
                    "minutes": {"type": "integer", "description": "每次分钟数（学习/锻炼），默认 0"},
                    "unit": {"type": "string", "enum": ["day", "times"], "description": "按天或按次（学习/锻炼），默认 day"},
                    "per_day": {"type": "integer", "description": "每天次数/页数配额（学习/锻炼/阅读通用，1-100）"},
                    "mode": {"type": "string", "enum": ["countup", "countdown", "none"]},
                    "start_date": {"type": "string", "description": "YYYY-MM-DD，默认今天"},
                    "url": {"type": "string", "description": "网课网址（学习），可选"},
                    "first_step": {"type": "string", "description": "任务的第一步说明，最多160字，可选"},
                },
                "required": ["section", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_task",
            "description": "修改当前用户的一条既有任务。title 用于匹配任务（先精确后模糊）；done、打卡记录、完成日期只读不可改。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "用于定位任务的任务名"},
                    "section": {"type": "string", "enum": ["study", "exercise", "reading"], "description": "缩小查找范围，可选"},
                    "updates": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "url": {"type": "string"},
                            "days": {"type": "integer"},
                            "minutes": {"type": "integer"},
                            "unit": {"type": "string", "enum": ["day", "times"]},
                            "per_day": {"type": "integer"},
                            "mode": {"type": "string", "enum": ["countup", "countdown", "none"]},
                            "start_date": {"type": "string"},
                            "end_date": {"type": "string"},
                            "sort": {"type": "integer"},
                            "first_step": {"type": "string"},
                        },
                    },
                },
                "required": ["title", "updates"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_stats",
            "description": "按日历口径聚合指定时间段的任务完成数据（各板块每日完成态、任务与板块完成率、连续天数、未完成日期），用于周/月复盘。只读工具。",
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "enum": ["week", "month"],
                        "description": "week=本周（周一起），month=本月（1 号起），均统计到今天；默认 week",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "检索凌时本地知识库（学习方法、时间管理、阅读记忆、AI 使用规范等资料），返回最相关片段与来源文件名。只读工具。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索问题或关键词"},
                    "top_k": {"type": "integer", "description": "返回片段数，默认 4，最多 8"},
                },
                "required": ["query"],
            },
        },
    },
]

TASK_TOOL_COLUMNS = (
    "id, section, title, first_step, url, days, minutes, unit, per_day, day_count, "
    "day_count_date, done_dates, mode, done, last_done_at, created_at, sort, "
    "start_date, end_date, duration_feedback"
)


def _tool_int(value, low, high, default):
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def _task_target_text(row):
    """任务目标的可读描述：阅读按页，其余按天/次。"""
    if row.get("section") == "reading":
        return "{} 页".format(row["days"])
    if row.get("unit") == "times":
        return "{} 次".format(row["days"])
    return "{} 天".format(row["days"])


def tool_task_done_today(row, today_iso):
    """与前端 isDoneToday 一致的今日完成判定（供 T1 与周度画像使用）。"""
    unit = row.get("unit") if row.get("unit") in ("day", "times") else "day"
    done = int(row.get("done") or 0)
    days = int(row.get("days") or 0)
    per_day = int(row.get("per_day") or 1)
    if unit == "times" and done < days:
        return False
    quota = per_day if (unit == "day" and per_day > 1) else 0
    if quota > 0 and done < days:
        count_date = row.get("day_count_date")
        count_iso = count_date.strftime("%Y-%m-%d") if count_date else ""
        return count_iso == today_iso and int(row.get("day_count") or 0) >= quota
    last = int(row.get("last_done_at") or 0)
    if not last:
        return False
    last_iso = datetime.fromtimestamp(last / 1000).strftime("%Y-%m-%d")
    return last_iso == today_iso


# ---------- 工具层 T1：读任务列表 + 今日打卡状态 ----------
def tool_list_tasks(cur, uid, section=None):
    sql = "SELECT {} FROM tasks WHERE user_id = %s".format(TASK_TOOL_COLUMNS)
    args = [uid]
    if section in SECTIONS:
        sql += " AND section = %s"
        args.append(section)
    sql += " ORDER BY section, sort, created_at"
    cur.execute(sql, tuple(args))
    today_iso = date.today().isoformat()
    tasks = []
    for row in cur.fetchall():
        item = task_json(row)
        # task_json 是前端形状（按板块分组，无 section 字段）；工具输出补板块信息
        item["section"] = row["section"]
        item["sectionLabel"] = SECTION_LABELS.get(row["section"], row["section"])
        item["doneToday"] = tool_task_done_today(row, today_iso)
        tasks.append(item)
    label = SECTION_LABELS.get(section) if section in SECTIONS else "全部板块"
    return {"ok": True, "today": today_iso, "section": label, "count": len(tasks), "tasks": tasks}


# ---------- 工具层 T2：创建任务（创建后回读确认落库） ----------
def tool_create_task(conn, uid, args):
    section = str(args.get("section") or "").strip().lower()
    title = str(args.get("title") or "").strip()[:40]
    if not title:
        return {"ok": False, "error": "任务名不能为空"}
    if section not in SECTIONS:
        return {"ok": False, "error": "section 必须是 study、exercise 或 reading"}
    days_cap = 9999 if section == "reading" else 365  # 阅读的 days 是目标总页数，允许大数值
    days = _tool_int(args.get("days"), 1, days_cap, 21)
    minutes = _tool_int(args.get("minutes"), 0, 600, 0)
    unit = "times" if args.get("unit") == "times" else "day"
    per_day = _tool_int(args.get("per_day"), 1, 100, 1)
    mode = args.get("mode") if args.get("mode") in MODES else "none"
    start_text = clean_task_date(args.get("start_date"))
    start_date = (
        datetime.strptime(start_text, "%Y-%m-%d").date() if start_text else date.today()
    )
    end_date = start_date + timedelta(days=max(0, days - 1))
    first_step = str(args.get("first_step") or "").strip()[:160]

    now_ms = int(time.time() * 1000)
    with conn.cursor() as cur:
        cur.execute("SELECT MIN(sort) AS s FROM tasks WHERE user_id = %s", (uid,))
        min_sort = (cur.fetchone() or {}).get("s")
        sort = (int(min_sort) - 1) if min_sort is not None else 0
        task_id = "ai-" + uuid.uuid4().hex[:12]
        cur.execute(
            "INSERT INTO tasks (id, user_id, section, title, first_step, url, days, minutes, unit, per_day, "
            "day_count, day_count_date, mode, done, last_done_at, created_at, sort, "
            "start_date, end_date, done_dates) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, NULL, %s, 0, 0, %s, %s, %s, %s, '')",
            (
                task_id, uid, section, title, first_step, clean_task_url(args.get("url")),
                days, minutes, unit, per_day, mode, now_ms, sort,
                start_date, end_date,
            ),
        )
        cur.execute(
            "SELECT {} FROM tasks WHERE id = %s AND user_id = %s".format(TASK_TOOL_COLUMNS),
            (task_id, uid),
        )
        row = cur.fetchone()
    if not row:
        conn.rollback()
        return {"ok": False, "error": "创建后回读失败"}
    conn.commit()
    return {"ok": True, "task": task_json(row)}


# ---------- 工具层 T3：修改任务白名单字段（修改后回读确认） ----------
TASK_UPDATE_FIELDS = ("title", "url", "first_step", "days", "minutes", "unit", "per_day", "mode",
                      "start_date", "end_date", "sort")


def tool_update_task(conn, uid, args):
    title = str(args.get("title") or "").strip()
    if not title:
        return {"ok": False, "error": "需要 title 来定位任务"}
    section = str(args.get("section") or "").strip().lower()
    updates = args.get("updates")
    if not isinstance(updates, dict) or not updates:
        return {"ok": False, "error": "updates 里没有要修改的字段"}

    with conn.cursor() as cur:
        row = find_task(cur, uid, title, section or None)
        if not row:
            return {"ok": False, "error": "没找到任务「{}」".format(title[:40])}
        is_reading = row["section"] == "reading"
        sets, values, changed = [], [], []
        s_val = e_val = None
        for field in TASK_UPDATE_FIELDS:
            if field not in updates:
                continue
            raw = updates[field]
            if field == "title":
                text = str(raw or "").strip()[:120]
                if not text:
                    return {"ok": False, "error": "新任务名不能为空"}
                sets.append("title = %s")
                values.append(text)
                changed.append("title={}".format(text))
            elif field == "url":
                url = clean_task_url(raw)
                sets.append("url = %s")
                values.append(url)
                changed.append("url={}".format(url or "清空"))
            elif field == "first_step":
                text = str(raw or "").strip()[:160]
                sets.append("first_step = %s")
                values.append(text)
                changed.append("first_step={}".format(text or "清空"))
            elif field == "days":
                n = _tool_int(raw, 1, 9999, None)
                if n is None:
                    return {"ok": False, "error": "days 必须是数字"}
                sets.append("days = %s")
                values.append(n)
                changed.append("days={}".format(n))
            elif field == "minutes":
                n = _tool_int(raw, 0, 1440, None)
                if n is None:
                    return {"ok": False, "error": "minutes 必须是数字"}
                sets.append("minutes = %s")
                values.append(n)
                changed.append("minutes={}".format(n))
            elif field == "unit":
                if is_reading:
                    continue  # 阅读固定按页累计
                if raw not in ("day", "times"):
                    return {"ok": False, "error": "unit 只能是 day 或 times"}
                sets.append("unit = %s")
                values.append(raw)
                changed.append("unit={}".format(raw))
            elif field == "per_day":
                n = _tool_int(raw, 1, 100, None)
                if n is None:
                    return {"ok": False, "error": "per_day 必须是数字"}
                sets.append("per_day = %s")
                values.append(n)
                changed.append("per_day={}".format(n))
            elif field == "mode":
                if raw not in MODES:
                    return {"ok": False, "error": "mode 只能是 countup、countdown 或 none"}
                sets.append("mode = %s")
                values.append(raw)
                changed.append("mode={}".format(raw))
            elif field == "start_date":
                d = clean_task_date(raw)
                if not d:
                    return {"ok": False, "error": "start_date 格式应为 YYYY-MM-DD"}
                s_val = d
                sets.append("start_date = %s")
                values.append(d)
                changed.append("start_date={}".format(d))
            elif field == "end_date":
                d = clean_task_date(raw)
                if not d:
                    return {"ok": False, "error": "end_date 格式应为 YYYY-MM-DD"}
                e_val = d
                sets.append("end_date = %s")
                values.append(d)
                changed.append("end_date={}".format(d))
            elif field == "sort":
                n = _tool_int(raw, -100000000, 100000000, None)
                if n is None:
                    return {"ok": False, "error": "sort 必须是数字"}
                sets.append("sort = %s")
                values.append(n)
                changed.append("sort={}".format(n))
        if not sets:
            return {"ok": False, "error": "没有可修改的字段（done、打卡记录、完成日期只读）"}
        if s_val and e_val and e_val < s_val:
            # 与 clean_task 一致：结束日期早于开始日期时收敛到同一天
            idx = sets.index("end_date = %s")
            values[idx] = s_val
            changed.append("end_date 收敛为 start_date")
        cur.execute(
            "UPDATE tasks SET {} WHERE id = %s AND user_id = %s".format(", ".join(sets)),
            tuple(values + [row["id"], uid]),
        )
        cur.execute(
            "SELECT {} FROM tasks WHERE id = %s AND user_id = %s".format(TASK_TOOL_COLUMNS),
            (row["id"], uid),
        )
        new_row = cur.fetchone()
    if not new_row:
        conn.rollback()
        return {"ok": False, "error": "修改后回读失败"}
    conn.commit()
    return {"ok": True, "task": task_json(new_row), "updated": changed}


# ---------- 工具层 T4：日历复盘聚合（只读，日历视图同源口径） ----------
def tool_review_stats(cur, uid, period="week"):
    """按日历视图同源口径聚合复盘周期内的完成数据，供教练复盘使用。

    每日完成判定与前端 calCollect 一致：
    - 任务整体完成（done >= days）→ 其日期区间内每天计完成；
    - 学习/锻炼的按次任务（unit=times）单次点击不算某日完成，只有整体完成才计；
    - 其余任务按 done_dates 命中该日计完成（无 done_dates 的旧数据兜底 last_done_at 当日）。
    完成率：区间（任务日期区间 ∩ 复盘周期）内 完成天 / 应做天。
    连续天数：从今天往回数「板块当日有任务且当日全部完成」的连续天数；
    今天尚未完成不打断（从昨天起算），板块当日无任务的日子跳过不算断。
    只读：不写任何表。
    """
    today = date.today()
    if str(period).lower() == "month":
        period_start = today.replace(day=1)
        label = "本月"
        period_key = "month"
    else:
        period_start = today - timedelta(days=today.weekday())
        label = "本周"
        period_key = "week"
    period_end = today

    cur.execute(
        "SELECT {} FROM tasks WHERE user_id = %s "
        "ORDER BY section, sort, created_at".format(TASK_TOOL_COLUMNS),
        (uid,),
    )

    sections = {
        sec: {
            "label": SECTION_LABELS.get(sec, sec),
            "tasks": [],
            "expected": 0,
            "done": 0,
            "rate": None,
            "streak": 0,
            "daily": {},
            "missDays": [],
        }
        for sec in SECTIONS
    }
    totals = {"expected": 0, "done": 0}

    for row in cur.fetchall():
        sec = row["section"]
        if sec not in sections:
            continue
        start = row.get("start_date") or period_start
        end = row.get("end_date") or period_end
        lo = max(start, period_start)
        hi = min(end, period_end)
        if lo > hi:
            continue
        unit = row.get("unit") if row.get("unit") in ("day", "times") else "day"
        finished = int(row.get("done") or 0) >= int(row.get("days") or 0)
        per_time = sec != "reading" and unit == "times"
        done_dates = [d for d in str(row.get("done_dates") or "").split(",") if d]
        last_ms = int(row.get("last_done_at") or 0)
        last_iso = datetime.fromtimestamp(last_ms / 1000).strftime("%Y-%m-%d") if last_ms else ""

        task_done = task_expected = 0
        cursor = lo
        while cursor <= hi:
            iso = cursor.isoformat()
            day_done = finished
            if not day_done and not per_time:
                if iso in done_dates:
                    day_done = True
                elif not done_dates and last_iso == iso:
                    day_done = True  # 旧数据兜底：仅记了最后打卡时间
            bucket = sections[sec]["daily"].setdefault(iso, {"total": 0, "done": 0})
            bucket["total"] += 1
            if day_done:
                bucket["done"] += 1
                task_done += 1
            task_expected += 1
            cursor += timedelta(days=1)
        sections[sec]["expected"] += task_expected
        sections[sec]["done"] += task_done
        totals["expected"] += task_expected
        totals["done"] += task_done
        sections[sec]["tasks"].append({
            "title": row["title"],
            "expected": task_expected,
            "done": task_done,
            "rate": round(task_done * 100.0 / task_expected) if task_expected else None,
        })

    active_days = set()
    for data in sections.values():
        if data["expected"]:
            data["rate"] = round(data["done"] * 100.0 / data["expected"])
        for iso in sorted(data["daily"]):
            bucket = data["daily"][iso]
            if bucket["done"] < bucket["total"]:
                data["missDays"].append(iso)
            if bucket["done"] > 0:
                active_days.add(iso)
        # 连续天数：只在复盘周期内数；今天未全完成不打断；无任务日跳过
        streak = 0
        cursor = today
        while cursor >= period_start:
            bucket = data["daily"].get(cursor.isoformat())
            if bucket is None or bucket["total"] == 0:
                cursor -= timedelta(days=1)
                continue
            if bucket["done"] >= bucket["total"]:
                streak += 1
                cursor -= timedelta(days=1)
                continue
            if cursor == today:
                cursor -= timedelta(days=1)
                continue
            break
        data["streak"] = streak

    totals["rate"] = round(totals["done"] * 100.0 / totals["expected"]) if totals["expected"] else None
    totals["activeDays"] = len(active_days)
    return {
        "ok": True,
        "period": period_key,
        "label": label,
        "range": {"start": period_start.isoformat(), "end": period_end.isoformat()},
        "sections": sections,
        "totals": totals,
    }


def checked_coach_text(text, tool_log):
    """拦截本轮没有成功创建记录时，模型直接声称已经建好任务的常见表述。"""
    if not text or any(t["name"] == "create_task" and t["ok"] for t in tool_log):
        return text
    claim = re.search(
        r"(?:已(?:经)?|成功)(?:根据[^。！？\n]{1,70}?)?(?:为你|帮你|为您|帮您)?(?:创建|新建|添加|建好)(?!的)"
        r"|(?:创建|新建|添加)(?:任务)?成功",
        text,
    )
    if claim and "任务" in text and not re.search(r"未(?:曾)?(?:成功)?创建|没有创建", text):
        return "本轮没有收到任务创建成功的回执。请先检查任务列表，确认是否需要创建。"
    return text


def run_coach_tool(conn, uid, name, args):
    """执行一个教练工具；返回 (结果, 摘要)。失败时结果含 ok=False 与 error。"""
    try:
        if name == "list_tasks":
            with conn.cursor() as cur:
                result = tool_list_tasks(cur, uid, args.get("section"))
            summary = "{} · {} 个任务".format(result.get("section", "全部板块"), result.get("count", 0))
            return result, summary
        if name == "review_stats":
            with conn.cursor() as cur:
                result = tool_review_stats(cur, uid, str(args.get("period") or "week"))
            totals = result.get("totals") or {}
            summary = "{}复盘（{}~{}）：完成 {}/{}（{}%），活跃 {} 天".format(
                result.get("label", "周期"),
                (result.get("range") or {}).get("start", ""),
                (result.get("range") or {}).get("end", ""),
                totals.get("done", 0), totals.get("expected", 0),
                totals.get("rate") if totals.get("rate") is not None else 0,
                totals.get("activeDays", 0),
            )
            return result, summary
        if name == "create_task":
            result = tool_create_task(conn, uid, args)
            task = result.get("task") or {}
            if result.get("ok"):
                summary = "已创建{}任务「{}」".format(
                    SECTION_LABELS.get(task.get("section"), task.get("section", "")), task.get("title", ""))
            else:
                summary = "创建失败"
            return result, summary
        if name == "update_task":
            result = tool_update_task(conn, uid, args)
            if result.get("ok"):
                summary = "已更新「{}」：{}".format(
                    (result.get("task") or {}).get("title", ""), "、".join(result.get("updated") or []))
            else:
                summary = "修改失败"
            return result, summary
        if name == "search_knowledge":
            from . import kb as kb_module

            with conn.cursor() as cur:
                hits = kb_module.search(
                    cur, str(args.get("query") or ""), uid=uid,
                    top_k=_tool_int(args.get("top_k"), 1, 8, kb_module.DEFAULT_TOP_K),
                )
            sources = []
            for hit in hits:
                if hit["source"] not in sources:
                    sources.append(hit["source"])
            result = {
                "ok": True,
                "count": len(hits),
                "sources": sources,
                "hits": hits,
                "note": "" if hits else "知识库中没有找到相关内容",
            }
            summary = ("命中 {} 段 · 来源：{}".format(len(hits), "、".join(sources))
                       if hits else "未命中")
            return result, summary
        return {"ok": False, "error": "未知工具 {}".format(name)}, "未知工具"
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        return {"ok": False, "error": str(exc)}, "执行出错"


# ---------- 记忆四层：L2 读取 / L3 收尾归档 ----------
def coach_memory(cur, uid):
    """读取 L2 用户档案与最近 5 条 L3 会话摘要，拼进系统提示。"""
    cur.execute(
        "SELECT content FROM ai_memories WHERE user_id = %s AND kind = 'profile' "
        "ORDER BY id DESC LIMIT 1",
        (uid,),
    )
    profile = str((cur.fetchone() or {}).get("content") or "")
    cur.execute(
        "SELECT title, content FROM ai_memories WHERE user_id = %s AND kind = 'summary' "
        "ORDER BY id DESC LIMIT 5",
        (uid,),
    )
    return profile, cur.fetchall()


def _extract_json(text):
    """从模型输出里提取第一个完整 JSON 对象。"""
    text = str(text or "").strip()
    start = text.find("{")
    if start < 0:
        return {}
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    data = json.loads(text[start:i + 1])
                    return data if isinstance(data, dict) else {}
                except ValueError:
                    return {}
    return {}


def finalize_session(conn, uid, session_id):
    """会话收尾：生成 L3 摘要条目与 L2 档案更新，然后结束会话。"""
    now_ms = int(time.time() * 1000)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT role, content FROM ai_messages WHERE session_id = %s AND user_id = %s "
            "AND role IN ('user','assistant') ORDER BY id",
            (session_id, uid),
        )
        rows = cur.fetchall()
        if not rows:
            cur.execute(
                "UPDATE ai_sessions SET status = 'ended', updated_at = %s "
                "WHERE id = %s AND user_id = %s",
                (now_ms, session_id, uid),
            )
            conn.commit()
            return
        transcript = "\n".join(
            ("用户：" if r["role"] == "user" else "教练：") + str(r["content"] or "")[:500]
            for r in rows
        )[-6000:]
    data = {}
    cfg = resolve_api_key(uid)
    if cfg["key"]:
        prompt = (
            "下面是一段用户与自律教练的对话。请只输出一个 JSON 对象，不要输出其它文字，格式："
            '{"topic":"会话主题，12字以内","conclusion":"本次会话的结论，一到两句话",'
            '"profileUpdates":["值得长期记住的用户信息（目标、偏好、重要结论），最多5条，没有就给空数组"]}'
            "\n对话记录：\n" + transcript
        )
        try:
            reply = ai_complete(
                [{"role": "user", "content": prompt}],
                cfg=cfg,
                temperature=0.3,
                timeout=60,
                max_tokens=800,
            )
            data = _extract_json(reply)
        except RuntimeError:
            data = {}
    with conn.cursor() as cur:
        topic = str(data.get("topic") or "").strip()[:60] or "对话摘要"
        conclusion = str(data.get("conclusion") or "").strip()[:500]
        if conclusion:
            cur.execute(
                "INSERT INTO ai_memories (user_id, kind, title, content, session_id, created_at) "
                "VALUES (%s, 'summary', %s, %s, %s, %s)",
                (uid, topic, conclusion, session_id, now_ms),
            )
        stamp = date.today().isoformat()
        for upd in (data.get("profileUpdates") or [])[:5]:
            upd = str(upd).strip()[:300]
            if not upd:
                continue
            line = "- {} {}".format(stamp, upd)
            cur.execute(
                "SELECT id, content FROM ai_memories WHERE user_id = %s AND kind = 'profile' "
                "ORDER BY id DESC LIMIT 1",
                (uid,),
            )
            prow = cur.fetchone()
            if prow:
                lines = [x for x in str(prow.get("content") or "").split("\n") if x.strip()]
                lines.append(line)
                if len(lines) > MAX_MEMORY_PROFILE_LINES:
                    lines = lines[-MAX_MEMORY_PROFILE_LINES:]
                cur.execute(
                    "UPDATE ai_memories SET content = %s WHERE id = %s AND user_id = %s",
                    ("\n".join(lines), prow["id"], uid),
                )
            else:
                cur.execute(
                    "INSERT INTO ai_memories (user_id, kind, title, content, session_id, created_at) "
                    "VALUES (%s, 'profile', %s, %s, %s, %s)",
                    (uid, "用户档案", line, session_id, now_ms),
                )
        cur.execute(
            "UPDATE ai_sessions SET status = 'ended', updated_at = %s "
            "WHERE id = %s AND user_id = %s",
            (now_ms, session_id, uid),
        )
    conn.commit()


def coach_history(rows):
    """L1 历史转 chat messages：跳过空消息，合并连续同角色。"""
    chat = []
    for row in rows:
        role = row["role"]
        content = str(row.get("content") or "").strip()
        if not content or role not in ("user", "assistant"):
            continue
        if chat and chat[-1]["role"] == role:
            chat[-1]["content"] = (chat[-1]["content"] + "\n" + content)[:4000]
        else:
            chat.append({"role": role, "content": content[:4000]})
    return chat


def coach_sse(event, data):
    return "event: {}\ndata: {}\n\n".format(
        event, json.dumps(data, ensure_ascii=False).replace("\n", " ")
    )


# ---------- 多模态：图片校验与消息组装 ----------
IMAGE_DATA_RE = re.compile(r"^data:image/(jpeg|png|webp);base64,")
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_ERROR_TEXT = "图片格式仅支持 JPG / PNG / WEBP，且大小不超过 5MB。"
IMAGE_VISION_FAIL_TEXT = (
    "当前模型无法识别图片（或图片被模型拒绝）。"
    "请在设置中更换支持视觉的模型，或去掉图片用文字提问。"
)
IMAGE_DEFAULT_PROMPT = "识别图片中的学习内容，并按需要帮我整理或创建学习任务。"


def validate_image_data(image):
    """校验 data URL 图片：格式白名单 + 解码后原始字节 ≤ 5MB。

    通过返回 None，非法返回可直接回给前端的错误文案。只在内存里解码，
    不打印内容、不落盘。
    """
    text = str(image or "").strip()
    if not text or not IMAGE_DATA_RE.match(text):
        return IMAGE_ERROR_TEXT
    b64 = text.split(",", 1)[1] if "," in text else ""
    if not b64:
        return IMAGE_ERROR_TEXT
    try:
        raw = base64.b64decode(b64 + "=" * (-len(b64) % 4), validate=True)
    except Exception:  # noqa: BLE001  损坏 base64 一律按格式非法处理
        return IMAGE_ERROR_TEXT
    if not raw or len(raw) > IMAGE_MAX_BYTES:
        return IMAGE_ERROR_TEXT
    return None


def build_user_content(message, image=None):
    """组装本轮用户内容：无图返回纯字符串（与原逻辑完全一致）；有图返回 OpenAI 兼容多模态数组。"""
    if not image:
        return message
    return [
        {"type": "text", "text": message or IMAGE_DEFAULT_PROMPT},
        {"type": "image_url", "image_url": {"url": image}},
    ]



# ---------- 视频输入（V4，复用现有视觉通道 qwen3-vl-plus，仅画面无音轨） ----------
VIDEO_DATA_RE = re.compile(r"^data:video/(mp4|webm|ogg|quicktime|x-matroska);base64,", re.IGNORECASE)
VIDEO_MAX_BYTES = 10 * 1024 * 1024
VIDEO_ERROR_TEXT = "视频仅支持 MP4 / WEBM / OGG / MOV，本地文件不超过 10MB；或直接提供公网视频 URL。"
VIDEO_VISION_FAIL_TEXT = (
    "当前模型无法识别视频（或视频被模型拒绝、超出时长/大小限制）。"
    "请更换支持视频理解的模型，或去掉视频用文字提问。"
)
VIDEO_DEFAULT_PROMPT = "识别视频中的学习内容，并按需要帮我整理或创建学习任务。"
VIDEO_PROMPT_RULE = (
    "本轮用户附带了视频（仅画面、无音轨）。先描述/识别视频中的学习内容；"
    "若用户要求据此创建任务，先用 list_tasks 查询已有任务避免重复，再按需调用任务工具；"
    "不要编造视频里没有的内容。"
)


def validate_video_data(video):
    """校验视频输入：公网 URL 直接放行（大小/时长由上游限制）；
    data URL 校验格式白名单 + 解码后原始字节 ≤ 10MB。只在内存解码，不打印内容、不落盘。"""
    text = str(video or "").strip()
    if not text:
        return VIDEO_ERROR_TEXT
    if text.startswith("http://") or text.startswith("https://"):
        return None
    if not VIDEO_DATA_RE.match(text):
        return VIDEO_ERROR_TEXT
    b64 = text.split(",", 1)[1] if "," in text else ""
    if not b64:
        return VIDEO_ERROR_TEXT
    try:
        raw = base64.b64decode(b64 + "=" * (-len(b64) % 4), validate=True)
    except Exception:  # noqa: BLE001  损坏 base64 一律按格式非法处理
        return VIDEO_ERROR_TEXT
    if not raw or len(raw) > VIDEO_MAX_BYTES:
        return VIDEO_ERROR_TEXT
    return None


def build_user_video_content(message, video, image=None):
    """组装视频多模态内容：[可选 image_url] + video_url + text。
    video 为 base64 data URL 或公网 URL，均放入 video_url.url。"""
    blocks = []
    if image:
        blocks.append({"type": "image_url", "image_url": {"url": image}})
    blocks.append({"type": "video_url", "video_url": {"url": video}})
    blocks.append({"type": "text", "text": message or VIDEO_DEFAULT_PROMPT})
    return blocks


def cleanup_failed_image_turn(conn, uid, session_id, user_msg_id, title_written, title_text):
    """图文回合「零输出失败」的清理：删掉本轮用户消息，必要时回退本次写入的会话标题；
    若清理后会话已无任何消息（多为本轮新建），连同空会话一起删除。

    只在还没 yield 过 delta/tool 的失败分支调用；清理自身出错不掩盖原始错误。
    """
    if not user_msg_id:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM ai_messages WHERE id = %s AND user_id = %s",
                (user_msg_id, uid),
            )
            if title_written and title_text:
                cur.execute(
                    "UPDATE ai_sessions SET title = '' WHERE id = %s AND user_id = %s AND title = %s",
                    (session_id, uid, title_text),
                )
            if session_id:
                cur.execute(
                    "DELETE FROM ai_sessions WHERE id = %s AND user_id = %s "
                    "AND NOT EXISTS (SELECT 1 FROM ai_messages WHERE session_id = %s AND user_id = %s)",
                    (session_id, uid, session_id, uid),
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[ai:coach-cleanup] %s", exc)


















# ---------- 语音识别（阿里云智能语音交互 · 一句话识别） ----------
# 浏览器 Web Speech API 依赖厂商境外云端，国内网络下必然 network 失败，因此改走服务端识别。
# 走 DashScope 原生多模态生成接口（qwen3-asr-flash），复用系统/个人模型 key，无需额外凭据。
ASR_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
ASR_MODEL = os.environ.get("ASR_MODEL", "qwen3-asr-flash")
ASR_MAX_BYTES = 4 * 1024 * 1024  # 16k/16bit 单声道约 2 分钟上限


def asr_configured(uid=None):
    return bool(resolve_api_key(uid).get("key"))


def asr_recognize(audio, uid=None):
    """把 WAV 音频交给 qwen3-asr-flash 转写，返回文本；失败抛 RuntimeError。"""
    cfg = resolve_api_key(uid)
    if not cfg.get("key"):
        raise RuntimeError("语音识别服务未配置")
    if not audio:
        raise RuntimeError("音频为空")
    if len(audio) > ASR_MAX_BYTES:
        raise RuntimeError("录音过长，请控制在 60 秒内")
    audio_url = "data:audio/wav;base64," + base64.b64encode(audio).decode()
    payload = {
        "model": ASR_MODEL,
        "input": {"messages": [{"role": "user", "content": [{"audio": audio_url}]}]},
    }
    req = urllib.request.Request(
        ASR_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + cfg["key"], "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            data = json.loads(res.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:200]
        raise RuntimeError("语音识别失败：{}".format(detail or exc.code))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("语音识别失败：{}".format(str(exc)[:120]))
    text = ""
    for choice in ((data or {}).get("output") or {}).get("choices") or []:
        for part in (choice.get("message") or {}).get("content") or []:
            text += part.get("text") or ""
    return text.strip()


def generate_periodic_report(uid, period="week"):
    """L4 周期性画像生成：支持 week（周一~今天）或 month（1 号~今天）。
    HTTP 路由（weekly/monthly）与 cron 记忆维护共用。失败抛 RuntimeError。"""
    cfg = resolve_api_key(uid)
    if not cfg["key"]:
        raise RuntimeError("AI 尚未配置：服务端还没有可用的模型密钥（api_keys 表或 .env 回退）")
    today = date.today()
    period = str(period).lower()
    if period == "month":
        period_start = today.replace(day=1)
        label = "月度"
        mem_kind = "monthly"
    else:
        period_start = today - timedelta(days=today.weekday())
        label = "周度"
        mem_kind = "weekly"

    conn = connect()
    data_lines = ["统计区间：{} 至 {}（{}）".format(period_start.isoformat(), today.isoformat(), label)]
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT {} FROM tasks WHERE user_id = %s "
                "ORDER BY section, sort, created_at".format(TASK_TOOL_COLUMNS),
                (uid,),
            )
            task_lines = []
            for row in cur.fetchall():
                done_dates = [d for d in str(row.get("done_dates") or "").split(",") if d]
                period_days = [d for d in done_dates if period_start.isoformat() <= d <= today.isoformat()]
                label_sec = SECTION_LABELS.get(row["section"], row["section"])
                task_lines.append(
                    "- [{}] {}：目标 {}，累计完成 {}，{}打卡 {} 天，今日打卡 {}".format(
                        label_sec, row["title"], _task_target_text(row), row["done"],
                        label,
                        len(period_days),
                        "是" if tool_task_done_today(row, today.isoformat()) else "否",
                    )
                )
            data_lines.append(
                "任务（空表示还没有任务）：\n"
                + ("\n".join(task_lines) if task_lines else "（暂无任务）")
            )
            cur.execute(
                "SELECT section, SUM(minutes) AS m, SUM(pages) AS p, COUNT(DISTINCT day) AS d "
                "FROM daily_progress WHERE user_id = %s AND day BETWEEN %s AND %s "
                "GROUP BY section",
                (uid, period_start, today),
            )
            prog_lines = []
            for r in cur.fetchall():
                label_sec = SECTION_LABELS.get(r["section"], r["section"])
                parts = ["打卡 {} 天".format(int(r["d"] or 0))]
                if int(r["m"] or 0):
                    parts.append("累计 {} 分钟".format(int(r["m"])))
                if int(r["p"] or 0):
                    parts.append("累计 {} 页".format(int(r["p"])))
                prog_lines.append("- {}：{}".format(label_sec, "，".join(parts)))
            data_lines.append(
                "{}每日记录汇总：\n".format(label)
                + ("\n".join(prog_lines) if prog_lines else "（{}暂无打卡记录）".format(label))
            )
            period_start_ms = int(datetime.combine(period_start, datetime.min.time()).timestamp() * 1000)
            cur.execute(
                "SELECT COUNT(*) AS n FROM ai_sessions WHERE user_id = %s AND created_at >= %s",
                (uid, period_start_ms),
            )
            data_lines.append("{}会话 {} 次".format(label, int((cur.fetchone() or {}).get("n") or 0)))
            cur.execute(
                "SELECT title, content FROM ai_memories WHERE user_id = %s AND kind = 'summary' "
                "AND created_at >= %s ORDER BY id DESC LIMIT 8",
                (uid, period_start_ms),
            )
            summaries = cur.fetchall()
            if summaries:
                data_lines.append(
                    "{}对话摘要：\n".format(label)
                    + "\n".join("- {}：{}".format(r["title"], r["content"]) for r in summaries)
                )
            profile, _ = coach_memory(cur, uid)
            if profile:
                data_lines.append("用户档案：\n" + profile[:1200])

        prompt = (
            "你是用户的自律教练。下面是用户{}的全部真实数据，只能使用这些数据，"
            "禁止编造或推测数据里没有的内容。\n"
            "请写一份{}画像：先两三句话总结整体节奏，再分板块点评，最后给一两条下周/下月建议。"
            "用中文，不超过 300 字。\n\n" + "\n\n".join(data_lines)
        ).format(label, label)
        report = ai_complete(
            [{"role": "user", "content": prompt}],
            cfg=cfg,
            temperature=0.4,
            timeout=90,
            max_tokens=900,
        )

        now_ms = int(time.time() * 1000)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO ai_memories (user_id, kind, title, content, created_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (uid, mem_kind, "{}画像 {}~{}".format(label, period_start.isoformat(), today.isoformat()), report, now_ms),
            )
        conn.commit()
    finally:
        conn.close()
    return report, now_ms


def generate_weekly_report(uid):
    """保留别名（兼容 cron_jobs.py 调用）。"""
    return generate_periodic_report(uid, period="week")














# ---------- 启动 ----------


# ---------------- FastAPI 适配：首页响应数据 ----------------
INDEX_CACHE_CONTROL = "no-cache"


def index_html():
    """返回首页 HTML 文本与所需响应头（替代原 Flask Response 版本）。"""
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    return html, {"Cache-Control": INDEX_CACHE_CONTROL, "Content-Type": "text/html; charset=utf-8"}
