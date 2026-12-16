# -*- coding: utf-8 -*-
"""统一 HTTP 响应：错误格式与 Flask 版一致（{"error": msg} + 状态码）。

Flask 侧 fail() 返回 jsonify({"error": msg}), status；FastAPI 侧同构，
中文不转义（等价 JSON_AS_ASCII=False）。
"""
from starlette.responses import JSONResponse


def fail(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def ok(payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status)


async def json_body(request) -> dict:
    """等价 Flask 的 request.get_json(silent=True) or {}：坏 JSON 视为空对象。"""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}
