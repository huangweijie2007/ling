# -*- coding: utf-8 -*-
"""会话兼容层：复用 Flask 的签名序列化器，保证两个入口读写同一份 cookie。

Flask 侧配置：SESSION_COOKIE_NAME="ridebook.sid"、HttpOnly、SameSite=Lax、
PERMANENT_SESSION_LIFETIME=7 天，session.permanent=True。
这里用 SecureCookieSessionInterface 的 serializer，签名/盐/摘要与 Flask 完全一致，
因此迁移期前端无感：Flask 写的 cookie，FastAPI 能解；反之亦然。
"""
from typing import Optional

from flask.sessions import SecureCookieSessionInterface
from starlette.responses import JSONResponse

from server import connect
from server import app as flask_app

COOKIE_NAME = flask_app.config.get("SESSION_COOKIE_NAME", "ridebook.sid")
MAX_AGE = int(flask_app.config["PERMANENT_SESSION_LIFETIME"].total_seconds())
_SERIALIZER = SecureCookieSessionInterface().get_signing_serializer(flask_app)


def read_uid(request) -> Optional[int]:
    """从 cookie 解析 user_id（签名失效/过期返回 None）。"""
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return None
    try:
        data = _SERIALIZER.loads(raw, max_age=MAX_AGE)
    except Exception:  # noqa: BLE001  BadSignature / SignatureExpired
        return None
    if not isinstance(data, dict):
        return None
    uid = data.get("user_id")
    if isinstance(uid, int):
        return uid
    if isinstance(uid, str) and uid.isdigit():
        return int(uid)
    return None


def current_uid(request) -> Optional[int]:
    """等价 require_user() 的用户解析：账号已被删除时视为未登录。"""
    uid = read_uid(request)
    if not uid:
        return None
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (uid,))
            found = cur.fetchone()
    finally:
        conn.close()
    return uid if found else None


def resolve(request):
    """等价 require_user() 的 (uid, err) 语义：区分「未登录」与「账号不存在」。"""
    uid = read_uid(request)
    if not uid:
        return None, "请先登录"
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (uid,))
            found = cur.fetchone()
    finally:
        conn.close()
    if not found:
        return None, "账号不存在"
    return uid, None


def unauthorized(message: str = "请先登录") -> JSONResponse:
    return JSONResponse({"error": message}, status_code=401)


def set_session(response, uid: int) -> None:
    """写会话 cookie（含 _permanent 标记，与 Flask session.permanent=True 对等）。"""
    response.set_cookie(
        COOKIE_NAME,
        _SERIALIZER.dumps({"user_id": uid, "_permanent": True}),
        max_age=MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=bool(flask_app.config.get("SESSION_COOKIE_SECURE")),
        path="/",
    )


def clear_session(response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")
