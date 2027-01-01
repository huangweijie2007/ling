"""成就、金币和称号。奖励与价格由服务端结算。"""
from fastapi import APIRouter, Request

from .core.http import fail, ok, json_body
from .core.logic import connect
from .core.session import resolve
from .growth_store import lock_user, records, put_record

router = APIRouter(prefix="/api/features/rewards")
ACHIEVEMENTS = [
    ("first", "初露锋芒", "完成首个任务", "finish", 1, 15),
    ("daily7", "持之以恒", "累计达成 7 次每日目标", "daily", 7, 25),
    ("books3", "书海行者", "读完 3 本书", "book", 3, 35),
    ("finish10", "渐入佳境", "完成 10 个任务", "finish", 10, 40),
    ("daily30", "日积月累", "累计达成 30 次每日目标", "daily", 30, 80),
]
TITLES = [("explorer", "探索者", 30), ("scholar", "求知者", 60),
          ("vanguard", "凌时先锋", 100)]


def reward_state(cur, uid):
    cur.execute("SELECT kind,COALESCE(SUM(earned),0) AS n FROM task_experience "
                "WHERE user_id=%s GROUP BY kind", (uid,))
    counts = {r["kind"]: int(r["n"]) for r in cur.fetchall()}
    claims = {r["key"] for r in records(cur, uid, "claim")}
    owned = {r["key"] for r in records(cur, uid, "purchase")}
    prefs = records(cur, uid, "titlepref")
    equipped = prefs[0].get("key", "") if prefs else ""
    earned = sum(counts.get(k, 0)*v for k, v in (("finish", 3), ("daily", 2), ("book", 8)))
    earned += sum(a[5] for a in ACHIEVEMENTS if a[0] in claims)
    spent = sum(t[2] for t in TITLES if t[0] in owned)
    return {"balance": earned-spent, "equipped": equipped,
            "achievements": [{"id": a[0], "name": a[1], "description": a[2],
                              "progress": min(counts.get(a[3], 0), a[4]), "target": a[4],
                              "coins": a[5], "claimed": a[0] in claims} for a in ACHIEVEMENTS],
            "titles": [{"id": t[0], "name": t[1], "price": t[2], "owned": t[0] in owned} for t in TITLES]}


@router.get("")
async def get_rewards(request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    conn = connect()
    try:
        with conn.cursor() as cur:
            return ok(reward_state(cur, uid))
    finally:
        conn.close()


@router.post("/{action}")
async def change_reward(action: str, request: Request):
    uid, err = resolve(request)
    if err:
        return fail(401, err)
    body = await json_body(request)
    key = str(body.get("id") or "")
    conn = connect()
    try:
        with conn.cursor() as cur:
            lock_user(cur, uid)
            state = reward_state(cur, uid)
            if action == "claim":
                a = next((x for x in state["achievements"] if x["id"] == key), None)
                if not a or a["claimed"] or a["progress"] < a["target"]:
                    conn.rollback()
                    return fail(400, "成就尚未达成或已领取")
                put_record(cur, uid, "claim", "claim-" + key, {"key": key})
            elif action == "purchase":
                t = next((x for x in state["titles"] if x["id"] == key), None)
                if not t or t["owned"] or state["balance"] < t["price"]:
                    conn.rollback()
                    return fail(400, "称号已拥有或金币不足")
                put_record(cur, uid, "purchase", "purchase-" + key, {"key": key})
            elif action == "equip":
                if key and not any(t["id"] == key and t["owned"] for t in state["titles"]):
                    conn.rollback()
                    return fail(400, "请先购买称号")
                put_record(cur, uid, "titlepref", "title-pref", {"key": key})
            else:
                conn.rollback()
                return fail(404, "操作不存在")
            result = reward_state(cur, uid)
            conn.commit()
            return ok(result)
    finally:
        conn.close()
