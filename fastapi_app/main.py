# -*- coding: utf-8 -*-
"""凌时 · FastAPI 入口（第①批：账号与会话 5 个接口）。

迁移纪律：
- 路径 / 方法 / JSON 字段 / 错误文案 / 状态码与 Flask server.py 逐字一致；
- 业务 helper（connect / hash_password / check_password_hash / public_user / 常量）全部从 server 导入，不复制第二份；
- 会话 cookie 复用 Flask 的签名 serializer（core/session.py），迁移期前端无感；
- Flask server.py 继续保留运行，直到四批迁移全部验收通过。
"""
import re
import time
from datetime import date
from pathlib import Path
from typing import Optional

import pymysql
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError

from server import (
    AVATAR_TYPES,
    DARK_BGS,
    DEFAULT_DARK_BG,
    DEFAULT_LIGHT_BG,
    GYM_TASK_PREFIX,
    LIGHT_BGS,
    MAX_AVATAR_BYTES,
    PASSWORD_MAX_LEN,
    PASSWORD_MIN_LEN,
    REGISTER_MODE,
    SECTIONS,
    THEMES,
    UPLOAD_DIR,
    USERNAME_RE,
    app as flask_app,
    check_password_hash,
    clean_task,
    connect,
    ensure_user_settings,
    hash_password,
    normalize_nav_hidden,
    normalize_nav_order,
    progress_stats,
    public_user,
    record_daily_progress,
    settings_payload,
    task_json,
)

from .core.http import fail, json_body, ok
from .core.session import clear_session, resolve, set_session

app = FastAPI(title="凌时 FastAPI", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(RequestValidationError)
async def _on_validation_error(request: Request, exc: RequestValidationError):
    """Pydantic 校验失败也走既有错误格式，不暴露 422 细节。"""
    return fail(400, "参数错误")


# ---------------- ① 账号与会话 ----------------
@app.post("/api/register")
async def api_register(request: Request):
    # B2 注册策略：invite / closed 模式拒绝公开注册
    if REGISTER_MODE in ("invite", "closed"):
        return fail(403, "本项目采用邀请制注册，请联系管理员")
    body = await json_body(request)
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    confirm = str(body.get("confirmPassword") or "")

    if not USERNAME_RE.match(username):
        return fail(400, "用户名需为 3 到 24 位，可使用中文、字母、数字、下划线")
    if not PASSWORD_MIN_LEN <= len(password) <= PASSWORD_MAX_LEN:
        return fail(400, "密码长度需为 {} 到 {} 位".format(PASSWORD_MIN_LEN, PASSWORD_MAX_LEN))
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
        flask_app.logger.exception("[register] %s", exc)
        return fail(500, "注册失败，请稍后再试")
    finally:
        conn.close()

    resp = ok({"user": {"id": new_id, "username": username, "avatar": None}}, 201)
    set_session(resp, new_id)
    return resp


@app.post("/api/login")
async def api_login(request: Request):
    body = await json_body(request)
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

    resp = ok({"user": public_user(row)})
    set_session(resp, row["id"])
    return resp


@app.post("/api/logout")
async def api_logout(request: Request):
    resp = ok({"ok": True})
    clear_session(resp)
    return resp


@app.get("/api/me")
async def api_me(request: Request):
    uid, err = resolve(request)
    if err:
        resp = fail(401, err)
        if err == "账号不存在":
            clear_session(resp)
        return resp
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, avatar FROM users WHERE id = %s LIMIT 1", (uid,))
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        resp = fail(401, "账号不存在")
        clear_session(resp)
        return resp
    return ok({"user": public_user(row)})


@app.post("/api/avatar")
async def api_avatar(request: Request, avatar: Optional[UploadFile] = File(default=None)):
    uid, err = resolve(request)
    if err:
        return fail(401, err)

    if not avatar or not avatar.filename:
        return fail(400, "请选择一张图片")

    ext = AVATAR_TYPES.get((avatar.content_type or "").lower())
    if not ext:
        return fail(400, "只支持 PNG、JPG、WEBP、GIF 图片")

    data = await avatar.read()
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
        flask_app.logger.exception("[avatar] %s", exc)
        target.unlink(missing_ok=True)
        return fail(500, "头像保存失败")
    finally:
        conn.close()

    if old_url and old_url.startswith("/uploads/avatars/"):
        (UPLOAD_DIR / Path(old_url).name).unlink(missing_ok=True)

    return ok({"avatar": "/uploads/avatars/" + filename})


# ---------------- ② 业务数据（②-a：account / settings / tasks） ----------------
@app.get("/api/account/stats")
async def api_account_stats(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    conn = connect()
    try:
        with conn.cursor() as cur:
            stats = progress_stats(cur, uid)
    except Exception as exc:  # noqa: BLE001
        flask_app.logger.exception("[account:stats] %s", exc)
        return fail(500, "读取账号数据失败")
    finally:
        conn.close()
    return ok({"stats": stats})


@app.get("/api/account/checkins")
async def api_account_checkins(request: Request):
    """某个月有打卡记录的日期；section 可选 all / study / exercise。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    today = date.today()
    try:
        year = int(request.query_params.get("year") or today.year)
        month = int(request.query_params.get("month") or today.month)
    except (TypeError, ValueError):
        year, month = today.year, today.month
    if not (2000 <= year <= 2100) or not (1 <= month <= 12):
        return fail(400, "月份无效")
    section = (request.query_params.get("section") or "all").strip().lower()
    if section not in {"all", "study", "exercise"}:
        section = "all"
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    conn = connect()
    try:
        with conn.cursor() as cur:
            if section in ("study", "exercise"):
                cur.execute(
                    "SELECT DISTINCT day FROM daily_progress "
                    "WHERE user_id = %s AND section = %s AND day >= %s AND day < %s "
                    "ORDER BY day",
                    (uid, section, start, end),
                )
            else:
                cur.execute(
                    "SELECT DISTINCT day FROM daily_progress "
                    "WHERE user_id = %s AND day >= %s AND day < %s ORDER BY day",
                    (uid, start, end),
                )
            days = [int(row["day"].day) for row in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001
        flask_app.logger.exception("[account:checkins] %s", exc)
        return fail(500, "读取打卡记录失败")
    finally:
        conn.close()
    return ok({"year": year, "month": month, "section": section, "days": days})


@app.get("/api/settings")
async def api_settings_get(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
        flask_app.logger.exception("[settings:get] %s", exc)
        return fail(500, "读取设置失败")
    finally:
        conn.close()
    return ok({"settings": settings_payload(row)})


@app.put("/api/settings")
async def api_settings_put(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)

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
                cur.execute("SELECT custom_bg FROM user_settings WHERE user_id = %s LIMIT 1", (uid,))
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
        flask_app.logger.exception("[settings:put] %s", exc)
        return fail(500, "保存设置失败")
    finally:
        conn.close()
    return ok({"ok": True, "settings": settings_payload(row)})


@app.get("/api/tasks")
async def api_tasks_get(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)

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
        flask_app.logger.exception("[tasks:get] %s", exc)
        return fail(500, "读取任务失败")
    finally:
        conn.close()

    return ok({"tasks": data, "stats": stats})


@app.put("/api/tasks/{section}")
async def api_tasks_put(section: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if section not in SECTIONS:
        return fail(404, "分区不存在")

    body = await json_body(request)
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
        flask_app.logger.exception("[tasks:put] %s", exc)
        return fail(500, "保存任务失败")
    finally:
        conn.close()

    return ok({"ok": True, "tasks": cleaned, "stats": stats})
