"""按账号结算任务经验，与任务进度在同一事务内保存。"""
from datetime import datetime
from math import isqrt


def level_progress(xp):
    # 升到下一级依次需要 20、30、40……经验。前 n 级共需 5n(n+3)。
    completed = (isqrt(9 + 4 * (xp // 5)) - 3) // 2
    return {"level": completed + 1, "current": xp - 5 * completed * (completed + 3),
            "required": 20 + 10 * completed, "xp": xp}


def experience_levels(cur, uid):
    cur.execute(
        "SELECT section, kind, SUM(earned) AS units FROM task_experience "
        "WHERE user_id = %s GROUP BY section, kind", (uid,))
    totals = dict(total=0, study=0, exercise=0, reading=0)
    # 旧版 checkin 按每次点击发奖，历史记录不再计入等级。
    weights = {"finish": (1, 1), "daily": (5, 2), "book": (10, 5)}
    for row in cur.fetchall():
        if row["kind"] not in weights:
            continue
        module, overall = weights[row["kind"]]
        units = int(row["units"])
        totals[row["section"]] += module * units
        totals["total"] += overall * units
    return {key: level_progress(value) for key, value in totals.items()}


def record_units(cur, uid, section, kind, key, before, after):
    # peak 防止减一次再加一次、网络重试、跨设备重放时重复发奖。
    cur.execute(
        "INSERT INTO task_experience (user_id, section, kind, reward_key, peak, earned) "
        "VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
        "earned = earned + GREATEST(0, VALUES(peak) - GREATEST(peak, %s)), "
        "peak = GREATEST(peak, VALUES(peak))",
        (uid, section, kind, key, after, after - before, before))


def award_progress(cur, uid, section, previous, tasks, today):
    for task in tasks:
        old = previous.get(task["id"], {})
        before, after = int(old.get("done") or 0), int(task["done"] or 0)
        key = task["id"]
        if after <= before:
            continue
        if section == "reading":
            if after >= task["days"]:
                record_units(cur, uid, section, "book", key, 0, 1)
            continue
        daily = task.get("unit") != "times"
        if daily:
            # done 只在当天配额达标时增加，单次点击不结算经验。
            stamp = task.get("last_done_at")
            day = str(task.get("day_count_date") or "") if int(task.get("per_day") or 1) > 1 else ""
            if not day:
                day = datetime.fromtimestamp(stamp / 1000).date().isoformat() if stamp else today.isoformat()
            record_units(cur, uid, section, "daily", key + "/" + day, 0, 1)
        if after >= task["days"]:
            record_units(cur, uid, section, "finish", key, 0, 1)
