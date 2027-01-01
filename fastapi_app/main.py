# -*- coding: utf-8 -*-
"""凌时 FastAPI 入口。负责路由、身份校验、请求校验及 HTTP / SSE 响应。"""
import hashlib
import json
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import pymysql
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, RedirectResponse, StreamingResponse
from starlette.responses import Response as SResponse

from .core.experience import award_progress, record_units
from .core.logic import (
    AI_SESSIONS_COLS,
    ASSISTANT_SYSTEM_PROMPT,
    AVATAR_TYPES,
    ASR_MAX_BYTES,
    BLOCKED_FILES,
    BLOCKED_PREFIX,
    COACH_SYSTEM_PROMPT,
    COACH_TOOLS,
    checked_coach_text,
    DARK_BGS,
    DEFAULT_DARK_BG,
    DEFAULT_LIGHT_BG,
    FEATURE_SECTIONS,
    IMAGE_VISION_FAIL_TEXT,
    LIGHT_BGS,
    MAX_AVATAR_BYTES,
    MAX_SESSION_MESSAGES,
    MAX_TOOL_ROUNDS,
    PASSWORD_MAX_LEN,
    PASSWORD_MIN_LEN,
    PORT,
    REGISTER_MODE,
    ROOT,
    SECTION_LABELS,
    SECTIONS,
    SESSION_HISTORY_LIMIT,
    STATIC_EXT,
    TASK_ACTIONS,
    THEMES,
    BORDER_EFFECTS,
    UPLOAD_DIR,
    USERNAME_RE,
    ai_complete,
    ai_config,
    ai_config_payload,
    ai_chat_stream,
    assistant_context,
    asr_configured,
    asr_recognize,
    build_user_content,
    build_user_video_content,
    check_password_hash,
    clean_assistant_actions,
    cleanup_failed_image_turn,
    clean_task,
    scheduled_on,
    clean_todo_input,
    coach_history,
    coach_memory,
    coach_sse,
    connect,
    ensure_user_settings,
    finalize_session,
    find_task,
    generate_periodic_report,
    hash_password,
    index_html,
    init_database,
    normalize_nav_hidden,
    normalize_nav_order,
    progress_stats,
    public_user,
    quit_habit_json,
    quit_stats,
    record_daily_progress,
    resolve_api_key,
    run_coach_tool,
    save_api_key,
    settings_payload,
    task_json,
    todo_json,
    validate_image_data,
    validate_video_data,
    VIDEO_PROMPT_RULE,
    VIDEO_VISION_FAIL_TEXT,
    _LOG,
)

from .core.http import fail, json_body, ok
from .models import CoachIn, LoginIn, RegisterIn, TasksPutIn, TodoCreateIn, TodoUpdateIn
from .core.session import clear_session, resolve, set_session
from .features import router as features_router, init_features
from .rewards import router as rewards_router
from .records import router as records_router
from .coach import router as coach_router

@asynccontextmanager
async def lifespan(_app):
    """启动时确保表结构与迁移就绪（等价原 server.py 的 init_database 调用）。"""
    init_database()
    init_features()
    yield


app = FastAPI(title="凌时 FastAPI", version="3.0.0", docs_url=None, redoc_url=None,
              openapi_url=None, lifespan=lifespan)
app.include_router(features_router)
app.include_router(rewards_router)
app.include_router(records_router)
app.include_router(coach_router)

# 与 Flask after_request 等价：文本响应 ≥700 字节做 gzip（level 6）。
# Starlette 的 GZipMiddleware 会自动跳过 text/event-stream，SSE 不受影响。
app.add_middleware(GZipMiddleware, minimum_size=700, compresslevel=6)


@app.exception_handler(RequestValidationError)
async def _on_validation_error(request: Request, exc: RequestValidationError):
    """Pydantic 校验失败也走既有错误格式，不暴露 422 细节。"""
    return fail(400, "参数错误")


class InvalidBody(ValueError):
    """只携带可返回给客户端的中文提示。"""


@app.exception_handler(InvalidBody)
async def _on_invalid_body(request: Request, exc: InvalidBody):
    return fail(400, str(exc))


@app.exception_handler(Exception)
async def _on_unexpected_error(request: Request, exc: Exception):
    """Keep uncaught API/storage failures on the documented JSON error contract."""
    _LOG.error("[api:unhandled] %s %s: %s", request.method, request.url.path, type(exc).__name__)
    return fail(500, "请求失败，请稍后再试")


async def validated_body(request: Request, schema: type[BaseModel], message: str = "参数错误") -> dict:
    # 在注册策略 / 身份校验之后解析，保留 403 / 401 的优先级。
    try:
        raw = await request.json()
    except ValueError:
        raise InvalidBody(message) from None
    try:
        data = schema.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        field = first["loc"][0] if first["loc"] else None
        if schema is TasksPutIn and field == "tasks" and first["type"] == "too_long":
            message = "任务数量过多"
        if schema in (TodoCreateIn, TodoUpdateIn) and isinstance(raw, dict):
            message = {
                "title": "待办标题应为文本" if raw.get("title") else "待办标题不能为空",
                "subtasks": "子任务格式不正确",
                "done": "完成状态仅支持布尔值或 0、1",
                "duration": "待办时长需为 0 到 1440 的整数",
            }.get(field, message)
        raise InvalidBody(message) from None
    # 区分缺省与显式清空，特别是任务历史进度与待办部分更新。
    return data.model_dump(exclude_unset=True)


# ---------------- ① 账号与会话 ----------------
@app.post("/api/register")
async def api_register(request: Request):
    # B2 注册策略：invite / closed 模式拒绝公开注册
    if REGISTER_MODE in ("invite", "closed"):
        return fail(403, "本项目采用邀请制注册，请联系管理员")
    body = await validated_body(request, RegisterIn)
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
        _LOG.exception("[register] %s", exc)
        return fail(500, "注册失败，请稍后再试")
    finally:
        conn.close()

    resp = ok({"user": {"id": new_id, "username": username, "avatar": None}}, 201)
    set_session(resp, new_id)
    return resp


@app.post("/api/login")
async def api_login(request: Request):
    body = await validated_body(request, LoginIn)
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
        _LOG.exception("[avatar] %s", exc)
        target.unlink(missing_ok=True)
        return fail(500, "头像保存失败")
    finally:
        conn.close()

    if old_url and old_url.startswith("/uploads/avatars/"):
        (UPLOAD_DIR / Path(old_url).name).unlink(missing_ok=True)

    return ok({"avatar": "/uploads/avatars/" + filename})


# ---------------- 语音识别（qwen3-asr-flash） ----------------
@app.get("/api/asr")
async def api_asr_status(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    return ok({"enabled": asr_configured(uid)})


@app.post("/api/asr")
async def api_asr(request: Request, audio: Optional[UploadFile] = File(default=None)):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if not asr_configured(uid):
        return fail(503, "语音识别服务未配置")
    if audio is None:
        return fail(400, "请提供音频")
    raw = await audio.read()
    if not raw:
        return fail(400, "请提供音频")
    if len(raw) > ASR_MAX_BYTES:
        return fail(400, "录音过长，请控制在 60 秒内")
    try:
        text = await run_in_threadpool(asr_recognize, raw, uid)
    except RuntimeError as exc:
        _LOG.warning("[asr] %s", exc)
        return fail(502, str(exc)[:120])
    return ok({"text": text})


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
        _LOG.exception("[account:stats] %s", exc)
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
        _LOG.exception("[account:checkins] %s", exc)
        return fail(500, "读取打卡记录失败")
    finally:
        conn.close()
    return ok({"year": year, "month": month, "section": section, "days": days})


@app.post("/api/account/password")
async def api_account_password(request: Request):
    """修改密码：校验旧密码 + 新密码规则，成功后仅更新哈希。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
    old_password = str(body.get("oldPassword") or "")
    new_password = str(body.get("newPassword") or "")
    confirm = str(body.get("confirmPassword") or "")
    if not old_password:
        return fail(400, "请输入当前密码")
    if not PASSWORD_MIN_LEN <= len(new_password) <= PASSWORD_MAX_LEN:
        return fail(400, "密码长度需为 {} 到 {} 位".format(PASSWORD_MIN_LEN, PASSWORD_MAX_LEN))
    if re.fullmatch(r"\d+", new_password):
        return fail(400, "密码不能全是数字")
    if new_password != confirm:
        return fail(400, "两次输入的密码不一致")
    if new_password == old_password:
        return fail(400, "新密码不能与当前密码相同")

    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, password_hash FROM users WHERE id = %s LIMIT 1", (uid,)
            )
            row = cur.fetchone()
            if not row or not check_password_hash(row["password_hash"], old_password):
                return fail(400, "当前密码不正确")
            if new_password == row["username"]:
                return fail(400, "密码不能与用户名相同")
            cur.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s",
                (hash_password(new_password), uid),
            )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[account:password] %s", exc)
        return fail(500, "修改密码失败")
    finally:
        conn.close()
    return ok({"ok": True})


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
                "SELECT nav_order, nav_hidden, theme, border_effect, border_enabled, bg_dark, bg_light, custom_bg FROM user_settings WHERE user_id = %s LIMIT 1",
                (uid,),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[settings:get] %s", exc)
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
    if "borderEnabled" in body:
        if not isinstance(body["borderEnabled"], bool):
            return fail(400, "边框开关格式不正确")
        updates["border_enabled"] = int(body["borderEnabled"])
    if "borderEffect" in body:
        effect = str(body["borderEffect"])
        if effect not in BORDER_EFFECTS:
            return fail(400, "未知的边框动效")
        updates["border_effect"] = effect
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
                "SELECT nav_order, nav_hidden, theme, border_effect, border_enabled, bg_dark, bg_light, custom_bg FROM user_settings WHERE user_id = %s LIMIT 1",
                (uid,),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[settings:put] %s", exc)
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
            cur.execute(
                "SELECT id, section, title, first_step, duration_feedback, url, days, minutes, unit, per_day, day_count, "
                "day_count_date, done_dates, mode, done, last_done_at, "
                "created_at, sort, start_date, end_date, repeat_rule, steps "
                "FROM tasks WHERE user_id = %s ORDER BY created_at DESC",
                (uid,),
            )
            for row in cur.fetchall():
                if row["section"] in data:
                    data[row["section"]].append(task_json(row))
            cur.execute("SELECT task_id, day, kind, note, count_units, minutes FROM task_adjustments WHERE user_id = %s", (uid,))
            adjustments = {}
            for row in cur.fetchall():
                adjustments.setdefault(row["task_id"], []).append({
                    "day": row["day"].isoformat(), "kind": row["kind"], "note": row["note"],
                    "count": row["count_units"], "minutes": row["minutes"]})
            for items in data.values():
                for task in items:
                    task["adjustments"] = adjustments.get(task["id"], [])
            stats = progress_stats(cur, uid)
    except Exception as exc:  # noqa: BLE001
        _LOG.exception("[tasks:get] %s", exc)
        return fail(500, "读取任务失败")
    finally:
        conn.close()

    return ok({"tasks": data, "stats": stats})


@app.post("/api/tasks/{section}/{task_id}/adjustment")
async def task_adjustment(section: str, task_id: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if section not in ("study", "exercise"):
        return fail(404, "分区不存在")
    try:
        body = await request.json()
        day = date.fromisoformat(str(body.get("day", "")))
        kind = body.get("kind")
        note = str(body.get("note") or "").strip()[:240]
        count = int(body.get("count") or 1)
        minutes = int(body.get("minutes") or 0)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return fail(400, "日期格式不正确")
    if kind not in ("makeup", "leave", "undo") or day > date.today() or not 1 <= count <= 100 or not 0 <= minutes <= 1440:
        return fail(400, "调整类型或日期无效")
    if kind != "undo" and not note:
        return fail(400, "请填写调整原因")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (uid,))
            cur.execute("SELECT * FROM tasks WHERE user_id = %s AND section = %s AND id = %s FOR UPDATE",
                        (uid, section, task_id))
            task = cur.fetchone()
            if not task or task["unit"] != "day":
                return fail(404, "仅按天任务支持调整")
            key = day.isoformat()
            cur.execute("SELECT kind FROM task_adjustments WHERE user_id = %s AND task_id = %s AND day = %s",
                        (uid, task_id, day))
            existing = cur.fetchone()
            dates = [d for d in (task["done_dates"] or "").split(",") if d]
            if kind == "undo":
                if not existing:
                    return fail(409, "没有可撤销的调整")
                if existing["kind"] == "makeup" and key in dates:
                    dates.remove(key)
                    cur.execute("UPDATE tasks SET done = GREATEST(0, done - 1), done_dates = %s WHERE id = %s AND user_id = %s",
                                (",".join(dates), task_id, uid))
                cur.execute("DELETE FROM task_adjustments WHERE user_id = %s AND task_id = %s AND day = %s",
                            (uid, task_id, day))
            else:
                start = task["start_date"] or datetime.fromtimestamp(task["created_at"] / 1000).date()
                end = task["end_date"] or (start + timedelta(days=int(task["days"]) - 1))
                if existing or key in dates or not start <= day <= end or not scheduled_on(day, start, task["repeat_rule"]):
                    return fail(409, "该日不在计划内或已有记录")
                stored_kind = kind
                if kind == "makeup":
                    if day >= date.today() or int(task["done"]) >= int(task["days"]):
                        return fail(409, "只能为未达成目标的历史日期补签")
                    rule = task["repeat_rule"] or ""
                    if rule.startswith("weekquota:"):
                        monday = day - timedelta(days=day.weekday())
                        sunday = monday + timedelta(days=6)
                        weekly_count = sum(monday.isoformat() <= d <= sunday.isoformat() for d in dates)
                        if weekly_count >= int(rule[10:]):
                            return fail(409, "该周已达到目标天数")
                    quota = int(task["per_day"] or 1)
                    if count > quota:
                        return fail(400, "补签次数超过每日目标")
                    if count == quota:
                        dates.append(key)
                        cur.execute("UPDATE tasks SET done = done + 1, done_dates = %s WHERE id = %s AND user_id = %s",
                                    (",".join(sorted(dates)), task_id, uid))
                    else:
                        stored_kind = "partial"
                    if count == quota:
                        record_units(cur, uid, section, "daily", task_id + "/" + key, 0, 1)
                        if int(task["done"]) + 1 >= int(task["days"]):
                            record_units(cur, uid, section, "finish", task_id, 0, 1)
                cur.execute("INSERT INTO task_adjustments (user_id, task_id, day, kind, note, count_units, minutes) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (uid, task_id, day, stored_kind, note, count if kind == "makeup" else 0,
                             minutes if kind == "makeup" and section == "study" else 0))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[task:adjustment] %s", exc)
        return fail(500, "保存调整失败")
    finally:
        conn.close()
    return ok({"ok": True})


@app.put("/api/tasks/{section}")
async def api_tasks_put(section: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if section not in SECTIONS:
        return fail(404, "分区不存在")

    body = await validated_body(request, TasksPutIn, "任务数据格式不正确")
    raw_tasks = body["tasks"]
    cleaned = []
    seen = set()
    raw_missing = {}
    for raw in raw_tasks:
        task = clean_task(raw)
        if not task or task["id"] in seen:
            continue
        seen.add(task["id"])
        # 记录原始请求里缺失的进度/扩展字段，稍后用旧行回填，避免旧客户端把它们覆盖成默认值
        raw_missing[task["id"]] = set(
            key for key in ("done", "doneDates", "lastDoneAt", "repeatRule", "steps",
                            "firstStep", "durationFeedback")
            if not isinstance(raw, dict) or key not in raw
        )
        cleaned.append(task)

    conn = connect()
    stats = {}
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (uid,))
            cur.execute(
                "SELECT id, done, done_dates, last_done_at, day_count, day_count_date, "
                "repeat_rule, steps, first_step, duration_feedback FROM tasks "
                "WHERE user_id = %s AND section = %s",
                (uid, section),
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
                if "firstStep" in missing:
                    t["first_step"] = prev.get("first_step") or ""
                if "durationFeedback" in missing:
                    t["duration_feedback"] = prev.get("duration_feedback") or None
            cur.execute(
                "DELETE FROM tasks WHERE user_id = %s AND section = %s",
                (uid, section),
            )
            removed_ids = set(old_rows) - {t["id"] for t in cleaned}
            for removed_id in removed_ids:
                cur.execute("DELETE FROM task_adjustments WHERE user_id = %s AND task_id = %s", (uid, removed_id))
            if cleaned:
                cur.executemany(
                    "INSERT INTO tasks (id, user_id, section, title, first_step, duration_feedback, url, days, minutes, unit, "
                    "per_day, day_count, day_count_date, done_dates, mode, done, "
                    "last_done_at, created_at, sort, start_date, end_date, repeat_rule, steps) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            t["id"], uid, section, t["title"], t["first_step"], t["duration_feedback"], t["url"], t["days"], t["minutes"],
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
            award_progress(cur, uid, section, old_rows, cleaned, today)
            stats = progress_stats(cur, uid)
        conn.commit()
    except pymysql.err.IntegrityError as exc:  # noqa: BLE001
        conn.rollback()
        code = exc.args[0] if exc.args else 0
        if code == 1062:
            return fail(409, "任务 ID 冲突，请刷新后重试")
        _LOG.exception("[tasks:put] %s", exc)
        return fail(500, "保存任务失败")
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[tasks:put] %s", exc)
        return fail(500, "保存任务失败")
    finally:
        conn.close()

    return ok({"ok": True, "tasks": cleaned, "stats": stats})


# ---------------- ②-c 待办（全部归属当前账号） ----------------
@app.get("/api/todos")
async def api_todos_get(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM todos WHERE user_id = %s "
                "ORDER BY done ASC, due_date IS NULL ASC, due_date ASC, created_at DESC",
                (uid,),
            )
            todos = [todo_json(row) for row in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001
        _LOG.exception("[todos:get] %s", exc)
        return fail(500, "读取待办失败")
    finally:
        conn.close()
    return ok({"todos": todos})


@app.post("/api/todos")
async def api_todos_post(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await validated_body(request, TodoCreateIn, "待办数据格式不正确")
    cleaned, error = clean_todo_input(body)
    if error:
        return fail(400, error)
    now_ms = int(time.time() * 1000)
    completed_at = now_ms if cleaned["done"] else 0
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(sort), -1) + 1 AS next_sort FROM todos WHERE user_id = %s",
                (uid,),
            )
            next_row = cur.fetchone()
            next_sort = int(next_row["next_sort"] or 0)
            cur.execute(
                "INSERT INTO todos (user_id, title, due_date, due_time, duration, repeat_rule, "
                "priority, category, location, subtasks, done, completed_at, created_at, updated_at, sort) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    uid, cleaned["title"], cleaned["due_date"], cleaned["due_time"],
                    cleaned["duration"], cleaned["repeat_rule"], cleaned["priority"],
                    cleaned["category"], cleaned["location"], cleaned["subtasks"],
                    cleaned["done"], completed_at, now_ms, now_ms, next_sort,
                ),
            )
            cur.execute(
                "SELECT * FROM todos WHERE id = %s AND user_id = %s LIMIT 1",
                (cur.lastrowid, uid),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[todos:post] %s", exc)
        return fail(500, "创建待办失败")
    finally:
        conn.close()
    return ok({"todo": todo_json(row)})


@app.put("/api/todos/{todo_id:int}")
async def api_todos_put(todo_id: int, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await validated_body(request, TodoUpdateIn, "待办数据格式不正确")
    cleaned, error = clean_todo_input(body, partial=True)
    if error:
        return fail(400, error)
    conn = connect()
    advanced = False
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM todos WHERE id = %s AND user_id = %s LIMIT 1",
                (todo_id, uid),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return fail(404, "待办不存在")
            if not cleaned:
                conn.rollback()
                return fail(400, "没有可修改的待办字段")

            now_ms = int(time.time() * 1000)
            old_done = bool(row.get("done"))
            new_done = bool(cleaned.get("done", old_done))
            if not old_done and new_done:
                repeat_rule = cleaned.get("repeat_rule", row.get("repeat_rule") or "none")
                due_date = cleaned["due_date"] if "due_date" in cleaned else row.get("due_date")
                if repeat_rule != "none" and due_date:
                    if isinstance(due_date, datetime):
                        due_date = due_date.date()
                    elif not isinstance(due_date, date):
                        due_date = datetime.strptime(str(due_date), "%Y-%m-%d").date()
                    today = date.today()
                    while True:
                        if repeat_rule == "daily":
                            due_date += timedelta(days=1)
                        elif repeat_rule == "weekly":
                            due_date += timedelta(days=7)
                        else:
                            year = due_date.year + (1 if due_date.month == 12 else 0)
                            month = 1 if due_date.month == 12 else due_date.month + 1
                            if month == 12:
                                following_month = date(year + 1, 1, 1)
                            else:
                                following_month = date(year, month + 1, 1)
                            month_end = (following_month - timedelta(days=1)).day
                            due_date = date(year, month, min(due_date.day, month_end))
                        if due_date > today:
                            break
                    cleaned["due_date"] = due_date.isoformat()
                    cleaned["done"] = 0
                    cleaned["completed_at"] = now_ms
                    advanced = True
                else:
                    cleaned["done"] = 1
                    cleaned["completed_at"] = now_ms
            elif old_done and not new_done:
                cleaned["done"] = 0
                cleaned["completed_at"] = 0

            cleaned["updated_at"] = now_ms
            assignments = ", ".join("{} = %s".format(key) for key in cleaned)
            cur.execute(
                "UPDATE todos SET {} WHERE id = %s AND user_id = %s".format(assignments),
                tuple(cleaned.values()) + (todo_id, uid),
            )
            cur.execute(
                "SELECT * FROM todos WHERE id = %s AND user_id = %s LIMIT 1",
                (todo_id, uid),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[todos:put] %s", exc)
        return fail(500, "更新待办失败")
    finally:
        conn.close()
    payload = {"todo": todo_json(row)}
    if advanced:
        payload["advanced"] = True
    return ok(payload)


@app.delete("/api/todos/{todo_id:int}")
async def api_todos_delete(todo_id: int, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM todos WHERE id = %s AND user_id = %s",
                (todo_id, uid),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return fail(404, "待办不存在")
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[todos:delete] %s", exc)
        return fail(500, "删除待办失败")
    finally:
        conn.close()
    return ok({"ok": True})


@app.post("/api/todos/order")
async def api_todos_order(request: Request):
    """按传入的 id 顺序写入 sort（1 次请求保存整列表顺序）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
    ids = body.get("ids")
    if not isinstance(ids, list):
        return fail(400, "参数错误")
    ids = [str(i)[:40] for i in ids][:1000]
    conn = connect()
    try:
        with conn.cursor() as cur:
            for idx, todo_id in enumerate(ids):
                if not todo_id.isdigit():
                    continue
                cur.execute(
                    "UPDATE todos SET sort = %s WHERE id = %s AND user_id = %s",
                    (idx, int(todo_id), uid),
                )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[todos:order] %s", exc)
        return fail(500, "排序保存失败")
    finally:
        conn.close()
    return ok({"ok": True})


# ---------------- ②-b 坚持（quit） ----------------
@app.get("/api/quit")
async def api_quit_get(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    return ok({"habits": habits, "failures": failures, "stats": stats})


@app.post("/api/quit")
async def api_quit_create(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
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
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[quit:create] %s", exc)
        return fail(500, "添加失败")
    finally:
        conn.close()
    return ok({
        "ok": True,
        "habit": {"id": habit_id, "title": title, "targetDays": target, "startAt": 0, "createdAt": now_ms, "sort": new_sort},
        "stats": stats,
    })


@app.post("/api/quit/order")
async def api_quit_order(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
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
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[quit:order] %s", exc)
        return fail(500, "排序保存失败")
    finally:
        conn.close()
    return ok({"ok": True})


@app.post("/api/quit/{habit_id}/start")
async def api_quit_start(habit_id: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[quit:start] %s", exc)
        return fail(500, "开始失败")
    finally:
        conn.close()
    return ok({"ok": True, "habit": habit, "stats": stats})


@app.post("/api/quit/{habit_id}/fail")
async def api_quit_fail(habit_id: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[quit:fail] %s", exc)
        return fail(500, "记录失败")
    finally:
        conn.close()
    return ok({"ok": True, "days": int(days), "stats": stats})


@app.delete("/api/quit/{habit_id}")
async def api_quit_delete(habit_id: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _LOG.exception("[quit:delete] %s", exc)
        return fail(500, "删除失败")
    finally:
        conn.close()
    return ok({"ok": True, "stats": stats})


# ---------------- ③-a AI 配置与会话管理（JSON，非 SSE） ----------------
@app.get("/api/ai/config")
async def api_ai_config_get(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    return ok(ai_config_payload(uid))


@app.put("/api/ai/config")
async def api_ai_config_put(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
    clear_key = bool(body.get("clear"))
    updates = {}
    save_plain_key = None
    if clear_key:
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
        _LOG.exception("[ai:config-put] %s", exc)
        return fail(500, "保存模型配置失败")
    finally:
        conn.close()
    return ok({"ok": True, "config": ai_config_payload(uid)})


@app.post("/api/ai/test")
async def api_ai_test(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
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
        reply = await run_in_threadpool(
            ai_complete,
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
    return ok({
        "ok": True,
        "model": model,
        "latency": int((time.time() - started) * 1000),
        "reply": reply[:80],
    })


@app.post("/api/ai/session/end")
async def api_ai_session_end(request: Request):
    """显式结束会话：生成 L3 摘要 + L2 档案更新（L3 触发点之二）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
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
        await run_in_threadpool(finalize_session, conn, uid, session_id)
    finally:
        conn.close()
    return ok({"ok": True})


@app.delete("/api/ai/sessions/{sid}")
async def api_ai_session_delete(sid: str, request: Request):
    """删除会话：先删 messages（FK 无 CASCADE），再删 session。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    return ok({"ok": True, "id": sid})


@app.put("/api/ai/sessions/{sid}")
async def api_ai_session_rename(sid: str, request: Request):
    """会话重命名（title），不允许空字符串。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    sid = str(sid or "").strip()[:40]
    if not sid:
        return fail(400, "缺少会话 id")
    body = await json_body(request)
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
    return ok({"ok": True, "id": sid, "title": title})


@app.put("/api/ai/sessions/{sid}/reopen")
async def api_ai_session_reopen(sid: str, request: Request):
    """ended 会话续聊：status 回置 active。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    return ok({"ok": True, "session": sess})


@app.get("/api/ai/sessions")
async def api_ai_sessions_list(request: Request):
    """会话列表：q 过滤 + before_id 游标 + limit≤50（默认 20）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    q = str(request.query_params.get("q") or "").strip()[:60]
    limit_raw = request.query_params.get("limit")
    try:
        limit = max(1, min(50, int(limit_raw)))
    except (TypeError, ValueError):
        limit = 20
    before_id = str(request.query_params.get("before_id") or "").strip()[:40]
    conn = connect()
    firsts = {}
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
            sql = "SELECT " + AI_SESSIONS_COLS + " FROM ai_sessions WHERE user_id = %s"
            params = [uid]
            if q:
                sql += " AND title LIKE %s"
                params.append("%" + q + "%")
            if before_id and before_updated is not None:
                sql += " AND (updated_at < %s OR (updated_at = %s AND id < %s))"
                params.extend([before_updated, before_updated, before_id])
            sql += " ORDER BY updated_at DESC, id DESC LIMIT %s"
            params.append(limit + 1)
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
                    sid2 = m["session_id"]
                    if sid2 in seen:
                        continue
                    seen.add(sid2)
                    firsts[sid2] = re.sub(r"\s+", " ", str(m["content"] or "")).strip()[:30]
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
    return ok(resp)


# ---------------- ③-a 余量：assistant chat/exec、session 详情、memory ----------------
@app.post("/api/assistant/chat")
async def api_assistant_chat(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    cfg = ai_config(uid)
    if not cfg["key"]:
        return fail(503, "AI 尚未配置：请在设置 → AI 助手模型里填写 API Key，或配置服务端豆包密钥")

    body = await json_body(request)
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
        reply = await run_in_threadpool(
            ai_complete,
            [{"role": "system", "content": system}] + messages,
            cfg=cfg,
        )
    except RuntimeError as exc:
        return fail(502, str(exc))

    plan = parse_assistant_json(reply)
    return ok({
        "reply": plan["reply"],
        "actions": clean_assistant_actions(plan["actions"]),
    })


@app.post("/api/assistant/exec")
async def api_assistant_exec(request: Request):
    """执行助手给出的动作；写数据的动作在后端完成，界面动作交给前端。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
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
            cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (uid,))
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
                        today = date.today()
                        daily = row["section"] != "reading" and row["unit"] != "times"
                        if daily and int(row["last_done_at"] or 0) >= today_start:
                            done.append({"type": kind, "text": "「{}」今天已经完成过".format(row["title"]), "ok": False})
                            continue
                        quota = max(1, row["per_day"]) if daily else 1
                        count = row["day_count"] if row["day_count_date"] == today else 0
                        next_count = min(count + 1, quota)
                        increment = int(next_count == quota)
                        cur.execute(
                            "UPDATE tasks SET done = done + %s, "
                            "last_done_at = IF(%s, %s, last_done_at), "
                            "done_dates = IF(%s, CONCAT_WS(',', NULLIF(done_dates, ''), %s), done_dates), "
                            "day_count = %s, day_count_date = %s WHERE id = %s AND user_id = %s",
                            (increment, increment, now_ms, increment, today.isoformat(),
                             next_count, today, row["id"], uid),
                        )
                        updated = dict(row, done=row["done"] + increment,
                                       day_count=next_count, day_count_date=today, last_done_at=now_ms)
                        award_progress(cur, uid, row["section"], {row["id"]: row}, [updated], today)
                        record_daily_progress(cur, uid, row["section"], row, increment)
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
                        "text": "已切换到{}主题".format(THEMES[action["theme"]]),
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
        _LOG.exception("[assistant:exec] %s", exc)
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
    return ok(payload)


@app.get("/api/ai/session")
async def api_ai_session_get(request: Request):
    """会话消息：不带 id 回最近一次进行中的会话；带 id 返回指定会话（含 truncated）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    want_id = str(request.query_params.get("id") or "").strip()[:40]
    conn = connect()
    try:
        with conn.cursor() as cur:
            if want_id:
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
    return ok(resp)


@app.get("/api/ai/memory")
async def api_ai_memory(request: Request):
    """当前用户的长期记忆：L2 档案 + L3 摘要 + L4 周度画像。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
    return ok({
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


# ---------------- ③-b 教练 SSE + 周期画像 + 计划 ----------------
@app.post("/api/ai/coach")
async def api_ai_coach(request: Request):
    """教练式对话（SSE 流式）：编排循环 模型 ↔ 工具 ↔ 结果回填 ↔ 答复。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await validated_body(request, CoachIn)
    message = str(body.get("message") or "").strip()[:4000]
    image = str(body.get("image") or "").strip()
    image_present = bool(image)
    video = str(body.get("video") or "").strip()
    video_present = bool(video)
    if image_present:
        # 非法图片在写库前拦截，保证不进入 ai_messages
        reason = validate_image_data(image)
        if reason:
            return fail(400, reason)
    if video_present:
        # 非法视频在写库前拦截，保证不进入 ai_messages
        reason = validate_video_data(video)
        if reason:
            return fail(400, reason)
    if not message and not image_present and not video_present:
        return fail(400, "请先说一句话，或选择一张图片 / 一段视频。")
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
                await run_in_threadpool(finalize_session, conn, uid, session_id)
                session_id = "as-" + uuid.uuid4().hex[:16]
                now_ms = int(time.time() * 1000)
                cur.execute(
                    "INSERT INTO ai_sessions (id, user_id, status, created_at, updated_at) "
                    "VALUES (%s, %s, 'active', %s, %s)",
                    (session_id, uid, now_ms, now_ms),
                )
            # 历史只存文本占位，图片/视频（base64）不落库
            if video_present:
                stored_message = ("[视频] " + message).strip()
            elif image_present:
                stored_message = ("[图片] " + message).strip()
            else:
                stored_message = message
            cur.execute(
                "INSERT INTO ai_messages (session_id, user_id, role, content, created_at) "
                "VALUES (%s, %s, 'user', %s, %s)",
                (session_id, uid, stored_message, now_ms),
            )
            user_msg_id = cur.lastrowid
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

    if image_present or video_present:
        # 本轮用户消息已写入 DB 并进入 history：把最后一条 user 的 content 换成多模态数组
        if video_present:
            threaded = build_user_video_content(message, video, image if image_present else None)
        else:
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
    if video_present:
        system_parts.append(VIDEO_PROMPT_RULE)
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
                text = checked_coach_text(stream["content"], tool_log)
                if text != stream["content"] and stream["tool_calls"]:
                    # 写操作尚未执行，暂不播报完成状态。
                    text = ""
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
                    ok_flag = bool(result.get("ok"))
                    entry = {"name": name, "summary": summary, "ok": ok_flag}
                    if not ok_flag and result.get("error"):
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
                text = checked_coach_text(stream["content"], tool_log)
                if text:
                    final_text += text
                    yield coach_sse("delta", {"text": text})
                    emitted_any = True
            now_ms2 = int(time.time() * 1000)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO ai_messages (session_id, user_id, role, content, tools, created_at) "
                    "VALUES (%s, %s, 'assistant', %s, %s, %s)",
                    (
                        session_id, uid, final_text or "（无回复）",
                        json.dumps(tool_log, ensure_ascii=False) if tool_log else None,
                        now_ms2,
                    ),
                )
                cur.execute(
                    "UPDATE ai_sessions SET updated_at = %s WHERE id = %s AND user_id = %s",
                    (now_ms2, session_id, uid),
                )
            conn.commit()
            yield coach_sse("done", {"reply": final_text, "sessionId": session_id, "tools": tool_log})
        except RuntimeError as exc:
            conn.rollback()
            if not emitted_any and (image_present or video_present):
                cleanup_failed_image_turn(
                    conn, uid, session_id, user_msg_id, title_written, title_text)
                fail_text = VIDEO_VISION_FAIL_TEXT if video_present else IMAGE_VISION_FAIL_TEXT
                yield coach_sse("error", {"message": fail_text})
            else:
                yield coach_sse("error", {"message": "对话失败：{}".format(str(exc)[:200])})
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            if not emitted_any and (image_present or video_present):
                cleanup_failed_image_turn(
                    conn, uid, session_id, user_msg_id, title_written, title_text)
                fail_text = VIDEO_VISION_FAIL_TEXT if video_present else IMAGE_VISION_FAIL_TEXT
                yield coach_sse("error", {"message": fail_text})
            else:
                yield coach_sse("error", {"message": "对话失败：{}".format(str(exc)[:200])})
        finally:
            conn.close()

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/ai/weekly")
async def api_ai_weekly(request: Request):
    """L4 周度画像；同周已生成直接返回缓存（N-3）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    week_start_ms = int(datetime.combine(week_start, datetime.min.time()).timestamp() * 1000)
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
        return ok({"report": cached["content"], "createdAt": cached["created_at"], "cached": True})
    try:
        report, created_at = await run_in_threadpool(generate_periodic_report, uid, "week")
    except RuntimeError as exc:
        return fail(502, str(exc))
    return ok({"report": report, "createdAt": created_at, "cached": False})


@app.post("/api/ai/monthly")
async def api_ai_monthly(request: Request):
    """L4 月度画像；同月已生成直接返回缓存（N-3）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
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
        return ok({"report": cached["content"], "createdAt": cached["created_at"], "cached": True})
    try:
        report, created_at = await run_in_threadpool(generate_periodic_report, uid, "month")
    except RuntimeError as exc:
        return fail(502, str(exc))
    return ok({"report": report, "createdAt": created_at, "cached": False})


@app.get("/api/ai/plan")
async def api_ai_plan_get(request: Request):
    """L2 计划获取：scope=day|week，date=YYYY-MM-DD（默认今天）。"""
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    scope = str(request.query_params.get("scope") or "day").strip().lower()
    if scope not in ("day", "week"):
        return fail(400, "scope 必须是 day 或 week")
    date_raw = str(request.query_params.get("date") or "").strip()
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
        return ok({"found": False})
    try:
        content = json.loads(row["content"])
    except (TypeError, ValueError):
        content = {"raw": str(row["content"])}
    return ok({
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


# ---------------- ④ 静态资源与 uploads ----------------
def _index_response():
    """首页响应：HTML + no-cache（替代原 Flask index_response）。"""
    html, headers = index_html()
    return SResponse(html, status_code=200, headers=headers)


@app.get("/uploads/avatars/{filename:path}")
async def avatar_file(filename: str):
    target = (UPLOAD_DIR / filename).resolve()
    try:
        target.relative_to(UPLOAD_DIR.resolve())
    except ValueError:
        return fail(404, "资源不存在")
    if not target.is_file():
        return fail(404, "资源不存在")
    return FileResponse(str(target), headers={"Cache-Control": "public, max-age=86400"})


@app.get("/")
async def static_root():
    return _index_response()


@app.get("/{path:path}")
async def static_file(path: str, request: Request):
    path = path.replace("\\", "/").strip("/")
    if path in ("", "index.html"):
        return _index_response()
    # /study、/calendar 这样的路径直接进入对应功能
    if path in FEATURE_SECTIONS:
        return RedirectResponse("/?section=" + path, status_code=302)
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
            data = full.read_bytes()
        except OSError:
            return fail(404, "资源不存在")
        # Flask generate_etag 使用 SHA1（不是 MD5），这里对齐
        etag = '"' + hashlib.sha1(data).hexdigest() + '"'
        headers = {
            "ETag": etag,
            "Cache-Control": "no-cache",
            "Content-Type": ("text/css; charset=utf-8" if suffix == ".css"
                            else "application/javascript; charset=utf-8"),
        }
        if request.headers.get("if-none-match") == etag:
            return SResponse(status_code=304, headers=headers)
        return SResponse(data, status_code=200, headers=headers)
    if suffix in (".html", ".json"):
        return FileResponse(str((ROOT / path)), headers={"Cache-Control": "no-cache, max-age=0"})
    return FileResponse(str((ROOT / path)), headers={"Cache-Control": "public, max-age=86400"})


if __name__ == "__main__":
    # 支持 python -m fastapi_app.main 直接启动（等价 uvicorn fastapi_app.main:app）
    import uvicorn

    _host = os.environ.get("HOST", "127.0.0.1")
    _reload = os.environ.get("LING_RELOAD", "").strip().lower() in ("1", "true", "yes")
    print("[ling] http://{}:{}  reload={}".format(_host, PORT, _reload), flush=True)
    uvicorn.run("fastapi_app.main:app", host=_host, port=PORT, reload=_reload, log_level="info")
