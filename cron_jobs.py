#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""凌时 cron 任务入口（Linux 标准，JSON 行日志）。

子任务（crontab 素材见 deploy/notifications-cron.md）：
  plan   计划生成：读任务/打卡/画像（真实数据）→ deepseek-chat 生成当日/当周计划
         → 存 ai_plans（同 scope 同日期已生成则跳过）
  memory 记忆维护：收尾超期会话（生成 L3 摘要）+ L4 周度画像（本周已有则跳过，--force 强制）

通用参数：
  --user USER   只处理指定账号（用户名或数字 id）；缺省 = 全部账号
  --dry-run     只输出将要执行的动作清单，不写库、不调模型

示例：
  python3 cron_jobs.py plan --scope week --dry-run     # 周计划预演
"""
import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi_app.core import logic as server  # noqa: E402  复用连接/密钥解析/T1 工具/记忆/画像生成

# 提醒内置默认（用户在 reminder_rules 表配置后按用户配置覆盖）
DEFAULT_END_NEAR_DAYS = 3
DEFAULT_NOT_CHECKED_TIME = "21:00"
STALE_SESSION_HOURS = 48  # active 会话超过该时长未更新，由记忆维护收尾归档

REMIND_KINDS = ("task_start", "task_end_near", "task_not_checked", "plan_item")


def log(job, **fields):
    """结构化日志：JSON 行输出到 stdout，由 crontab 重定向到日志文件。"""
    print(json.dumps(
        {"ts": datetime.now().isoformat(timespec="seconds"), "job": job, **fields},
        ensure_ascii=False,
    ), flush=True)


def resolve_users(cur, user_spec):
    """--user 解析：纯数字 = 用户 id，否则 = 用户名；缺省返回全部账号。"""
    if user_spec:
        if str(user_spec).isdigit():
            cur.execute("SELECT id, username FROM users WHERE id = %s", (int(user_spec),))
        else:
            cur.execute("SELECT id, username FROM users WHERE username = %s", (str(user_spec),))
        rows = cur.fetchall()
        if not rows:
            raise SystemExit("账号不存在：{}".format(user_spec))
        return rows
    cur.execute("SELECT id, username FROM users ORDER BY id")
    return cur.fetchall()


def load_rules(cur, uid):
    """读取用户提醒规则；未配置的 kind / 参数用内置默认。"""
    cur.execute("SELECT kind, enabled, days, time_of_day FROM reminder_rules WHERE user_id = %s", (uid,))
    rules = {
        "task_start": {"enabled": 1, "days": None, "time_of_day": None},
        "task_end_near": {"enabled": 1, "days": DEFAULT_END_NEAR_DAYS, "time_of_day": None},
        "task_not_checked": {"enabled": 1, "days": None, "time_of_day": DEFAULT_NOT_CHECKED_TIME},
        "plan_item": {"enabled": 1, "days": None, "time_of_day": None},
    }
    for row in cur.fetchall():
        kind = row["kind"]
        if kind not in rules:
            continue
        base = rules[kind]
        rules[kind] = {
            "enabled": int(row["enabled"] or 0),
            "days": int(row["days"]) if row.get("days") is not None else base["days"],
            "time_of_day": (row.get("time_of_day") or "").strip() or base["time_of_day"],
        }
    return rules


# ---------- 计划生成 ----------
PLAN_PROMPT_HEADER = (
    "你是用户的自律教练。下面是用户当前的全部真实数据，只能使用这些数据，"
    "禁止编造或推测数据里没有的内容。\n"
    "请生成一份可执行的{scope}计划：只输出一个 JSON 对象，不要输出其它文字，格式："
    '{{"summary":"一句话总览","items":[{{"time":"HH:MM 或空串","text":"具体要做的事","related":"study|exercise|reading"}}]}}'
    "。items 不超过 6 条；related 必须来自用户真实任务所属板块；没有合适安排就少给条目。\n\n数据：\n"
)


def collect_plan_context(cur, uid):
    """汇总计划生成的真实数据：任务清单（含今日打卡状态）、累计数据、L2 档案、L3 摘要。"""
    result = server.tool_list_tasks(cur, uid)
    lines = ["今天是 {}（周{}）。".format(
        result["today"], "一二三四五六日"[date.today().weekday()]
    )]
    task_lines = []
    for t in result["tasks"]:
        label = t.get("sectionLabel") or server.SECTION_LABELS.get(t.get("section"), t.get("section", ""))
        if t["section"] == "reading":
            target = "{} 页".format(t["days"])
        elif t["unit"] == "times":
            target = "{} 次".format(t["days"])
        else:
            target = "{} 天".format(t["days"])
        task_lines.append("- [{}] {}：目标 {}，累计完成 {}，{}".format(
            label, t["title"], target, t["done"],
            "今日已完成" if t["doneToday"] else "今日未完成",
        ))
    lines.append("任务清单：\n" + ("\n".join(task_lines) if task_lines else "（暂无任务）"))
    stats = server.progress_stats(cur, uid)
    lines.append(
        "累计数据：学习 {} 天（连续 {}），锻炼 {} 天（连续 {}），今日阅读 {} 页".format(
            stats["studyDays"], stats["studyStreak"],
            stats["exerciseDays"], stats["exerciseStreak"], stats["readingToday"],
        )
    )
    profile, summaries = server.coach_memory(cur, uid)
    if profile:
        lines.append("用户档案：\n" + profile[:1200])
    if summaries:
        lines.append("近期会话结论：\n" + "\n".join(
            "- {}：{}".format(r["title"], r["content"]) for r in summaries
        ))
    return "\n\n".join(lines)


def job_plan(uid, scope, dry_run):
    today = date.today()
    plan_date = today - timedelta(days=today.weekday()) if scope == "week" else today
    scope_label = "当周" if scope == "week" else "当日"
    conn = server.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM ai_plans WHERE user_id = %s AND scope = %s AND plan_date = %s "
                "ORDER BY id DESC LIMIT 1",
                (uid, scope, plan_date),
            )
            existing = cur.fetchone()
            context = collect_plan_context(cur, uid)
        if existing:
            log("plan", user=uid, action="skip", reason="计划已存在",
                scope=scope, planDate=plan_date.isoformat(), dryRun=dry_run)
            return
        if dry_run:
            log("plan", user=uid, action="dry-run", scope=scope,
                planDate=plan_date.isoformat(), dataContext=context[:1500])
            return
        cfg = server.resolve_api_key(uid)
        if not cfg["key"]:
            raise RuntimeError("AI 尚未配置：服务端还没有可用的模型密钥（api_keys 表或 .env 回退）")
        prompt = PLAN_PROMPT_HEADER.format(scope=scope_label) + context
        reply = server.ai_complete(
            [{"role": "user", "content": prompt}],
            cfg=cfg, temperature=0.4, timeout=90, max_tokens=900,
        )
        data = server._extract_json(reply)
        summary = str(data.get("summary") or "").strip()[:200]
        items = data.get("items") if isinstance(data.get("items"), list) else []
        if not summary and not items:
            # 模型未按 JSON 输出：降级为纯文本总览，不丢弃结果
            summary = reply.strip()[:200]
        content = json.dumps({"summary": summary, "items": items}, ensure_ascii=False)
        now_ms = int(time.time() * 1000)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO ai_plans (user_id, scope, plan_date, content, model, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (uid, scope, plan_date, content, cfg["model"], now_ms),
            )
            plan_id = cur.lastrowid
        conn.commit()
        log("plan", user=uid, action="created", planId=plan_id, scope=scope,
            planDate=plan_date.isoformat(), items=len(items), model=cfg["model"])
    finally:
        conn.close()


# ---------- 记忆维护 ----------
def job_memory(uid, dry_run, force=False):
    conn = server.connect()
    try:
        # 摘要整理：收尾超期 active 会话（finalize_session 内部生成 L3 摘要 + L2 档案更新）
        cutoff_ms = int((time.time() - STALE_SESSION_HOURS * 3600) * 1000)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, updated_at FROM ai_sessions WHERE user_id = %s "
                "AND status = 'active' AND updated_at < %s",
                (uid, cutoff_ms),
            )
            stale = [r["id"] for r in cur.fetchall()]
        log("memory", user=uid, action="stale-sessions", count=len(stale),
            staleHours=STALE_SESSION_HOURS, dryRun=dry_run)
        if not dry_run:
            for sid in stale:
                server.finalize_session(conn, uid, sid)
                log("memory", user=uid, action="session-finalized", sessionId=sid)
        # L4 周度画像：本周一开头的画像已存在则跳过（--force 强制重新生成）
        week_start = date.today() - timedelta(days=date.today().weekday())
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM ai_memories WHERE user_id = %s AND kind = 'weekly' "
                "AND title LIKE %s LIMIT 1",
                (uid, "%{}~%".format(week_start.isoformat())),
            )
            exists = cur.fetchone()
        if exists and not force:
            log("memory", user=uid, action="weekly-skip", reason="本周画像已存在",
                weekStart=week_start.isoformat(), dryRun=dry_run)
            return
        if dry_run:
            log("memory", user=uid, action="dry-run", wouldGenerate="weekly",
                weekStart=week_start.isoformat())
            return
        report, _created_at = server.generate_weekly_report(uid)
        log("memory", user=uid, action="weekly-generated",
            weekStart=week_start.isoformat(), chars=len(report))
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="凌时 cron 任务入口")
    sub = parser.add_subparsers(dest="job", required=True)

    p_plan = sub.add_parser("plan", help="计划生成（当日/当周计划 → ai_plans）")
    p_plan.add_argument("--user", dest="user", default=None, help="用户名或数字 id；缺省=全部账号")
    p_plan.add_argument("--scope", choices=["day", "week"], default="day", help="计划范围")
    p_plan.add_argument("--dry-run", action="store_true", help="只输出数据上下文，不写库不调模型")

    p_mem = sub.add_parser("memory", help="记忆维护（收尾超期会话 + L4 周度画像）")
    p_mem.add_argument("--user", dest="user", default=None, help="用户名或数字 id；缺省=全部账号")
    p_mem.add_argument("--force", action="store_true", help="本周画像已存在也强制重新生成")
    p_mem.add_argument("--dry-run", action="store_true", help="只输出将要收尾的会话数，不写库不调模型")

    args = parser.parse_args()

    conn = server.connect()
    try:
        with conn.cursor() as cur:
            users = resolve_users(cur, getattr(args, "user", None))
    finally:
        conn.close()

    try:
        if args.job == "plan":
            for u in users:
                job_plan(u["id"], args.scope, args.dry_run)
        elif args.job == "memory":
            for u in users:
                job_memory(u["id"], args.dry_run, force=args.force)
    except RuntimeError as exc:
        log(args.job, action="error", error=str(exc))
        sys.exit(1)
    log(args.job, action="job-finished")


if __name__ == "__main__":
    main()
