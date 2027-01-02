"""把书架、训练记录、错题和待办显式关联到账号内的任务。"""
import time
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Request

from .core.http import fail, json_body, ok
from .core.logic import clean_task, connect, todo_json
from .core.progress import completed_dates, scheduled_on, version
from .core.session import resolve
from .core.task_store import previous_action, remember_action, save_task, task_version
from .growth_store import lock_user, put_record, records

router = APIRouter(prefix="/api/features")
SECTION = {"book": "reading", "workout": "exercise", "mistake": "study"}


class Conflict(ValueError):
    pass


def linked_records(cur, uid, kind):
    items = records(cur, uid, kind)
    cur.execute("SELECT * FROM tasks WHERE user_id=%s AND section=%s", (uid, SECTION[kind]))
    tasks = {t["id"]: t for t in cur.fetchall()}
    for item in items:
        item["rev"] = version({k:v for k,v in item.items() if k not in ("id","createdAt","updatedAt")})
        task = tasks.get(item.get("taskId"))
        if task:
            item.update(taskTitle=task["title"], taskVersion=task_version(task))
            if kind == "book":
                item.update(read=task["done"], total=task["days"])
        elif item.get("taskId"):
            item["unlinked"] = True
    return {"items": items, "tasks": [
        dict(id=t["id"], title=t["title"], done=t["done"], days=t["days"], version=task_version(t))
        for t in tasks.values()]}


def check_in(cur, uid, task, now):
    today = now.isoformat()
    if task["done"] >= task["days"]:
        raise Conflict("任务已经完成")
    result = dict(task)
    if task["unit"] == "day":
        start = task["start_date"] or date.fromtimestamp(task["created_at"]/1000)
        dates = completed_dates(task)
        rule = task["repeat_rule"] or ""
        if (today in dates or not scheduled_on(now, start, rule) or
                (task.get("end_date") or start + timedelta(days=task["days"]-1)) < now):
            raise Conflict("今天已打卡或不在计划内，可取消同步只保存训练")
        cur.execute("SELECT kind FROM task_adjustments WHERE user_id=%s AND task_id=%s AND day=%s",
                    (uid, task["id"], now))
        if cur.fetchone():
            raise Conflict("今天已有调整记录")
        if rule.startswith("weekquota:"):
            monday = now - timedelta(days=now.weekday())
            if sum((monday+timedelta(days=n)).isoformat() in dates for n in range(7)) >= int(rule[10:]):
                raise Conflict("本周已达标")
        if task["per_day"] > 1:
            old = task["day_count"] if task["day_count_date"] == now else 0
            if old >= task["per_day"]:
                raise Conflict("今天已达标")
            result.update(day_count=old+1, day_count_date=now)
            if old+1 < task["per_day"]:
                return result
        result["done_dates"] = ",".join(sorted(dates | {today}))
    result.update(done=task["done"]+1, last_done_at=int(time.time()*1000))
    return result


def link_record(cur, uid, kind, key, body, data, old):
    old = old or {}
    target = str(body.get("taskId", old.get("taskId","")) or "")
    if old.get("checked") and (target != old.get("taskId") or data.get("day") != old.get("day")):
        raise Conflict("已同步的训练不能更换任务或日期")
    if target == "create" and kind == "book":
        if data["total"] > 9999:
            raise ValueError("关联任务最多支持 9999 页")
        target = uuid.uuid4().hex
        task = clean_task(dict(id=target, title=data["title"], days=data["total"],
                               done=data["read"], mode="none", startDate=date.today().isoformat()))
        if data["read"] and not old:
            task.update(done_dates=date.today().isoformat(),last_done_at=int(time.time()*1000))
        # 接续旧书进度，不把历史页数计入今天。
        save_task(cur, uid, "reading", task, baseline=bool(old))
        data["taskId"] = target
        return
    if not target:
        return
    cur.execute("SELECT * FROM tasks WHERE user_id=%s AND id=%s AND section=%s FOR UPDATE",
                (uid,target,SECTION[kind]))
    t = cur.fetchone()
    if not t:
        raise Conflict("关联任务不存在，请重新选择")
    data["taskId"] = target
    if kind == "book":
        if any(r["id"] != key and r.get("taskId") == target for r in records(cur,uid,"book")):
            raise Conflict("该阅读任务已经关联到另一本书")
        if old.get("taskId") != target:
            data.update(read=t["done"], total=t["days"])
        elif data["read"] != t["done"] or data["total"] != t["days"]:
            if body.get("taskVersion") != task_version(t):
                raise Conflict("阅读进度已更新，请重新打开书架")
            if data["total"] != t["days"] or data["read"] < t["done"]:
                raise ValueError("已关联的书籍只能增加已读页数，总页数请在任务中修改")
            dates = completed_dates(t) | {date.today().isoformat()}
            updated = dict(t, done=data["read"], last_done_at=int(time.time()*1000),
                           done_dates=",".join(sorted(dates)))
            save_task(cur,uid,"reading",updated,t)
    if kind == "workout":
        data["checked"] = bool(old.get("checked"))
        if body.get("checkIn") and not data["checked"]:
            if data["day"] != date.today().isoformat():
                raise ValueError("仅当日训练可以同步打卡，历史训练请使用补签")
            if body.get("taskVersion") != task_version(t):
                raise Conflict("训练任务已更新，请重新打开记录")
            updated = check_in(cur,uid,t,date.today())
            save_task(cur,uid,"exercise",updated,t,round(data["minutes"]*60))
            data["checked"] = True


@router.post("/convert-todo")
async def convert_todo(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401,err)
    body = await json_body(request)
    section = body.get("section")
    if section not in SECTION.values():
        return fail(400,"请选择目标板块")
    conn = connect()
    try:
        with conn.cursor() as cur:
            lock_user(cur,uid)
            todo_id = int(body.get("id"))
            op = "convert-" + str(todo_id)
            prev = previous_action(cur,uid,op,"convert")
            if prev:
                return ok(prev)
            cur.execute("SELECT * FROM todos WHERE id=%s AND user_id=%s FOR UPDATE",(todo_id,uid))
            row = cur.fetchone()
            if not row or row["done"]:
                return fail(409,"待办已处理或不存在")
            source = todo_json(row)
            if source["updatedAt"] != body.get("updatedAt"):
                return fail(409,"待办已更新，请刷新后再试")
            start = max(source["date"] or "",date.today().isoformat())
            days = min(9999,max(1,int(body.get("days") or 1)))
            key = uuid.uuid4().hex
            rule = "weekly:" + str(date.fromisoformat(start).isoweekday()) if source["repeat"]=="weekly" else "daily"
            duration = source["duration"] if section == "study" else 0
            task = clean_task(dict(id=key, title=source["title"], days=days, startDate=start, minutes=duration,
                     firstStep=" · ".join(filter(None,[source["time"],source["location"]])), steps=source["subtasks"],
                     mode="countdown" if duration else "none", repeatRule=rule))
            if section != "reading":
                task["end_date"] = date.fromisoformat(start) + timedelta(days=(days-1)*(7 if rule.startswith("weekly") else 1))
            save_task(cur,uid,section,task)
            put_record(cur,uid,"todo_source",key,{"source":source,"taskId":key})
            stamp = int(time.time()*1000)
            cur.execute("UPDATE todos SET done=1,completed_at=%s,updated_at=%s WHERE user_id=%s AND id=%s",
                        (stamp,stamp,uid,todo_id))
            result = {"id":key,"section":section}
            remember_action(cur,uid,op,"convert",result)
        conn.commit()
        return ok(result)
    except (TypeError,ValueError,OverflowError):
        conn.rollback()
        return fail(400,"请检查待办和目标")
    finally:
        conn.close()
