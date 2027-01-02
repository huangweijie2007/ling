"""逐日计划与记录。统计、排期与教练共享同一组规则。"""
import hashlib
import json
from datetime import date, datetime, timedelta


def version(task):
    return hashlib.sha256(json.dumps(task, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()[:24]


def completed_dates(t):
    days = set(filter(None, str(t.get("done_dates") or "").split(",")))
    if not days and t.get("last_done_at") and t.get("done"):
        days.add(datetime.fromtimestamp(t["last_done_at"] / 1000).date().isoformat())
    return days


def scheduled_on(day, start, rule):
    if not start or day < start:
        return False
    if rule == "weekdays":
        return day.isoweekday() <= 5
    if str(rule).startswith("weekly:"):
        return str(day.isoweekday()) in rule[7:].split(",")
    if str(rule).startswith("every:"):
        try:
            return (day - start).days % int(rule[6:]) == 0
        except (ValueError, ZeroDivisionError):
            return False
    return True


def planned_dates(task, lo, hi, leave=()):
    """每周任选 N 天只分配 N 个名额，优先采用已经打卡的日期。"""
    start = task.get("start_date") or lo
    first, last = max(lo, start), min(hi, task.get("end_date") or hi)
    rule = task.get("repeat_rule") or ""
    done = completed_dates(task)
    by_week = {}
    for i in range((last - first).days + 1):
        d = first + timedelta(days=i)
        if d in leave or not scheduled_on(d, start, rule):
            continue
        if not rule.startswith("weekquota:"):
            yield d
        else:
            by_week.setdefault(d - timedelta(days=d.weekday()), []).append(d)
    for week, choices in by_week.items():
        quota = int(rule[10:])
        outside = sum((week + timedelta(days=i)).isoformat() in done and
                      week + timedelta(days=i) not in choices for i in range(7))
        complete = [d for d in choices if d.isoformat() in done]
        pending = [d for d in choices if d.isoformat() not in done]
        remaining = max(0, quota - outside - len(complete))
        yield from sorted(complete + (pending[-remaining:] if remaining else []))


def activity_days(rows):
    days = {}
    for row in rows:
        key = row["day"].isoformat()
        day = days.setdefault(key, {"study": 0, "exercise": 0, "reading": 0, "minutes": 0, "pages": 0,
                                    "exerciseMinutes": 0})
        section = row["section"]
        day[section] = 1
        if section == "study":
            day["minutes"] += int(row.get("minutes") or 0)
        elif section == "exercise":
            day["exerciseMinutes"] += int(row.get("minutes") or 0)
        day["pages"] += int(row.get("pages") or 0)
    return days


def activity_rows(cur, uid, start, end):
    cur.execute("SELECT day,section,minutes,pages FROM daily_progress WHERE user_id=%s "
                "AND day>=%s AND day<%s ORDER BY day", (uid, start, end))
    rows = list(cur.fetchall())
    cur.execute("SELECT a.day,t.section,a.minutes FROM task_adjustments a JOIN tasks t "
                "ON t.id COLLATE utf8mb4_unicode_ci=a.task_id COLLATE utf8mb4_unicode_ci "
                "AND t.user_id=a.user_id WHERE a.user_id=%s AND "
                "(a.kind='makeup' OR (a.kind='partial' AND a.minutes>0)) "
                "AND a.day>=%s AND a.day<%s", (uid, start, end))
    rows += [dict(r, pages=0) for r in cur.fetchall()]
    cur.execute("SELECT JSON_UNQUOTE(JSON_EXTRACT(payload,'$.day')) AS d,"
                "JSON_EXTRACT(payload,'$.minutes') AS minutes FROM feature_records "
                "WHERE user_id=%s AND kind='workout' AND "
                "COALESCE(JSON_UNQUOTE(JSON_EXTRACT(payload,'$.checked')),'false') <> 'true' "
                "AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.day'))>=%s "
                "AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.day'))<%s", (uid,str(start),str(end)))
    for entry in cur.fetchall():
        try:
            rows.append(dict(section="exercise",day=date.fromisoformat(entry["d"]),
                             minutes=round(float(entry["minutes"] or 0)), pages=0))
        except (KeyError,TypeError,ValueError,OverflowError):
            continue
    return rows
