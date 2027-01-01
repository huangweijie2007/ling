"""账号成长功能与可移植的任务数据备份。"""
import json
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Request

from .core.http import fail, ok
from .core.logic import connect, progress_stats
from .core.session import resolve

router = APIRouter(prefix="/api/features")
BACKUP_TABLES = ("tasks", "todos", "quit_habits", "quit_failures", "daily_progress",
                 "task_experience", "task_adjustments", "feature_records")


def init_features():
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS feature_records ("
                "user_id INT UNSIGNED NOT NULL, id VARCHAR(40) NOT NULL, kind VARCHAR(24) NOT NULL, "
                "payload TEXT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
                "PRIMARY KEY(user_id,id), INDEX idx_feature_kind(user_id,kind), "
                "FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci")
        conn.commit()
    finally:
        conn.close()


@router.get("/overview")
async def overview(request: Request, year: int = date.today().year):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    if not 1970 <= year <= 9998:
        return fail(400, "年份无效")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT day, section, minutes, pages FROM daily_progress "
                        "WHERE user_id=%s AND day >= %s AND day < %s ORDER BY day",
                        (uid, date(year, 1, 1), date(year + 1, 1, 1)))
            rows = cur.fetchall()
            cur.execute("SELECT a.day,t.section,a.minutes FROM task_adjustments a JOIN tasks t "
                        "ON t.id COLLATE utf8mb4_unicode_ci=a.task_id COLLATE utf8mb4_unicode_ci "
                        "AND t.user_id=a.user_id WHERE a.user_id=%s AND a.kind='makeup' "
                        "AND a.day >= %s AND a.day < %s", (uid, date(year, 1, 1), date(year + 1, 1, 1)))
            rows += [dict(r, pages=0) for r in cur.fetchall()]
            stats = progress_stats(cur, uid)
            days = {}
            for row in rows:
                key = row["day"].isoformat()
                day = days.setdefault(key, {"study": 0, "exercise": 0, "reading": 0, "minutes": 0, "pages": 0})
                day[row["section"]] += 1
                day["minutes"] += int(row["minutes"] or 0)
                day["pages"] += int(row["pages"] or 0)
            return ok({"year": year, "days": days, "stats": stats})
    finally:
        conn.close()


@router.get("/backup")
async def backup(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    conn = connect()
    try:
        with conn.cursor() as cur:
            # 与写任务使用同一账号锁，得到一致快照。
            cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,))
            tables = {}
            for table in BACKUP_TABLES:
                cur.execute("SELECT * FROM `" + table + "` WHERE user_id=%s", (uid,))
                tables[table] = cur.fetchall()
            data = json.loads(json.dumps(tables, default=str, ensure_ascii=False))
            conn.commit()
            return ok({"format": "ling-backup-1", "created": datetime.now().isoformat(), "tables": data})
    finally:
        conn.close()


@router.post("/restore")
async def restore(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    try:
        body = await request.json()
        tables = body["tables"]
        if body.get("format") != "ling-backup-1" or set(tables) != set(BACKUP_TABLES):
            raise ValueError()
        if any(not isinstance(rows, list) or len(rows) > 50000 for rows in tables.values()):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        return fail(400, "备份格式不正确")
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,))
            columns = {}
            for table in BACKUP_TABLES:
                cur.execute("SHOW COLUMNS FROM `" + table + "`")
                columns[table] = [r["Field"] for r in cur.fetchall()]
                for row in tables[table]:
                    if not isinstance(row, dict) or set(row) != set(columns[table]):
                        raise ValueError()
            for table in BACKUP_TABLES:
                cur.execute("DELETE FROM `" + table + "` WHERE user_id=%s", (uid,))
            for table in BACKUP_TABLES:
                cols = columns[table]
                sql = ("INSERT INTO `" + table + "` (" + ",".join("`" + c + "`" for c in cols)
                       + ") VALUES (" + ",".join(["%s"] * len(cols)) + ")")
                values = [tuple(uid if c == "user_id" else row[c] for c in cols) for row in tables[table]]
                if values:
                    cur.executemany(sql, values)
            conn.commit()
    except (ValueError, TypeError, Exception) as exc:
        conn.rollback()
        return fail(400, "恢复失败，备份字段或记录冲突，原数据未更改")
    finally:
        conn.close()
    return ok({"ok": True})
