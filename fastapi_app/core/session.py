# -*- coding: utf-8 -*-
"""会话层：与历史 Flask 版本签发的 cookie 完全兼容，不依赖 Flask。

原实现用 Flask 的 SecureCookieSessionInterface 生成签名器，参数为：
salt="cookie-session"、TaggedJSONSerializer、key_derivation="hmac"、digest_method=sha1、
secret_key=os.environ.get("SESSION_SECRET", "ridebook-dev-secret")。
这里用 itsdangerous 复刻同一套参数，因此历史 cookie 无需重新登录即可继续使用。
"""
import json
import os
from hashlib import sha1
from typing import Optional

from itsdangerous import URLSafeTimedSerializer
from starlette.responses import JSONResponse

from .logic import connect

COOKIE_NAME = "ridebook.sid"
MAX_AGE = 7 * 24 * 3600  # 与原 PERMANENT_SESSION_LIFETIME=7 天一致
_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")
_SECRET = os.environ.get("SESSION_SECRET", "ridebook-dev-secret")


class _CompactJSON:
    """等价 Flask 的 TaggedJSONSerializer：紧凑 JSON，无额外类型标记。

    会话载荷只有 int / bool / str，实测与 Flask 输出的签名字符串逐字节相同。
    """

    @staticmethod
    def dumps(obj) -> str:
        return json.dumps(obj, separators=(",", ":"))

    @staticmethod
    def loads(text):
        return json.loads(text)


_SERIALIZER = URLSafeTimedSerializer(
    _SECRET,
    salt="cookie-session",
    serializer=_CompactJSON(),
    signer_kwargs={"key_derivation": "hmac", "digest_method": sha1},
)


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
    """写会话 cookie（含 _permanent 标记，与原 Flask session.permanent=True 对等）。"""
    response.set_cookie(
        COOKIE_NAME,
        _SERIALIZER.dumps({"user_id": uid, "_permanent": True}),
        max_age=MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_SECURE,
        path="/",
    )


def clear_session(response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")
