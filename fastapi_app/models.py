# -*- coding: utf-8 -*-
"""Pydantic 请求模型（字段与 Flask 版 JSON 契约一一对应）。

说明：Flask 版用 request.get_json(silent=True) 宽容解析，业务校验在 handler 内
逐条返回中文文案；这里保留同样的宽容度（字段全部给默认值、extra="ignore"），
避免 Pydantic 严格校验产生 422 而改变既有错误格式。
"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict


class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    username: str = ""
    password: str = ""
    confirmPassword: str = ""


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    username: str = ""
    password: str = ""


# ---- 以下模型随批次迁移逐步启用（当前批次未使用，禁止提前接线） ----
class TaskItemIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str = ""
    title: str = ""
    section: Optional[str] = None
    days: int = 1
    minutes: int = 0
    unit: str = "day"
    perDay: int = 1
    mode: str = "none"
    done: int = 0
    sort: int = 0


class TasksPutIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tasks: List[TaskItemIn] = []


class CoachIn(BaseModel):
    """POST /api/ai/coach：image 为可选 data URL（jpeg/png/webp，解码后 ≤5MB）。"""
    model_config = ConfigDict(extra="ignore")
    sessionId: str = ""
    message: str = ""
    image: Optional[str] = None


class DictIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    data: Dict[str, Any] = {}
