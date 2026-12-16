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
from flask import Flask, Response, jsonify, redirect, request, send_from_directory, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parent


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
    '{"type":"set_theme","theme":"dark|light"}；'
    '{"type":"set_background","bg":"gym|street|desk|ridge|light-gym|light-street|light-desk|light-ridge"}；'
    '{"type":"navigate","target":"study|exercise|reading|calendar|assistant|account|settings"}；'
    '{"type":"open_checkins","kind":"all|study|exercise"}。'
    "规则：actions 最多 8 个；只是咨询、闲聊或问统计时 actions 为空数组；"
    "改任务、完成任务、删除任务前，必须从系统给出的任务列表里找最匹配的一项，不要编造标题；"
    "用户说全部完成时，为每个未完成任务各给一个 complete_task；"
    "新建任务 title 不超过 40 字，days 在 1 到 365 之间，minutes 在 0 到 600 之间，mode 只能是 countup、countdown 或 none；"
    "reply 用一句话说明你准备做什么或回答了什么，不要重复列出全部动作。"
)

SECTIONS = {"study", "exercise", "reading"}
MODES = {"countup", "countdown", "none"}
NAV_SECTIONS = ["study", "exercise", "reading", "calendar", "quit", "assistant"]
THEMES = {"dark", "light"}
DARK_BGS = {"dark-swallower", "dark-deep-sea", "dark-nebula", "dark-darth-vader", "custom"}
LIGHT_BGS = {"light-sky", "light-snow-forest", "light-saber", "light-mountain-evening", "custom"}
DEFAULT_DARK_BG = "dark-swallower"
DEFAULT_LIGHT_BG = "light-sky"
NAV_TARGETS = set(NAV_SECTIONS) | {"account", "settings"}
# 未配置模型时默认使用豆包的免费模型（火山方舟 OpenAI 兼容接口）
DEFAULT_AI_BASE = "https://ark.cn-beijing.volces.com/api/v3"
DEFAULT_AI_MODEL = "doubao-seed-1-6-flash-250715"
# 历史健身计划任务不再展示，仅保留前缀用于兼容过滤。
GYM_TASK_PREFIX = "gym-"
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
            # 提醒规则（用户级开关与参数；未配置的 kind 用 cron 内置默认）
            cur.execute(
                "CREATE TABLE IF NOT EXISTS reminder_rules ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,"
                "user_id INT UNSIGNED NOT NULL,"
                "kind VARCHAR(32) NOT NULL,"
                "enabled TINYINT NOT NULL DEFAULT 1,"
                "days INT NULL,"
                "time_of_day VARCHAR(5) NULL,"
                "created_at BIGINT NOT NULL,"
                "updated_at BIGINT NOT NULL,"
                "INDEX idx_reminder_rules_owner (user_id, kind),"
                "CONSTRAINT fk_reminder_rules_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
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
app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get("SESSION_SECRET", "ridebook-dev-secret"),
    SESSION_COOKIE_NAME="ridebook.sid",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # HTTPS 部署时在 .env 里设 SESSION_COOKIE_SECURE=1，会话 cookie 只经加密通道传输
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes"),
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
    JSON_AS_ASCII=False,
)

# ---------- 敏感字段加密 ----------
ENC_PREFIX = "enc:v1:"


def _secret_fernet():
    """用 SESSION_SECRET（或 AI_SECRET_KEY）派生对称密钥，密文只能由本服务解开。"""
    raw = (os.environ.get("AI_SECRET_KEY") or app.config["SECRET_KEY"] or "ridebook-dev-secret").encode("utf-8")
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
# 用 /study、/calendar 这样的路径直接打开对应功能（配合前端 ?section= 参数）
FEATURE_SECTIONS = ("study", "exercise", "reading", "calendar", "assistant")


def index_response():
    """返回首页（不缓存，便于 gzip 压缩）。"""
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    resp = Response(html, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


def fail(status, message):
    return jsonify({"error": message}), status


def current_user_id():
    uid = session.get("user_id")
    return uid if isinstance(uid, int) or (isinstance(uid, str) and uid.isdigit()) else None


def require_user():
    uid = current_user_id()
    if not uid:
        return None, fail(401, "请先登录")
    uid = int(uid)
    # 会话里的账号可能已被删除（清理测试号/后台删号），统一按未登录处理，避免外键报错
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (uid,))
            exists = cur.fetchone() is not None
    finally:
        conn.close()
    if not exists:
        session.pop("user_id", None)
        return None, fail(401, "账号不存在")
    return uid, None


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
    return {
        "id": row["id"],
        "title": row["title"],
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
    }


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

    return {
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
    m = re.fullmatch(r"every:([2-9]|1[0-9]|2[0-9]|30)", rule)
    if m:
        return "every:" + m.group(1)
    return ""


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
    return {
        "id": task_id,
        "title": title,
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
    }


# ---------- 账号 ----------
@app.get("/api/me")
def api_me():
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, avatar FROM users WHERE id = %s LIMIT 1", (uid,))
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        session.clear()
        return fail(401, "账号不存在")
    return jsonify({"user": public_user(row)})


@app.get("/api/account/stats")
def api_account_stats():
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            stats = progress_stats(cur, uid)
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("[account:stats] %s", exc)
        return fail(500, "读取账号数据失败")
    finally:
        conn.close()
    return jsonify({"stats": stats})


@app.get("/api/account/checkins")
def api_account_checkins():
    """某个月有打卡记录的日期；section 可选 all / study / exercise。"""
    uid, err = require_user()
    if err:
        return err
    today = date.today()
    try:
        year = int(request.args.get("year", today.year))
        month = int(request.args.get("month", today.month))
    except (TypeError, ValueError):
        year, month = today.year, today.month
    if not (2000 <= year <= 2100) or not (1 <= month <= 12):
        return fail(400, "月份无效")
    section = (request.args.get("section") or "all").strip().lower()
    if section not in {"all", "study", "exercise"}:
        section = "all"
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month + 1, 1)
    conn = connect()
    try:
        with conn.cursor() as cur:
            if section == "study":
                cur.execute(
                    "SELECT DISTINCT day FROM daily_progress "
                    "WHERE user_id = %s AND section = 'study' AND day >= %s AND day < %s "
                    "ORDER BY day",
                    (uid, start, end),
                )
            elif section == "exercise":
                cur.execute(
                    "SELECT DISTINCT day FROM daily_progress "
                    "WHERE user_id = %s AND section = 'exercise' AND day >= %s AND day < %s "
                    "ORDER BY day",
                    (uid, start, end),
                )
            else:
                cur.execute(
                    "SELECT DISTINCT day FROM daily_progress "
                    "WHERE user_id = %s AND day >= %s AND day < %s ORDER BY day",
                    (uid, start, end),
                )
            days = [int(row["day"].day) for row in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("[account:checkins] %s", exc)
        return fail(500, "读取打卡记录失败")
    finally:
        conn.close()
    return jsonify({"year": year, "month": month, "section": section, "days": days})


# ---------- 账号设置（导航顺序 / 主题 / 背景） ----------
@app.get("/api/settings")
def api_settings_get():
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            ensure_user_settings(cur, uid)
            cur.execute(
                "SELECT nav_order, nav_hidden, theme, bg_dark, bg_light, custom_bg FROM user_settings WHERE user_id = %s LIMIT 1",
                (uid,),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[settings:get] %s", exc)
        return fail(500, "读取设置失败")
    finally:
        conn.close()
    return jsonify({"settings": settings_payload(row)})


@app.put("/api/settings")
def api_settings_put():
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}

    updates = {}
    if "navOrder" in body:
        raw = body.get("navOrder")
        if not isinstance(raw, list):
            return fail(400, "导航顺序格式不正确")
        updates["nav_order"] = ",".join(normalize_nav_order(raw))
    if "navHidden" in body:
        raw = body.get("navHidden")
        if not isinstance(raw, list):
            return fail(400, "导航隐藏格式不正确")
        visible = normalize_nav_order(body.get("navOrder") or [])
        updates["nav_hidden"] = ",".join(normalize_nav_hidden(raw, visible))
    if "theme" in body:
        value = str(body.get("theme"))
        if value not in THEMES:
            return fail(400, "主题只能是 dark 或 light")
        updates["theme"] = value
    if "bgDark" in body:
        value = str(body.get("bgDark"))
        if value not in DARK_BGS:
            # 已下线的旧 id（如 gym/street/desk/ridge），规范化为默认暗背景
            value = DEFAULT_DARK_BG
        updates["bg_dark"] = value
    if "bgLight" in body:
        value = str(body.get("bgLight"))
        if value not in LIGHT_BGS:
            value = DEFAULT_LIGHT_BG
        updates["bg_light"] = value
    if "customBg" in body:
        value = body.get("customBg")
        if not isinstance(value, str):
            return fail(400, "自定义背景格式不正确")
        if value:
            if len(value) > 30000000:
                return fail(400, "自定义背景过大，请换一张更小的图片或视频")
            if not re.match(
                r"^data:(image/(jpeg|jpg|png|webp|gif)|video/(mp4|webm|ogg|quicktime|x-matroska));base64,",
                value,
            ):
                return fail(400, "自定义背景格式不正确")
        updates["custom_bg"] = value

    conn = connect()
    try:
        with conn.cursor() as cur:
            ensure_user_settings(cur, uid)
            if updates.get("bg_dark") == "custom" or updates.get("bg_light") == "custom":
                cur.execute(
                    "SELECT custom_bg FROM user_settings WHERE user_id = %s LIMIT 1",
                    (uid,),
                )
                current = cur.fetchone() or {}
                if not (updates.get("custom_bg") or current.get("custom_bg")):
                    return fail(400, "请先上传自定义背景")
            if updates:
                columns = ", ".join("{} = %s".format(key) for key in updates)
                cur.execute(
                    "UPDATE user_settings SET {} WHERE user_id = %s".format(columns),
                    tuple(updates.values()) + (uid,),
                )
            cur.execute(
                "SELECT nav_order, nav_hidden, theme, bg_dark, bg_light, custom_bg FROM user_settings WHERE user_id = %s LIMIT 1",
                (uid,),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[settings:put] %s", exc)
        return fail(500, "保存设置失败")
    finally:
        conn.close()
    return jsonify({"ok": True, "settings": settings_payload(row)})


@app.post("/api/register")
def api_register():
    # B2 注册策略：invite / closed 模式拒绝公开注册
    if REGISTER_MODE in ("invite", "closed"):
        return fail(403, "本项目采用邀请制注册，请联系管理员")
    body = request.get_json(silent=True) or {}
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    confirm = str(body.get("confirmPassword") or "")

    if not USERNAME_RE.match(username):
        return fail(400, "用户名需为 3 到 24 位，可使用中文、字母、数字、下划线")
    # A1 口令强度：8-64 位、禁纯数字、禁等于用户名
    if not PASSWORD_MIN_LEN <= len(password) <= PASSWORD_MAX_LEN:
        return fail(400, f"密码长度需为 {PASSWORD_MIN_LEN} 到 {PASSWORD_MAX_LEN} 位")
    if re.fullmatch(r"\d+", password):
        return fail(400, "密码不能全是数字")
    if password == username:
        return fail(400, "密码不能与用户名相同")
    if password != confirm:
        return fail(400, "两次输入的密码不一致")

    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE username = %s LIMIT 1", (username,))
            if cur.fetchone():
                return fail(409, "该用户名已被注册")
            cur.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, %s)",
                (username, hash_password(password)),
            )
            new_id = cur.lastrowid
        conn.commit()
    except pymysql.err.IntegrityError:
        conn.rollback()
        return fail(409, "该用户名已被注册")
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[register] %s", exc)
        return fail(500, "注册失败，请稍后再试")
    finally:
        conn.close()

    session.clear()
    session.permanent = True
    session["user_id"] = new_id
    return jsonify({"user": {"id": new_id, "username": username, "avatar": None}}), 201


@app.post("/api/login")
def api_login():
    body = request.get_json(silent=True) or {}
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    if not username or not password:
        return fail(400, "请输入用户名和密码")

    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, avatar FROM users WHERE username = %s LIMIT 1",
                (username,),
            )
            row = cur.fetchone()
    finally:
        conn.close()

    if not row or not check_password_hash(row["password_hash"], password):
        return fail(401, "用户名或密码不正确")

    session.clear()
    session.permanent = True
    session["user_id"] = row["id"]
    return jsonify({"user": public_user(row)})


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.post("/api/avatar")
def api_avatar():
    uid, err = require_user()
    if err:
        return err

    file = request.files.get("avatar")
    if not file or not file.filename:
        return fail(400, "请选择一张图片")

    ext = AVATAR_TYPES.get((file.mimetype or "").lower())
    if not ext:
        return fail(400, "只支持 PNG、JPG、WEBP、GIF 图片")

    data = file.read()
    if len(data) > MAX_AVATAR_BYTES:
        return fail(400, "头像不能超过 8MB")
    if not data:
        return fail(400, "请选择一张图片")

    filename = "u{}-{}{}".format(uid, int(time.time() * 1000), ext)
    target = UPLOAD_DIR / filename
    target.write_bytes(data)

    old_url = None
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT avatar FROM users WHERE id = %s LIMIT 1", (uid,))
            row = cur.fetchone()
            old_url = row["avatar"] if row else None
            cur.execute("UPDATE users SET avatar = %s WHERE id = %s", ("/uploads/avatars/" + filename, uid))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[avatar] %s", exc)
        target.unlink(missing_ok=True)
        return fail(500, "头像保存失败")
    finally:
        conn.close()

    if old_url and old_url.startswith("/uploads/avatars/"):
        (UPLOAD_DIR / Path(old_url).name).unlink(missing_ok=True)

    return jsonify({"avatar": "/uploads/avatars/" + filename})


# ---------- 任务（全部归属当前账号） ----------
@app.get("/api/tasks")
def api_tasks_get():
    uid, err = require_user()
    if err:
        return err

    data = {s: [] for s in SECTIONS}
    stats = {}
    conn = connect()
    try:
        with conn.cursor() as cur:
            # 历史健身计划任务不再展示。
            cur.execute(
                "SELECT id, section, title, url, days, minutes, unit, per_day, day_count, "
                "day_count_date, done_dates, mode, done, last_done_at, "
                "created_at, sort, start_date, end_date, repeat_rule, steps "
                "FROM tasks WHERE user_id = %s AND id NOT LIKE %s ORDER BY created_at DESC",
                (uid, GYM_TASK_PREFIX + "%"),
            )
            for row in cur.fetchall():
                if row["section"] in data:
                    data[row["section"]].append(task_json(row))
            stats = progress_stats(cur, uid)
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("[tasks:get] %s", exc)
        return fail(500, "读取任务失败")
    finally:
        conn.close()

    return jsonify({"tasks": data, "stats": stats})


@app.put("/api/tasks/<section>")
def api_tasks_put(section):
    uid, err = require_user()
    if err:
        return err
    if section not in SECTIONS:
        return fail(404, "分区不存在")

    body = request.get_json(silent=True) or {}
    raw_tasks = body.get("tasks")
    if not isinstance(raw_tasks, list):
        return fail(400, "任务数据格式不正确")
    if len(raw_tasks) > 500:
        return fail(400, "任务数量过多")

    cleaned = []
    seen = set()
    raw_missing = {}
    for raw in raw_tasks:
        task = clean_task(raw)
        if not task or task["id"] in seen:
            continue
        # 历史健身计划任务不再展示，前端同步时忽略。
        if task["id"].startswith(GYM_TASK_PREFIX):
            continue
        seen.add(task["id"])
        # 记录原始请求里缺失的进度/扩展字段，稍后用旧行回填，避免旧客户端把它们覆盖成默认值
        raw_missing[task["id"]] = set(
            key for key in ("done", "doneDates", "lastDoneAt", "repeatRule", "steps")
            if not isinstance(raw, dict) or key not in raw
        )
        cleaned.append(task)

    conn = connect()
    stats = {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, done, done_dates, last_done_at, day_count, day_count_date, "
                "repeat_rule, steps FROM tasks "
                "WHERE user_id = %s AND section = %s AND id NOT LIKE %s",
                (uid, section, GYM_TASK_PREFIX + "%"),
            )
            old_rows = {row["id"]: row for row in cur.fetchall()}
            # 请求体未携带的进度字段沿用旧行，done 键存在时保持原逻辑
            for t in cleaned:
                prev = old_rows.get(t["id"])
                missing = raw_missing.get(t["id"]) or set()
                if not prev or not missing:
                    continue
                if "done" in missing:
                    t["done"] = int(prev["done"] or 0)
                if "doneDates" in missing:
                    t["done_dates"] = prev["done_dates"] or ""
                if "lastDoneAt" in missing:
                    t["last_done_at"] = int(prev["last_done_at"] or 0)
                if "repeatRule" in missing:
                    t["repeat_rule"] = prev["repeat_rule"] or ""
                if "steps" in missing:
                    t["steps"] = prev["steps"] or None
            cur.execute(
                "DELETE FROM tasks WHERE user_id = %s AND section = %s AND id NOT LIKE %s",
                (uid, section, GYM_TASK_PREFIX + "%"),
            )
            if cleaned:
                cur.executemany(
                    "INSERT INTO tasks (id, user_id, section, title, url, days, minutes, unit, "
                    "per_day, day_count, day_count_date, done_dates, mode, done, "
                    "last_done_at, created_at, sort, start_date, end_date, repeat_rule, steps) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            t["id"], uid, section, t["title"], t["url"], t["days"], t["minutes"],
                            t["unit"], t["per_day"], t["day_count"], t["day_count_date"],
                            t["done_dates"], t["mode"], t["done"], t["last_done_at"], t["created_at"],
                            t["sort"], t["start_date"], t["end_date"],
                            t["repeat_rule"], t["steps"],
                        )
                        for t in cleaned
                    ],
                )
            today = date.today()
            for t in cleaned:
                prev = old_rows.get(t["id"])
                old_done = int(prev["done"]) if prev else 0
                done_delta = t["done"] - old_done
                # 每天多次且每次计时的任务：按新增的当天次数累计学习分钟
                quota_timed = (
                    section == "study" and t["unit"] == "day" and t["per_day"] > 1
                    and t["minutes"] > 0 and t["mode"] != "none"
                )
                if quota_timed:
                    prev_count = 0
                    if prev and prev["day_count_date"] == today:
                        prev_count = int(prev["day_count"] or 0)
                    new_count = int(t["day_count"] or 0) if t["day_count_date"] == today.isoformat() else 0
                    sessions = max(0, new_count - prev_count)
                    if sessions:
                        record_daily_progress(cur, uid, section, {"minutes": t["minutes"]}, sessions)
                    elif done_delta > 0:
                        record_daily_progress(cur, uid, section, {"minutes": 0}, done_delta)
                else:
                    record_daily_progress(cur, uid, section, t, done_delta)
            stats = progress_stats(cur, uid)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[tasks:put] %s", exc)
        return fail(500, "保存任务失败")
    finally:
        conn.close()

    return jsonify({"ok": True, "tasks": cleaned, "stats": stats})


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


@app.get("/api/quit")
def api_quit_get():
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM quit_habits WHERE user_id = %s ORDER BY sort ASC, created_at DESC",
                (uid,),
            )
            habits = [quit_habit_json(row) for row in cur.fetchall()]
            cur.execute(
                "SELECT id, habit_id, title, days, failed_at FROM quit_failures "
                "WHERE user_id = %s ORDER BY failed_at DESC LIMIT 300",
                (uid,),
            )
            failures = [
                {
                    "id": int(row["id"]),
                    "habitId": row["habit_id"],
                    "title": row["title"],
                    "days": int(row["days"] or 0),
                    "failedAt": int(row["failed_at"] or 0),
                }
                for row in cur.fetchall()
            ]
            stats = quit_stats(cur, uid)
    finally:
        conn.close()
    return jsonify({"habits": habits, "failures": failures, "stats": stats})


@app.post("/api/quit")
def api_quit_create():
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    title = str(body.get("title") or "").strip()[:40]
    if not title:
        return fail(400, "请填写要戒掉的坏习惯")
    try:
        target = int(body.get("targetDays") or 0)
    except (TypeError, ValueError):
        target = 0
    target = max(0, min(3650, target))
    habit_id = uuid.uuid4().hex[:16]
    now_ms = int(time.time() * 1000)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MIN(sort), 0) - 1 AS s FROM quit_habits WHERE user_id = %s",
                (uid,),
            )
            min_row = cur.fetchone()
            new_sort = int(min_row["s"] if min_row and min_row["s"] is not None else -1)
            cur.execute(
                "INSERT INTO quit_habits (id, user_id, title, target_days, start_at, created_at, sort) "
                "VALUES (%s, %s, %s, %s, 0, %s, %s)",
                (habit_id, uid, title, target, now_ms, new_sort),
            )
            stats = quit_stats(cur, uid)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        app.logger.exception("[quit:create] %s", exc)
        return fail(500, "添加失败")
    finally:
        conn.close()
    return jsonify({
        "ok": True,
        "habit": {"id": habit_id, "title": title, "targetDays": target, "startAt": 0, "createdAt": now_ms, "sort": new_sort},
        "stats": stats,
    })


@app.post("/api/quit/order")
def api_quit_order():
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    ids = body.get("ids")
    if not isinstance(ids, list):
        return fail(400, "参数错误")
    ids = [str(i)[:40] for i in ids][:200]
    conn = connect()
    try:
        with conn.cursor() as cur:
            for idx, habit_id in enumerate(ids):
                cur.execute(
                    "UPDATE quit_habits SET sort = %s WHERE id = %s AND user_id = %s",
                    (idx, habit_id, uid),
                )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        app.logger.exception("[quit:order] %s", exc)
        return fail(500, "排序保存失败")
    finally:
        conn.close()
    return jsonify({"ok": True})


@app.post("/api/quit/<habit_id>/start")
def api_quit_start(habit_id):
    uid, err = require_user()
    if err:
        return err
    now_ms = int(time.time() * 1000)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM quit_habits WHERE id = %s AND user_id = %s LIMIT 1",
                (habit_id, uid),
            )
            row = cur.fetchone()
            if not row:
                return fail(404, "习惯不存在")
            if int(row["start_at"] or 0) <= 0:
                cur.execute(
                    "UPDATE quit_habits SET start_at = %s WHERE id = %s AND user_id = %s",
                    (now_ms, habit_id, uid),
                )
            habit = quit_habit_json(row)
            habit["startAt"] = int(row["start_at"] or 0) or now_ms
            stats = quit_stats(cur, uid)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        app.logger.exception("[quit:start] %s", exc)
        return fail(500, "开始失败")
    finally:
        conn.close()
    return jsonify({"ok": True, "habit": habit, "stats": stats})


@app.post("/api/quit/<habit_id>/fail")
def api_quit_fail(habit_id):
    uid, err = require_user()
    if err:
        return err
    now_ms = int(time.time() * 1000)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM quit_habits WHERE id = %s AND user_id = %s LIMIT 1",
                (habit_id, uid),
            )
            row = cur.fetchone()
            if not row:
                return fail(404, "习惯不存在")
            start_at = int(row["start_at"] or 0)
            if start_at <= 0:
                return fail(400, "请先开始坚持")
            days = max(0, (now_ms - start_at) // 86400000)
            cur.execute(
                "INSERT INTO quit_failures (user_id, habit_id, title, days, failed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (uid, habit_id, row["title"], days, now_ms),
            )
            # 记录一次失败后重新开始计时
            cur.execute(
                "UPDATE quit_habits SET start_at = %s WHERE id = %s AND user_id = %s",
                (now_ms, habit_id, uid),
            )
            stats = quit_stats(cur, uid)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        app.logger.exception("[quit:fail] %s", exc)
        return fail(500, "记录失败")
    finally:
        conn.close()
    return jsonify({"ok": True, "days": int(days), "stats": stats})


@app.delete("/api/quit/<habit_id>")
def api_quit_delete(habit_id):
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM quit_habits WHERE id = %s AND user_id = %s",
                (habit_id, uid),
            )
            deleted = cur.rowcount > 0
            if not deleted:
                conn.rollback()
                return fail(404, "习惯不存在")
            stats = quit_stats(cur, uid)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        app.logger.exception("[quit:delete] %s", exc)
        return fail(500, "删除失败")
    finally:
        conn.close()
    return jsonify({"ok": True, "stats": stats})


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


@app.get("/api/ai/config")
def api_ai_config():
    uid, err = require_user()
    if err:
        return err
    return jsonify(ai_config_payload(uid))


@app.put("/api/ai/config")
def api_ai_config_put():
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    clear_key = bool(body.get("clear"))
    updates = {}
    save_plain_key = None
    if clear_key:
        # 清空自有 key：删除 api_keys 中该账号的行（各版本密文一并移除），并清空遗留字段
        updates = {"ai_base": "", "ai_model": "", "ai_key": ""}
    else:
        if "base" in body:
            base = str(body.get("base") or "").strip()
            if base:
                parsed = urlparse(base)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    return fail(400, "Base URL 需以 http:// 或 https:// 开头")
                if len(base) > 300:
                    return fail(400, "Base URL 太长")
            updates["ai_base"] = base.rstrip("/")
        if "model" in body:
            model = str(body.get("model") or "").strip()
            if len(model) > 120:
                return fail(400, "模型名称太长")
            updates["ai_model"] = model
        if "key" in body:
            key = str(body.get("key") or "").strip()
            if len(key) > 200:
                return fail(400, "API Key 太长")
            # 留空表示保持原来的 Key 不变；key 一律经 save_api_key 加密入库（api_keys），不再写 user_settings.ai_key
            if key:
                save_plain_key = key
    conn = connect()
    try:
        with conn.cursor() as cur:
            if clear_key:
                cur.execute(
                    "DELETE FROM api_keys WHERE user_id = %s AND purpose = 'deepseek'",
                    (uid,),
                )
            elif save_plain_key is not None:
                save_api_key(uid, "deepseek", save_plain_key, cur=cur)
            ensure_user_settings(cur, uid)
            if updates:
                columns = ", ".join("{} = %s".format(k) for k in updates)
                cur.execute(
                    "UPDATE user_settings SET {} WHERE user_id = %s".format(columns),
                    tuple(updates.values()) + (uid,),
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[ai:config-put] %s", exc)
        return fail(500, "保存模型配置失败")
    finally:
        conn.close()
    return jsonify({"ok": True, "config": ai_config_payload(uid)})


@app.post("/api/ai/test")
def api_ai_test():
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    stored = ai_config(uid)
    base = str(body.get("base") or "").strip() or stored["base"]
    model = str(body.get("model") or "").strip() or stored["model"]
    key = str(body.get("key") or "").strip() or stored["key"]
    if not key:
        return fail(400, "请先填写 API Key")
    if not base.startswith(("http://", "https://")):
        return fail(400, "Base URL 需以 http:// 或 https:// 开头")
    cfg = {"base": base.rstrip("/"), "model": model, "key": key}
    started = time.time()
    try:
        reply = ai_complete(
            [
                {"role": "system", "content": "你是一个连接测试接口，只回复 OK。"},
                {"role": "user", "content": "ping"},
            ],
            cfg=cfg,
            temperature=0,
            timeout=25,
            max_tokens=16,
        )
    except RuntimeError as exc:
        return fail(502, str(exc))
    return jsonify({
        "ok": True,
        "model": model,
        "latency": int((time.time() - started) * 1000),
        "reply": reply[:80],
    })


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
    sql = "SELECT id, section, title, days, minutes, mode, done, last_done_at FROM tasks WHERE user_id = %s"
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


@app.post("/api/assistant/chat")
def api_assistant_chat():
    uid, err = require_user()
    if err:
        return err
    cfg = ai_config(uid)
    if not cfg["key"]:
        return fail(503, "AI 尚未配置：请在设置 → AI 助手模型里填写 API Key，或配置服务端豆包密钥")

    body = request.get_json(silent=True) or {}
    raw = body.get("messages")
    if not isinstance(raw, list) or not raw:
        return fail(400, "请先说说你的目标")

    messages = []
    for item in raw[-12:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "")
        content = str(item.get("content") or "").strip()[:4000]
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    if not messages or messages[-1]["role"] != "user":
        return fail(400, "请先说说你的目标")

    conn = connect()
    try:
        with conn.cursor() as cur:
            context = assistant_context(cur, uid)
    finally:
        conn.close()

    system = ASSISTANT_SYSTEM_PROMPT + "\n" + context
    try:
        reply = ai_complete(
            [{"role": "system", "content": system}] + messages,
            cfg=cfg,
        )
    except RuntimeError as exc:
        return fail(502, str(exc))

    plan = parse_assistant_json(reply)
    return jsonify({
        "reply": plan["reply"],
        "actions": clean_assistant_actions(plan["actions"]),
    })


@app.post("/api/assistant/exec")
def api_assistant_exec():
    """执行助手给出的动作；写数据的动作在后端完成，界面动作交给前端。"""
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    actions = clean_assistant_actions(body.get("actions"))
    if not actions:
        return fail(400, "没有可执行的操作")

    done = []
    client = []
    settings_changed = False
    stats = None

    conn = connect()
    try:
        with conn.cursor() as cur:
            now_ms = int(time.time() * 1000)
            today_start = int(datetime.combine(date.today(), datetime.min.time()).timestamp() * 1000)
            for i, action in enumerate(actions):
                kind = action["type"]
                if kind == "create_task":
                    cur.execute(
                        "SELECT MIN(sort) AS s FROM tasks WHERE user_id = %s",
                        (uid,),
                    )
                    min_sort = (cur.fetchone() or {}).get("s")
                    sort = (int(min_sort) - 1) if min_sort is not None else 0
                    cur.execute(
                        "INSERT INTO tasks "
                        "(id, user_id, section, title, days, minutes, unit, mode, done, last_done_at, "
                        "created_at, sort, start_date, end_date) "
                        "VALUES (%s, %s, %s, %s, %s, %s, 'day', %s, 0, 0, %s, %s, %s, %s)",
                        (
                            "ai-" + uuid.uuid4().hex[:12], uid, action["section"], action["title"],
                            action["days"], action["minutes"], action["mode"], now_ms + i, sort,
                            date.today(),
                            date.today() + timedelta(days=max(0, action["days"] - 1)),
                        ),
                    )
                    done.append({
                        "type": kind,
                        "text": "已新建{}任务「{}」".format(
                            SECTION_LABELS[action["section"]], action["title"]),
                    })
                elif kind in TASK_ACTIONS:
                    row = find_task(cur, uid, action["title"], action.get("section"))
                    if not row:
                        done.append({"type": kind, "text": "没找到任务「{}」".format(action["title"]), "ok": False})
                        continue
                    if kind == "complete_task":
                        if int(row["done"]) >= int(row["days"]):
                            done.append({"type": kind, "text": "「{}」已经完成全部目标".format(row["title"]), "ok": False})
                            continue
                        if int(row["last_done_at"] or 0) >= today_start:
                            done.append({"type": kind, "text": "「{}」今天已经完成过".format(row["title"]), "ok": False})
                            continue
                        cur.execute(
                            "UPDATE tasks SET done = done + 1, last_done_at = %s, "
                            "done_dates = CONCAT_WS(',', NULLIF(done_dates, ''), %s) "
                            "WHERE id = %s AND user_id = %s",
                            (now_ms, date.today().isoformat(), row["id"], uid),
                        )
                        record_daily_progress(cur, uid, row["section"], row, 1)
                        done.append({"type": kind, "text": "已完成一次「{}」".format(row["title"])})
                    elif kind == "delete_task":
                        cur.execute("DELETE FROM tasks WHERE id = %s AND user_id = %s", (row["id"], uid))
                        done.append({"type": kind, "text": "已删除任务「{}」".format(row["title"])})
                    else:
                        sets = []
                        args = []
                        if action.get("newTitle"):
                            sets.append("title = %s")
                            args.append(action["newTitle"])
                        for field in ("days", "minutes", "mode"):
                            if field in action:
                                sets.append(field + " = %s")
                                args.append(action[field])
                        if not sets:
                            continue
                        cur.execute(
                            "UPDATE tasks SET {} WHERE id = %s AND user_id = %s".format(", ".join(sets)),
                            tuple(args + [row["id"], uid]),
                        )
                        done.append({"type": kind, "text": "已更新任务「{}」".format(row["title"])})
                elif kind == "set_theme":
                    ensure_user_settings(cur, uid)
                    cur.execute(
                        "UPDATE user_settings SET theme = %s WHERE user_id = %s",
                        (action["theme"], uid),
                    )
                    settings_changed = True
                    done.append({
                        "type": kind,
                        "text": "已切换到{}主题".format("亮色" if action["theme"] == "light" else "暗色"),
                    })
                    client.append({"type": "theme", "theme": action["theme"]})
                elif kind == "set_background":
                    column = "bg_light" if action["bg"].startswith("light-") else "bg_dark"
                    ensure_user_settings(cur, uid)
                    cur.execute(
                        "UPDATE user_settings SET {} = %s WHERE user_id = %s".format(column),
                        (action["bg"], uid),
                    )
                    settings_changed = True
                    done.append({"type": kind, "text": "已更换背景为 {}".format(action["bg"])})
                    client.append({"type": "background", "bg": action["bg"]})
                elif kind == "navigate":
                    client.append({"type": kind, "target": action["target"]})
                elif kind == "open_checkins":
                    client.append({"type": kind, "kind": action["kind"]})
            stats = progress_stats(cur, uid)
            cur.execute(
                "SELECT theme, bg_dark, bg_light FROM user_settings WHERE user_id = %s LIMIT 1",
                (uid,),
            )
            pref = cur.fetchone() or {}
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[assistant:exec] %s", exc)
        return fail(500, "执行操作失败")
    finally:
        conn.close()

    payload = {
        "ok": True,
        "done": done,
        "client": client,
        "stats": stats,
    }
    if settings_changed:
        payload["settings"] = {
            "theme": pref.get("theme") or "dark",
            "bgDark": pref.get("bg_dark") or DEFAULT_DARK_BG,
            "bgLight": pref.get("bg_light") or DEFAULT_LIGHT_BG,
        }
    return jsonify(payload)


# ---------- 静态资源 ----------
@app.get("/uploads/avatars/<path:filename>")
def avatar_file(filename):
    return send_from_directory(UPLOAD_DIR, filename, max_age=86400)


@app.get("/", defaults={"path": "index.html"})
@app.get("/<path:path>")
def static_file(path):
    path = path.replace("\\", "/").strip("/")
    if path in ("", "index.html"):
        return index_response()
    # /study、/calendar 这样的路径直接进入对应功能
    if path in FEATURE_SECTIONS:
        return redirect("/?section=" + path, code=302)
    if path in BLOCKED_FILES or path.startswith(BLOCKED_PREFIX):
        return fail(404, "资源不存在")
    suffix = Path(path).suffix.lower()
    if suffix not in STATIC_EXT:
        return fail(404, "资源不存在")
    # 文本资源自行读取，便于 gzip 压缩并带 ETag 校验
    if suffix in (".css", ".js"):
        full = (ROOT / path).resolve()
        try:
            full.relative_to(ROOT.resolve())
        except ValueError:
            return fail(404, "资源不存在")
        try:
            with open(full, "rb") as fp:
                data = fp.read()
        except OSError:
            return fail(404, "资源不存在")
        resp = Response(data, mimetype="text/css" if suffix == ".css" else "application/javascript")
        resp.headers["Cache-Control"] = "public, max-age=300"
        resp.add_etag()
        return resp.make_conditional(request)
    if suffix in (".html", ".json"):
        return send_from_directory(ROOT, path, max_age=0)
    return send_from_directory(ROOT, path, max_age=86400)


COMPRESSIBLE = (
    "text/html", "text/css", "application/javascript", "text/javascript",
    "application/json", "image/svg+xml", "text/plain",
)


@app.after_request
def compress_response(resp):
    """对文本响应做 gzip，减少首屏传输体积。"""
    if "gzip" not in (request.headers.get("Accept-Encoding") or "").lower():
        return resp
    if resp.direct_passthrough or resp.status_code != 200:
        return resp
    if (resp.mimetype or "") not in COMPRESSIBLE:
        return resp
    if "Content-Encoding" in resp.headers:
        return resp
    resp.headers.add("Vary", "Accept-Encoding")
    data = resp.get_data()
    if len(data) < 700:
        return resp
    resp.set_data(gzip.compress(data, 6))
    resp.headers["Content-Encoding"] = "gzip"
    resp.headers["Content-Length"] = str(len(resp.get_data()))
    return resp


@app.errorhandler(413)
def too_large(_err):
    return fail(413, "上传内容过大")


@app.errorhandler(HTTPException)
def http_error(err):
    if request.path.startswith("/api/"):
        return fail(err.code or 500, err.description or "请求失败")
    return err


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
    "9. 用中文回答。"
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
]

TASK_TOOL_COLUMNS = (
    "id, section, title, url, days, minutes, unit, per_day, day_count, "
    "day_count_date, done_dates, mode, done, last_done_at, created_at, sort, "
    "start_date, end_date"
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
    sql = "SELECT {} FROM tasks WHERE user_id = %s AND id NOT LIKE %s".format(TASK_TOOL_COLUMNS)
    args = [uid, GYM_TASK_PREFIX + "%"]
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

    now_ms = int(time.time() * 1000)
    with conn.cursor() as cur:
        cur.execute("SELECT MIN(sort) AS s FROM tasks WHERE user_id = %s", (uid,))
        min_sort = (cur.fetchone() or {}).get("s")
        sort = (int(min_sort) - 1) if min_sort is not None else 0
        task_id = "ai-" + uuid.uuid4().hex[:12]
        cur.execute(
            "INSERT INTO tasks (id, user_id, section, title, url, days, minutes, unit, per_day, "
            "day_count, day_count_date, mode, done, last_done_at, created_at, sort, "
            "start_date, end_date, done_dates) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0, NULL, %s, 0, 0, %s, %s, %s, %s, '')",
            (
                task_id, uid, section, title, clean_task_url(args.get("url")),
                days, minutes, unit, per_day, mode, now_ms, sort,
                start_date, end_date,
            ),
        )
        conn.commit()
        cur.execute(
            "SELECT {} FROM tasks WHERE id = %s AND user_id = %s".format(TASK_TOOL_COLUMNS),
            (task_id, uid),
        )
        row = cur.fetchone()
    if not row:
        return {"ok": False, "error": "创建后回读失败"}
    return {"ok": True, "task": task_json(row)}


# ---------- 工具层 T3：修改任务白名单字段（修改后回读确认） ----------
TASK_UPDATE_FIELDS = ("title", "url", "days", "minutes", "unit", "per_day", "mode",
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
        conn.commit()
        cur.execute(
            "SELECT {} FROM tasks WHERE id = %s AND user_id = %s".format(TASK_TOOL_COLUMNS),
            (row["id"], uid),
        )
        new_row = cur.fetchone()
    if not new_row:
        return {"ok": False, "error": "修改后回读失败"}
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
        "SELECT {} FROM tasks WHERE user_id = %s AND id NOT LIKE %s "
        "ORDER BY section, sort, created_at".format(TASK_TOOL_COLUMNS),
        (uid, GYM_TASK_PREFIX + "%"),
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


def cleanup_failed_image_turn(conn, uid, session_id, user_msg_id, title_written, title_text):
    """图文回合「零输出失败」的清理：删掉本轮用户消息，必要时回退本次写入的会话标题。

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
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        app.logger.exception("[ai:coach-cleanup] %s", exc)


@app.post("/api/ai/coach")
def api_ai_coach():
    """教练式对话（SSE 流式）：编排循环 deepseek-chat ↔ 工具 ↔ 结果回填 ↔ 答复。"""
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    message = str(body.get("message") or "").strip()[:4000]
    image = str(body.get("image") or "").strip()
    image_present = bool(image)
    if image_present:
        # 非法图片在写库前拦截，保证不进入 ai_messages
        reason = validate_image_data(image)
        if reason:
            return fail(400, reason)
    elif not message:
        return fail(400, "请先说一句话或选择一张图片。")
    cfg = resolve_api_key(uid)
    if not cfg["key"]:
        return fail(503, "AI 尚未配置：服务端还没有可用的模型密钥（api_keys 表或 .env 回退）")
    print("[ai:coach] model={} uid={}".format(cfg["model"], uid), flush=True)

    conn = connect()
    try:
        with conn.cursor() as cur:
            session_id = str(body.get("sessionId") or "").strip()[:40]
            if session_id:
                cur.execute(
                    "SELECT id FROM ai_sessions WHERE id = %s AND user_id = %s "
                    "AND status = 'active' LIMIT 1",
                    (session_id, uid),
                )
                if not cur.fetchone():
                    session_id = ""
            now_ms = int(time.time() * 1000)
            if not session_id:
                session_id = "as-" + uuid.uuid4().hex[:16]
                cur.execute(
                    "INSERT INTO ai_sessions (id, user_id, status, created_at, updated_at) "
                    "VALUES (%s, %s, 'active', %s, %s)",
                    (session_id, uid, now_ms, now_ms),
                )
            else:
                cur.execute(
                    "UPDATE ai_sessions SET updated_at = %s WHERE id = %s AND user_id = %s",
                    (now_ms, session_id, uid),
                )
            # L3 触发点之一：消息数超阈值，先归档收尾再开新会话
            cur.execute(
                "SELECT COUNT(*) AS n FROM ai_messages WHERE session_id = %s AND user_id = %s",
                (session_id, uid),
            )
            if int((cur.fetchone() or {}).get("n") or 0) >= MAX_SESSION_MESSAGES:
                finalize_session(conn, uid, session_id)
                session_id = "as-" + uuid.uuid4().hex[:16]
                now_ms = int(time.time() * 1000)
                cur.execute(
                    "INSERT INTO ai_sessions (id, user_id, status, created_at, updated_at) "
                    "VALUES (%s, %s, 'active', %s, %s)",
                    (session_id, uid, now_ms, now_ms),
                )
            # 历史只存文本占位，图片（base64）不落库
            stored_message = ("[图片] " + message).strip() if image_present else message
            cur.execute(
                "INSERT INTO ai_messages (session_id, user_id, role, content, created_at) "
                "VALUES (%s, %s, 'user', %s, %s)",
                (session_id, uid, stored_message, now_ms),
            )
            user_msg_id = cur.lastrowid
            # 会话标题：首条用户消息前 30 字（幂等，仅在 title 为空时写入；
            # 归档新建的会话与存量空标题会话在下一次发言时也会补上）
            title_text = re.sub(r"\s+", " ", stored_message).strip()[:30]
            title_written = False
            if title_text:
                cur.execute(
                    "UPDATE ai_sessions SET title = %s WHERE id = %s AND user_id = %s AND title = ''",
                    (title_text, session_id, uid),
                )
                title_written = cur.rowcount > 0
            conn.commit()
            profile, summaries = coach_memory(cur, uid)
            cur.execute(
                "SELECT role, content FROM ai_messages WHERE session_id = %s AND user_id = %s "
                "AND role IN ('user','assistant') ORDER BY id DESC LIMIT 20",
                (session_id, uid),
            )
            history = coach_history(list(reversed(cur.fetchall())))
    except Exception:
        conn.close()
        raise

    if image_present:
        # 本轮用户消息已写入 DB 并进入 history：把最后一条 user 的 content 换成多模态数组，
        # 更早的历史消息仍保持纯文本，顺序与内容不变。
        threaded = build_user_content(message, image)
        for item in reversed(history):
            if item.get("role") == "user":
                item["content"] = threaded
                break
        else:
            history.append({"role": "user", "content": threaded})

    weekday = "一二三四五六日"[date.today().weekday()]
    system_parts = [
        COACH_SYSTEM_PROMPT,
        "今天是 {}（周{}）。".format(date.today().isoformat(), weekday),
    ]
    if profile:
        system_parts.append("用户档案（长期记忆，供参考）：\n" + profile[:2000])
    if summaries:
        system_parts.append(
            "近期会话结论：\n"
            + "\n".join("- {}：{}".format(r["title"], r["content"]) for r in summaries)
        )
    messages = [{"role": "system", "content": "\n\n".join(system_parts)}] + history

    def generate():
        emitted_any = False
        try:
            yield coach_sse("meta", {"sessionId": session_id, "model": cfg["model"]})
            rounds = 0
            final_text = ""
            tool_log = []
            while rounds < MAX_TOOL_ROUNDS:
                rounds += 1
                stream = ai_chat_stream(messages, cfg, tools=COACH_TOOLS)
                text = stream["content"]
                if text:
                    final_text += text
                    yield coach_sse("delta", {"text": text})
                    emitted_any = True
                if stream["finish_reason"] != "tool_calls" or not stream["tool_calls"]:
                    if text:
                        messages.append({"role": "assistant", "content": text})
                    break
                calls = [
                    {
                        "id": tc["id"] or "call_{}_{}".format(rounds, i),
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"] or "{}"},
                    }
                    for i, tc in enumerate(stream["tool_calls"])
                ]
                assistant_msg = {"role": "assistant", "content": text or "", "tool_calls": calls}
                messages.append(assistant_msg)
                for call in calls:
                    name = call["function"]["name"]
                    try:
                        args = json.loads(call["function"]["arguments"])
                        if not isinstance(args, dict):
                            args = {}
                    except ValueError:
                        args = {}
                    result, summary = run_coach_tool(conn, uid, name, args)
                    ok = bool(result.get("ok"))
                    entry = {"name": name, "summary": summary, "ok": ok}
                    if not ok and result.get("error"):
                        entry["error"] = str(result["error"])
                    tool_log.append(entry)
                    yield coach_sse("tool", entry)
                    emitted_any = True
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    })
            else:
                # 超过工具轮数上限：强制总结收尾，不再提供工具
                messages.append({
                    "role": "user",
                    "content": "工具调用已达上限，不要再调用工具，直接根据已有结果总结回答。",
                })
                stream = ai_chat_stream(messages, cfg)
                if stream["content"]:
                    final_text += stream["content"]
                    yield coach_sse("delta", {"text": stream["content"]})
                    emitted_any = True
            now_ms = int(time.time() * 1000)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO ai_messages (session_id, user_id, role, content, tools, created_at) "
                    "VALUES (%s, %s, 'assistant', %s, %s, %s)",
                    (
                        session_id, uid, final_text or "（无回复）",
                        json.dumps(tool_log, ensure_ascii=False) if tool_log else None,
                        now_ms,
                    ),
                )
                cur.execute(
                    "UPDATE ai_sessions SET updated_at = %s WHERE id = %s AND user_id = %s",
                    (now_ms, session_id, uid),
                )
            conn.commit()
            yield coach_sse("done", {"reply": final_text, "sessionId": session_id, "tools": tool_log})
        except RuntimeError as exc:
            conn.rollback()
            if image_present and not emitted_any:
                # 图文回合零输出失败：本轮消息不留痕，且给出可操作的下一步提示
                cleanup_failed_image_turn(
                    conn, uid, session_id, user_msg_id, title_written, title_text)
                yield coach_sse("error", {"message": IMAGE_VISION_FAIL_TEXT})
            else:
                yield coach_sse("error", {"message": "对话失败：{}".format(str(exc)[:200])})
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            if image_present and not emitted_any:
                cleanup_failed_image_turn(
                    conn, uid, session_id, user_msg_id, title_written, title_text)
                yield coach_sse("error", {"message": IMAGE_VISION_FAIL_TEXT})
            else:
                yield coach_sse("error", {"message": "对话失败：{}".format(str(exc)[:200])})
        finally:
            conn.close()

    resp = Response(generate(), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


@app.post("/api/ai/session/end")
def api_ai_session_end():
    """显式结束会话：生成 L3 摘要 + L2 档案更新（L3 触发点之二）。"""
    uid, err = require_user()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    session_id = str(body.get("sessionId") or "").strip()[:40]
    if not session_id:
        return fail(400, "缺少 sessionId")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM ai_sessions WHERE id = %s AND user_id = %s LIMIT 1",
                (session_id, uid),
            )
            if not cur.fetchone():
                return fail(404, "会话不存在")
        finalize_session(conn, uid, session_id)
    finally:
        conn.close()
    return jsonify({"ok": True})


@app.delete("/api/ai/sessions/<sid>")
def api_ai_session_delete(sid):
    """删除会话：先级联删 messages（显式事务，FK 无 session_id CASCADE），再删 session。"""
    uid, err = require_user()
    if err:
        return err
    sid = str(sid or "").strip()[:40]
    if not sid:
        return fail(400, "缺少会话 id")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM ai_sessions WHERE id = %s AND user_id = %s LIMIT 1",
                (sid, uid),
            )
            if not cur.fetchone():
                return fail(404, "会话不存在")
            cur.execute(
                "DELETE FROM ai_messages WHERE session_id = %s AND user_id = %s",
                (sid, uid),
            )
            cur.execute(
                "DELETE FROM ai_sessions WHERE id = %s AND user_id = %s",
                (sid, uid),
            )
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True, "id": sid})


@app.put("/api/ai/sessions/<sid>")
def api_ai_session_rename(sid):
    """会话重命名（title），不允许空字符串作为新标题。"""
    uid, err = require_user()
    if err:
        return err
    sid = str(sid or "").strip()[:40]
    if not sid:
        return fail(400, "缺少会话 id")
    body = request.get_json(silent=True) or {}
    title = str(body.get("title") or "").strip()[:200]
    if not title:
        return fail(400, "标题不能为空")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE ai_sessions SET title = %s, updated_at = %s "
                "WHERE id = %s AND user_id = %s",
                (title, int(time.time() * 1000), sid, uid),
            )
            if cur.rowcount == 0:
                return fail(404, "会话不存在")
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True, "id": sid, "title": title})


@app.put("/api/ai/sessions/<sid>/reopen")
def api_ai_session_reopen(sid):
    """ended 会话续聊：status 回置 active，updated_at 更新。"""
    uid, err = require_user()
    if err:
        return err
    sid = str(sid or "").strip()[:40]
    if not sid:
        return fail(400, "缺少会话 id")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE ai_sessions SET status = 'active', updated_at = %s "
                "WHERE id = %s AND user_id = %s",
                (int(time.time() * 1000), sid, uid),
            )
            if cur.rowcount == 0:
                return fail(404, "会话不存在")
            cur.execute(
                "SELECT " + AI_SESSIONS_COLS + " FROM ai_sessions "
                "WHERE id = %s AND user_id = %s LIMIT 1",
                (sid, uid),
            )
            sess = cur.fetchone()
    finally:
        conn.close()
    return jsonify({"ok": True, "session": sess})


@app.get("/api/ai/sessions")
def api_ai_sessions_list():
    """会话列表（多会话切换）：按最近更新倒序，含标题/状态/消息数。
    参数：q=title LIKE 过滤；before_id=游标翻页（返回 updated_at < 该会话 的后续批）；limit≤50 默认 20。"""
    uid, err = require_user()
    if err:
        return err
    q = str(request.args.get("q") or "").strip()[:60]
    limit_raw = request.args.get("limit")
    limit = 20
    try:
        limit = max(1, min(50, int(limit_raw)))
    except (TypeError, ValueError):
        limit = 20
    before_id = str(request.args.get("before_id") or "").strip()[:40]
    conn = connect()
    try:
        with conn.cursor() as cur:
            before_updated = None
            if before_id:
                cur.execute(
                    "SELECT updated_at FROM ai_sessions WHERE id = %s AND user_id = %s LIMIT 1",
                    (before_id, uid),
                )
                row = cur.fetchone()
                before_updated = int(row["updated_at"]) if row else None
            sql = (
                "SELECT " + AI_SESSIONS_COLS + " FROM ai_sessions "
                "WHERE user_id = %s"
            )
            params = [uid]
            if q:
                sql += " AND title LIKE %s"
                params.append("%" + q + "%")
            if before_id and before_updated is not None:
                sql += " AND (updated_at < %s OR (updated_at = %s AND id < %s))"
                params.extend([before_updated, before_updated, before_id])
            sql += " ORDER BY updated_at DESC, id DESC LIMIT %s"
            params.append(limit + 1)  # 多取一条判断 has_more
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            has_more = len(rows) > limit
            if has_more:
                rows = rows[:limit]
            ids = [r["id"] for r in rows]
            counts = {}
            if ids:
                ph = ",".join(["%s"] * len(ids))
                cur.execute(
                    "SELECT session_id, COUNT(*) AS n FROM ai_messages "
                    "WHERE user_id = %s AND session_id IN (" + ph + ") "
                    "GROUP BY session_id",
                    (uid, *ids),
                )
                counts = {r["session_id"]: int(r["n"]) for r in cur.fetchall()}
            # 存量会话标题为空：取首条用户消息前 30 字兜底（与 coach 落库口径一致）
            firsts = {}
            empty_ids = [r["id"] for r in rows if not r["title"]]
            if empty_ids:
                ph = ",".join(["%s"] * len(empty_ids))
                cur.execute(
                    "SELECT session_id, content FROM ai_messages "
                    "WHERE user_id = %s AND session_id IN (" + ph + ") "
                    "AND role = 'user' ORDER BY session_id, id",
                    (uid, *empty_ids),
                )
                seen = set()
                for m in cur.fetchall():
                    sid = m["session_id"]
                    if sid in seen:
                        continue
                    seen.add(sid)
                    firsts[sid] = re.sub(r"\s+", " ", str(m["content"] or "")).strip()[:30]
    finally:
        conn.close()
    sessions = []
    for r in rows:
        title = str(r["title"] or "").strip() or firsts.get(r["id"], "")
        sessions.append({
            "id": r["id"],
            "title": title or "新会话",
            "status": r["status"],
            "createdAt": r["created_at"],
            "updatedAt": r["updated_at"],
            "messageCount": counts.get(r["id"], 0),
        })
    resp = {"sessions": sessions, "hasMore": has_more}
    if has_more:
        resp["nextBeforeId"] = sessions[-1]["id"] if sessions else ""
    return jsonify(resp)


@app.get("/api/ai/session")
def api_ai_session_get():
    """会话消息：不带 id 回最近一次进行中的会话（刷新恢复，保持旧行为）；
    带 id 返回指定会话（含已结束），供历史会话回看与续聊。"""
    uid, err = require_user()
    if err:
        return err
    want_id = str(request.args.get("id") or "").strip()[:40]
    conn = connect()
    try:
        with conn.cursor() as cur:
            if want_id:
                # 跨用户/不存在的会话一律 404，不泄露存在性
                cur.execute(
                    "SELECT " + AI_SESSIONS_COLS + " FROM ai_sessions "
                    "WHERE id = %s AND user_id = %s LIMIT 1",
                    (want_id, uid),
                )
                sess = cur.fetchone()
                if not sess:
                    return fail(404, "会话不存在")
                cur.execute(
                    "SELECT COUNT(*) AS n FROM ai_messages WHERE session_id = %s AND user_id = %s",
                    (sess["id"], uid),
                )
                total = int((cur.fetchone() or {}).get("n") or 0)
                cur.execute(
                    "SELECT role, content, tools, created_at FROM ai_messages "
                    "WHERE session_id = %s AND user_id = %s ORDER BY id DESC LIMIT %s",
                    (sess["id"], uid, SESSION_HISTORY_LIMIT),
                )
                msgs = list(reversed(cur.fetchall()))
            else:
                cur.execute(
                    "SELECT " + AI_SESSIONS_COLS + " FROM ai_sessions "
                    "WHERE user_id = %s AND status = 'active' "
                    "ORDER BY updated_at DESC LIMIT 1",
                    (uid,),
                )
                sess = cur.fetchone()
                msgs = []
                total = 0
                if sess:
                    cur.execute(
                        "SELECT COUNT(*) AS n FROM ai_messages WHERE session_id = %s AND user_id = %s",
                        (sess["id"], uid),
                    )
                    total = int((cur.fetchone() or {}).get("n") or 0)
                    cur.execute(
                        "SELECT role, content, tools, created_at FROM ai_messages "
                        "WHERE session_id = %s AND user_id = %s ORDER BY id DESC LIMIT 30",
                        (sess["id"], uid),
                    )
                    msgs = list(reversed(cur.fetchall()))
    finally:
        conn.close()
    messages = []
    for m in msgs:
        try:
            tools = json.loads(m["tools"]) if m.get("tools") else None
        except ValueError:
            tools = None
        messages.append({
            "role": m["role"],
            "content": m["content"] or "",
            "tools": tools,
            "createdAt": m["created_at"],
        })
    session_out = None
    if sess:
        session_out = {
            "id": sess["id"],
            "title": str(sess.get("title") or "").strip() or "新会话",
            "status": sess.get("status", "active"),
            "createdAt": sess["created_at"],
            "updatedAt": sess["updated_at"],
            "messageCount": total,
        }
    resp = {"session": session_out, "messages": messages}
    if want_id:
        resp["total"] = total
        resp["truncated"] = total > len(messages)
    return jsonify(resp)


@app.get("/api/ai/memory")
def api_ai_memory():
    """当前用户的长期记忆：L2 档案 + L3 摘要 + L4 周度画像。"""
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT content FROM ai_memories WHERE user_id = %s AND kind = 'profile' "
                "ORDER BY id DESC LIMIT 1",
                (uid,),
            )
            profile = str((cur.fetchone() or {}).get("content") or "")
            cur.execute(
                "SELECT title, content, session_id, created_at FROM ai_memories "
                "WHERE user_id = %s AND kind = 'summary' ORDER BY id DESC LIMIT 10",
                (uid,),
            )
            summaries = cur.fetchall()
            cur.execute(
                "SELECT title, content, created_at FROM ai_memories "
                "WHERE user_id = %s AND kind = 'weekly' ORDER BY id DESC LIMIT 3",
                (uid,),
            )
            weeklies = cur.fetchall()
    finally:
        conn.close()
    return jsonify({
        "profile": profile,
        "summaries": [
            {
                "title": r["title"],
                "content": r["content"],
                "sessionId": r.get("session_id"),
                "createdAt": r["created_at"],
            }
            for r in summaries
        ],
        "weeklies": [
            {"title": r["title"], "content": r["content"], "createdAt": r["created_at"]}
            for r in weeklies
        ],
    })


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
                "SELECT {} FROM tasks WHERE user_id = %s AND id NOT LIKE %s "
                "ORDER BY section, sort, created_at".format(TASK_TOOL_COLUMNS),
                (uid, GYM_TASK_PREFIX + "%"),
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


@app.post("/api/ai/weekly")
def api_ai_weekly():
    """L4 周度画像：聚合本周任务/打卡/对话生成画像；同周已生成则直接返回缓存（N-3）。"""
    uid, err = require_user()
    if err:
        return err
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    week_start_ms = int(datetime.combine(week_start, datetime.min.time()).timestamp() * 1000)
    # N-3: 同周缓存检查
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT content, created_at FROM ai_memories "
                "WHERE user_id = %s AND kind = 'weekly' AND created_at >= %s "
                "ORDER BY id DESC LIMIT 1",
                (uid, week_start_ms),
            )
            cached = cur.fetchone()
    finally:
        conn.close()
    if cached:
        return jsonify({"report": cached["content"], "createdAt": cached["created_at"], "cached": True})
    try:
        report, created_at = generate_periodic_report(uid, period="week")
    except RuntimeError as exc:
        return fail(502, str(exc))
    return jsonify({"report": report, "createdAt": created_at, "cached": False})


@app.post("/api/ai/monthly")
def api_ai_monthly():
    """L4 月度画像：聚合本月任务/打卡/对话生成画像；同月已生成则直接返回缓存（N-3）。"""
    uid, err = require_user()
    if err:
        return err
    today = date.today()
    month_start = today.replace(day=1)
    month_start_ms = int(datetime.combine(month_start, datetime.min.time()).timestamp() * 1000)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT content, created_at FROM ai_memories "
                "WHERE user_id = %s AND kind = 'monthly' AND created_at >= %s "
                "ORDER BY id DESC LIMIT 1",
                (uid, month_start_ms),
            )
            cached = cur.fetchone()
    finally:
        conn.close()
    if cached:
        return jsonify({"report": cached["content"], "createdAt": cached["created_at"], "cached": True})
    try:
        report, created_at = generate_periodic_report(uid, period="month")
    except RuntimeError as exc:
        return fail(502, str(exc))
    return jsonify({"report": report, "createdAt": created_at, "cached": False})


@app.get("/api/ai/plan")
def api_ai_plan_get():
    """L2 计划获取：scope=day/week/（可选，默认 day）；date=YYYY-MM-DD（可选，默认今天）。
    返回 ai_plans.content 解析后的 JSON 结构（N-2）。跨用户隔离。"""
    uid, err = require_user()
    if err:
        return err
    scope = str(request.args.get("scope") or "day").strip().lower()
    if scope not in ("day", "week"):
        return fail(400, "scope 必须是 day 或 week")
    date_raw = str(request.args.get("date") or "").strip()
    try:
        if date_raw:
            plan_date = datetime.strptime(date_raw[:10], "%Y-%m-%d").date()
        else:
            plan_date = date.today()
    except ValueError:
        return fail(400, "date 格式应为 YYYY-MM-DD")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, scope, plan_date, content, model, created_at FROM ai_plans "
                "WHERE user_id = %s AND scope = %s AND plan_date = %s "
                "ORDER BY id DESC LIMIT 1",
                (uid, scope, plan_date),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return jsonify({"found": False})
    try:
        content = json.loads(row["content"])
    except (TypeError, ValueError):
        content = {"raw": str(row["content"])}
    return jsonify({
        "found": True,
        "plan": {
            "id": row["id"],
            "scope": row["scope"],
            "planDate": row["plan_date"].isoformat(),
            "content": content,
            "model": row["model"],
            "createdAt": row["created_at"],
        },
    })


# ---------- 提醒规则 CRUD ----------
REMIND_KINDS = ("task_start", "task_end_near", "task_not_checked", "plan_item")
REMIND_KIND_META = {
    "task_start":       {"label": "任务今日开始",  "has_days": False, "has_time": False, "desc": "任务 start_date 等于今天时提醒"},
    "task_end_near":    {"label": "任务临近到期",  "has_days": True,  "has_time": False, "desc": "end_date 距今 N 天内提醒"},
    "task_not_checked": {"label": "当日未打卡汇总","has_days": False, "has_time": True,  "desc": "到指定时刻汇总今日未打卡任务"},
    "plan_item":        {"label": "计划条目时间点","has_days": False, "has_time": False, "desc": "当日 AI 计划条目的 time 到点提醒"},
}


@app.get("/api/reminder_rules")
def api_reminder_rules_get():
    """返回当前用户所有提醒规则；未配置的 kind 用内置默认。"""
    uid, err = require_user()
    if err:
        return err
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT kind, enabled, days, time_of_day, created_at, updated_at "
                "FROM reminder_rules WHERE user_id = %s", (uid,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    data = {r["kind"]: {
        "enabled": bool(int(r["enabled"] or 0)),
        "days": int(r["days"]) if r.get("days") is not None else None,
        "timeOfDay": (r.get("time_of_day") or "").strip() or None,
    } for r in rows}
    out = []
    for kind in REMIND_KINDS:
        meta = REMIND_KIND_META[kind]
        row = data.get(kind, {"enabled": True, "days": None, "timeOfDay": None})
        out.append({
            "kind": kind,
            "label": meta["label"],
            "desc": meta["desc"],
            "hasDays": meta["has_days"],
            "hasTime": meta["has_time"],
            "enabled": row["enabled"],
            "days": row["days"],
            "timeOfDay": row["timeOfDay"],
        })
    return jsonify({"rules": out})


@app.put("/api/reminder_rules")
def api_reminder_rules_put():
    """批量 upsert 提醒规则：body.rules = [{kind, enabled, days?, timeOfDay?}]。"""
    uid, err = require_user()
    if err:
        return err
    payload = request.get_json(silent=True) or {}
    rules_in = payload.get("rules") or []
    if not isinstance(rules_in, list) or not rules_in:
        return jsonify({"error": "rules 必须是非空数组"}), 400
    now_ms = int(time.time() * 1000)
    conn = connect()
    try:
        with conn.cursor() as cur:
            for r in rules_in:
                kind = str(r.get("kind") or "").strip()
                if kind not in REMIND_KINDS:
                    continue
                enabled = 1 if bool(r.get("enabled", True)) else 0
                meta = REMIND_KIND_META[kind]
                days_val = r.get("days")
                days_val = int(days_val) if meta["has_days"] and days_val is not None and days_val != "" else None
                tod_val = r.get("timeOfDay") or r.get("time_of_day")
                tod_str = str(tod_val or "").strip() if meta["has_time"] else ""
                # 校验 HH:MM 格式
                if tod_str:
                    if not re.match(r"^\d{2}:\d{2}$", tod_str):
                        return jsonify({"error": f"{kind} timeOfDay 必须是 HH:MM"}), 400
                cur.execute(
                    "INSERT INTO reminder_rules (user_id, kind, enabled, days, time_of_day, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE enabled=VALUES(enabled), days=VALUES(days), "
                    "time_of_day=VALUES(time_of_day), updated_at=VALUES(updated_at)",
                    (uid, kind, enabled, days_val, tod_str or None, now_ms, now_ms),
                )
            cur.execute(
                "SELECT kind, enabled, days, time_of_day FROM reminder_rules WHERE user_id = %s", (uid,),
            )
            rows = cur.fetchall()
        conn.commit()
    finally:
        conn.close()
    data = {r["kind"]: {
        "enabled": bool(int(r["enabled"] or 0)),
        "days": int(r["days"]) if r.get("days") is not None else None,
        "timeOfDay": (r.get("time_of_day") or "").strip() or None,
    } for r in rows}
    out = []
    for kind in REMIND_KINDS:
        meta = REMIND_KIND_META[kind]
        row = data.get(kind, {"enabled": True, "days": None, "timeOfDay": None})
        out.append({
            "kind": kind, "label": meta["label"], "desc": meta["desc"],
            "hasDays": meta["has_days"], "hasTime": meta["has_time"],
            "enabled": row["enabled"], "days": row["days"], "timeOfDay": row["timeOfDay"],
        })
    return jsonify({"ok": True, "rules": out})


# ---------- 启动 ----------
if __name__ == "__main__":
    init_database()
    if not os.environ.get("SESSION_SECRET", "").strip():
        # 使用内置开发密钥时，会话 cookie 可被任意伪造（等于绕过登录）。
        # 本地开发可接受；生产部署前必须在 .env 设置随机 SESSION_SECRET。
        print("[安全警告] SESSION_SECRET 未设置：正在使用内置开发密钥，会话可被伪造。生产部署前请在 .env 设置随机密钥。")
    print("凌时 已启动：http://localhost:{}/".format(PORT))
    print("数据库：{} · 用户：{}@{}".format(DB_NAME, DB_CONFIG["user"], DB_CONFIG["host"]))
    app.run(host="127.0.0.1", port=PORT, threaded=True, debug=False, use_reloader=False)
