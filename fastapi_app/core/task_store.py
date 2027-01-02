"""按任务提交，使用读取时的版本进行比较。"""
import json
import uuid
from datetime import date

from .experience import award_progress
from .logic import record_daily_progress, task_json
from .progress import version

FIELDS = ("title", "first_step", "duration_feedback", "url", "days", "minutes", "unit", "per_day",
          "day_count", "day_count_date", "done_dates", "mode", "done", "last_done_at", "created_at",
          "sort", "start_date", "end_date", "repeat_rule", "steps")


def task_version(row):
    return version(task_json(row))


def remember_action(cur, uid, key, kind, data):
    cur.execute("INSERT INTO ling_actions(user_id,action_id,kind,result) VALUES(%s,%s,%s,%s)",
                (uid, key, kind, json.dumps(data, ensure_ascii=False)))


def previous_action(cur, uid, key, kind):
    cur.execute("SELECT result FROM ling_actions WHERE user_id=%s AND action_id=%s AND kind=%s",
                (uid, key, kind))
    row = cur.fetchone()
    return json.loads(row["result"]) if row else None


def save_task(cur, uid, section, task, old=None, elapsed=0, baseline=False):
    key = task["id"]
    values = tuple(task[k] for k in FIELDS)
    if old:
        cur.execute("UPDATE tasks SET " + ",".join(k + "=%s" for k in FIELDS) +
                    " WHERE user_id=%s AND section=%s AND id=%s", values + (uid, section, key))
    else:
        cur.execute("INSERT INTO tasks (user_id,section,id," + ",".join(FIELDS) + ") VALUES (" +
                    ",".join(["%s"] * (3 + len(FIELDS))) + ")", (uid, section, key) + values)
    before = task if baseline else (old or {})
    if section == "reading" and old and (task["done"],task["days"]) != (old["done"],old["days"]):
        # 关联仍存在时以任务为准，任务删除后书架保留最近一次页数。
        cur.execute("UPDATE feature_records SET payload=JSON_SET(payload,'$.read',%s,'$.total',%s) "
                    "WHERE user_id=%s AND kind='book' AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.taskId'))=%s",
                    (task["done"],task["days"],uid,key))
    delta = int(task["done"]) - int(before.get("done") or 0)
    today = date.today()
    units = delta
    if section != "reading" and task["unit"] == "day" and task["per_day"] > 1:
        prev = before.get("day_count", 0) if str(before.get("day_count_date")) == str(today) else 0
        count = task["day_count"] if str(task["day_count_date"]) == str(today) else 0
        units = count - prev
    if units or delta or elapsed:
        actual = max(0, int(elapsed))
        cur.execute("INSERT INTO activity_log(user_id,id,section,task_id,day,units,seconds,planned,completed) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (uid, uuid.uuid4().hex, section, key, today, units, actual,
                     task["minutes"] if task["mode"] != "none" else 0, delta))
        if section == "reading":
            record_daily_progress(cur, uid, section, task, delta)
        elif delta > 0 or actual:
            minutes = max(1, round(actual / 60)) if actual else 0
            record_daily_progress(cur, uid, section, {"minutes": minutes}, 1)
    award_progress(cur, uid, section, {key: before}, [task], today)
    cur.execute("SELECT * FROM tasks WHERE user_id=%s AND id=%s", (uid, key))
    return task_version(cur.fetchone())
