"""今天视图只读取已有记录。模板导入和普通任务共享同一写入流程。"""
from datetime import date, timedelta

from fastapi import APIRouter, Request

from .core.http import fail, ok, json_body
from .core.logic import connect
from .core.progress import activity_days, activity_rows
from .core.session import resolve
from .growth_store import lock_user, records, put_record

router = APIRouter(prefix="/api/features")
DEFAULT_NAV = "today,study,exercise,reading,todo,quit,hub,assistant"


def register_workspace(cur, uid):
    cur.execute("INSERT INTO user_settings(user_id,nav_order) VALUES(%s,%s)", (uid, DEFAULT_NAV))
    put_record(cur, uid, "today", "today", {"welcome": True})


@router.get("/today")
async def today_view(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    now = date.today()
    monday = now - timedelta(days=now.weekday())
    conn = connect()
    try:
        with conn.cursor() as cur:
            prefs = (records(cur, uid, "today") or [{}])[0]
            due = [dict(id=m["id"], title=m.get("title", ""), due=m["due"])
                   for m in records(cur, uid, "mistake") if str(m.get("due") or "9999") <= now.isoformat()]
            days = activity_days(activity_rows(cur, uid, monday, monday + timedelta(days=7)))
            return ok({"prefs": prefs, "due": sorted(due, key=lambda m: m["due"]),
                       "week": [dict(day=d.isoformat(), **days.get(d.isoformat(), {}))
                                for d in (monday + timedelta(days=i) for i in range(7))]})
    finally:
        conn.close()


@router.post("/today")
async def today_preferences(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
    conn = connect()
    try:
        with conn.cursor() as cur:
            lock_user(cur, uid)
            data = (records(cur, uid, "today") or [{}])[0]
            updated = {k: body.get(k, data.get(k)) is True for k in ("welcome", "hideDone")}
            pin = str(body.get("pin", data.get("pin") or ""))
            updated["pin"] = pin[:64]
            put_record(cur, uid, "today", "today", updated)
        conn.commit()
        return ok(updated)
    finally:
        conn.close()
