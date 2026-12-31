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
    weights = {"checkin": (1, 1), "daily": (5, 2), "book": (10, 5)}
    for row in cur.fetchall():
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
        before, after = old.get("done", 0), task["done"]
        key = task["id"]
        if section == "reading":
            if before < after and after >= task["days"]:
                record_units(cur, uid, section, "book", key, 0, 1)
            continue
        daily = task.get("unit") != "times"
        quota = task.get("per_day", 1)
        if daily:
            if quota > 1:
                if not task.get("day_count_date"):
                    continue
                day = str(task["day_count_date"])
                before = old.get("day_count", 0) if str(old.get("day_count_date")) == day else 0
                after = task["day_count"]
            else:
                stamp = task.get("last_done_at")
                day = datetime.fromtimestamp(stamp / 1000).date().isoformat() if stamp else today.isoformat()
                before, after = 0, int(after > before)
            key += "/" + day
        if after > before:
            record_units(cur, uid, section, "checkin", key, before, after)
            if daily and before < quota <= after:
                record_units(cur, uid, section, "daily", key, 0, 1)
