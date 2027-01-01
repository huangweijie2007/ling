"""成长记录的账号隔离存取。写操作使用账号行锁串行化。"""
import json


def lock_user(cur, uid):
    cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,))


def records(cur, uid, kind):
    cur.execute("SELECT id,payload,created_at,updated_at FROM feature_records "
                "WHERE user_id=%s AND kind=%s ORDER BY created_at DESC,id", (uid, kind))
    return [dict(json.loads(r["payload"]), id=r["id"], createdAt=str(r["created_at"]),
                 updatedAt=str(r["updated_at"])) for r in cur.fetchall()]


def put_record(cur, uid, kind, key, payload):
    cur.execute("INSERT INTO feature_records(user_id,id,kind,payload) VALUES(%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE payload=IF(kind=VALUES(kind),VALUES(payload),payload)",
                (uid, key, kind, json.dumps(payload, ensure_ascii=False)))
