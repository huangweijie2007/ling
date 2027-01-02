"""核心写接口的请求结构。业务规则与中文错误信息仍由各处理函数负责。"""
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, field_validator


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class LoginIn(RequestBody):
    username: str = ""
    password: str = Field(default="", repr=False)


class RegisterIn(LoginIn):
    confirmPassword: str = Field(default="", repr=False)


class SubtaskIn(RequestBody):
    id: Optional[str] = None
    text: str = ""
    done: StrictBool | StrictInt = False

    @field_validator("done")
    @classmethod
    def binary_state(cls, value: bool | int) -> bool:
        if value not in (0, 1):
            raise ValueError("子任务状态无效")
        return bool(value)


class TaskItemIn(RequestBody):
    id: Optional[str] = None
    title: str
    firstStep: Optional[str] = None
    url: Optional[str] = None
    days: Optional[int] = None
    minutes: Optional[int] = None
    unit: Optional[str] = None
    perDay: Optional[int] = None
    dayCount: Optional[int] = None
    dayCountDate: Optional[str] = None
    mode: Optional[str] = None
    done: Optional[int] = None
    lastDoneAt: Optional[int] = None
    createdAt: Optional[int] = None
    sort: Optional[int] = None
    startDate: Optional[str] = None
    endDate: Optional[str] = None
    doneDates: Optional[list[str]] = None
    repeatRule: Optional[str] = None
    steps: Optional[list[SubtaskIn]] = None
    durationFeedback: Optional[dict] = None
    elapsedSeconds: int = Field(default=0, ge=0, le=86400)

    @field_validator("title")
    @classmethod
    def nonempty_title(cls, value: str) -> str:
        # 整板覆盖写入时，跳过空标题会导致该条任务被删除。
        if not value.strip():
            raise ValueError("任务标题不能为空")
        return value


class TasksPutIn(RequestBody):
    tasks: list[TaskItemIn] = Field(max_length=500)
    versions: dict[str, str] = Field(default_factory=dict, max_length=500)
    removed: list[str] = Field(default_factory=list, max_length=500)
    operation: Optional[str] = Field(default=None, max_length=40)


class CoachIn(RequestBody):
    sessionId: Optional[str] = None
    message: Optional[str] = None
    image: Optional[str] = Field(default=None, repr=False)
    video: Optional[str] = Field(default=None, repr=False)


class TodoUpdateIn(RequestBody):
    title: Optional[str] = None
    date: Optional[str] = None
    time: Optional[str] = None
    duration: StrictInt | str | StrictFloat = 0
    repeat: str = "none"
    priority: str = "none"
    category: str = "yellow"
    location: Optional[str] = None
    subtasks: Optional[list[SubtaskIn]] = None
    done: StrictBool | StrictInt = False


class TodoCreateIn(TodoUpdateIn):
    title: str
