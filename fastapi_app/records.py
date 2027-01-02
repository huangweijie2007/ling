"""错题复习、阅读书架和训练日志。"""
import json
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Request

from .core.http import fail, ok, json_body
from .core.logic import connect
from .core.session import resolve
from .core.progress import version
from .core.task_store import previous_action, remember_action
from .links import Conflict, link_record, linked_records
from .growth_store import lock_user, put_record

router = APIRouter(prefix="/api/features/records")
KINDS = ("mistake", "book", "workout")
INTERVALS = (1, 3, 7, 14, 30)


def clean_record(kind, body, old=None):
    old = old or {}
    def text(key, limit, required=False):
        value = str(body.get(key) or "").strip()[:limit]
        if required and not value:
            raise ValueError("请填写必填内容")
        return value
    def number(key, upper, integer=False):
        try:
            value = float(body.get(key) or 0)
            if not 0 <= value <= upper or (integer and not value.is_integer()):
                raise ValueError()
            return int(value) if integer else value
        except (TypeError, ValueError, OverflowError):
            raise ValueError("数值超出范围")
    def day(key):
        try:
            return date.fromisoformat(str(body.get(key) or date.today())).isoformat()
        except ValueError:
            raise ValueError("日期格式不正确")
    if kind == "mistake":
        return {"title": text("title", 120, True), "question": text("question", 5000, True),
                "answer": text("answer", 5000), "note": text("note", 3000),
                "reviews": int(old.get("reviews") or 0), "due": old.get("due") or date.today().isoformat()}
    if kind == "book":
        total = number("total", 100000, True)
        read = number("read", total, True)
        if not total:
            raise ValueError("总页数必须大于零")
        return {"title": text("title", 120, True), "author": text("author", 120),
                "total": total, "read": read, "note": text("note", 3000)}
    if kind == "workout":
        mode = text("mode", 20)
        if mode not in ("strength", "cardio", "mobility", "other"):
            raise ValueError("训练类型无效")
        return {"title": text("title", 120, True), "mode": mode, "day": day("day"),
                "sets": number("sets", 1000, True), "reps": number("reps", 10000, True),
                "weight": number("weight", 2000), "minutes": number("minutes", 1440),
                "distance": number("distance", 1000), "note": text("note", 3000)}
    raise ValueError("记录类型无效")


@router.get("/{kind}")
async def list_records(kind: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if kind not in KINDS:
        return fail(404, "记录类型不存在")
    conn = connect()
    try:
        with conn.cursor() as cur:
            return ok(linked_records(cur, uid, kind))
    finally:
        conn.close()


@router.post("/{kind}/{action}")
async def edit_record(kind: str, action: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if kind not in KINDS or action not in ("save", "delete", "review"):
        return fail(404, "操作不存在")
    body = await json_body(request)
    key = str(body.get("id") or "")
    conn = connect()
    try:
        with conn.cursor() as cur:
            lock_user(cur, uid)
            op = str(body.get("operation") or "")[:40]
            if op and previous_action(cur, uid, op, "record-"+kind):
                return ok(linked_records(cur, uid, kind))
            cur.execute("SELECT payload FROM feature_records WHERE user_id=%s AND kind=%s AND id=%s FOR UPDATE",
                        (uid, kind, key))
            row = cur.fetchone()
            old = json.loads(row["payload"]) if row else None
            if old and body.get("rev") and version(old) != body["rev"]:
                return fail(409, "记录已在其他页面更新，请重新打开")
            if key and old is None:
                conn.rollback()
                return fail(404, "记录不存在")
            if action == "delete":
                if not old:
                    raise ValueError("请选择记录")
                cur.execute("DELETE FROM feature_records WHERE user_id=%s AND kind=%s AND id=%s", (uid, kind, key))
            elif action == "review":
                if kind != "mistake" or not old:
                    raise ValueError("请选择错题")
                count = int(old.get("reviews") or 0) + 1
                old.update(reviews=count, due=(date.today()+timedelta(days=INTERVALS[min(count-1, 4)])).isoformat())
                put_record(cur, uid, kind, key, old)
            else:
                payload = clean_record(kind, body, old)
                key = key or uuid.uuid4().hex
                link_record(cur,uid,kind,key,body,payload,old)
                put_record(cur, uid, kind, key, payload)
            if op:
                remember_action(cur,uid,op,"record-"+kind,{"id":key})
            conn.commit()
            return ok(linked_records(cur, uid, kind))
    except Conflict as exc:
        conn.rollback()
        return fail(409, str(exc))
    except ValueError as exc:
        conn.rollback()
        return fail(400, str(exc))
    finally:
        conn.close()
