# -*- coding: utf-8 -*-
"""统一 HTTP 响应：错误格式与 Flask 版一致（{"error": msg} + 状态码）。

Flask 3 已移除 JSON_AS_ASCII 配置，jsonify 实际输出 \\uXXXX 转义；
这里用 ensure_ascii=True 对齐，保证两个入口响应体逐字节相同（前端解析后无差别）。
"""
import json

from starlette.responses import Response


def _json(payload, status: int):
    # 与 Flask jsonify 完全对齐：键排序、紧凑分隔符、末尾换行
    return Response(
        json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n",
        status_code=status,
        media_type="application/json",
    )


def fail(status: int, message: str) -> Response:
    return _json({"error": message}, status)


def ok(payload: dict, status: int = 200) -> Response:
    return _json(payload, status)


async def json_body(request) -> dict:
    """等价 Flask 的 request.get_json(silent=True) or {}：坏 JSON 视为空对象。"""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}
