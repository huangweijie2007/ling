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
from pathlib import Path
from typing import Optional

import pymysql
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError

from server import (
    AVATAR_TYPES,
    MAX_AVATAR_BYTES,
    PASSWORD_MAX_LEN,
    PASSWORD_MIN_LEN,
    REGISTER_MODE,
    UPLOAD_DIR,
    USERNAME_RE,
    app as flask_app,
    check_password_hash,
    connect,
    hash_password,
    public_user,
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
