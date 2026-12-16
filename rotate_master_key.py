#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KEY_ENCRYPTION_KEY 主密钥轮换：api_keys 全表逐行解密 → 新主密钥重加密回写（algo_version 留痕）。

用法：
    生成新主密钥：python3 -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"
    试运行：NEW_KEY_ENCRYPTION_KEY=<新主密钥> python3 rotate_master_key.py --dry-run
    实跑：  NEW_KEY_ENCRYPTION_KEY=<新主密钥> python3 rotate_master_key.py
            （或 --new-key-file /path/to/new.key，避免新主密钥出现在进程列表/命令历史）

实跑成功后必须：
    1. 把新主密钥写入 .env 的 KEY_ENCRYPTION_KEY（chmod 600）并重启服务；
    2. 旧主密钥即刻作废；旧数据库备份中的密文仍需旧主密钥才能解，故 .env 与数据库备份必须分开保存。

安全：明文只在内存中流转，不打印、不落盘、不写日志。
"""
import argparse
import base64
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def load_new_master(args):
    raw = ""
    if args.new_key_file:
        with open(args.new_key_file, "r", encoding="utf-8") as f:
            raw = f.read().strip()
    if not raw:
        raw = os.environ.get("NEW_KEY_ENCRYPTION_KEY", "").strip()
    if not raw:
        raise SystemExit("缺少新主密钥：请设 NEW_KEY_ENCRYPTION_KEY 环境变量，或用 --new-key-file")
    try:
        if len(base64.b64decode(raw)) != 32:
            raise ValueError
    except Exception:
        raise SystemExit("新主密钥必须是 32 字节的 base64")
    return raw


def fetch_rows(cur):
    cur.execute(
        "SELECT id, user_id, purpose, ciphertext, nonce, algo_version FROM api_keys ORDER BY id"
    )
    return cur.fetchall()


def main():
    ap = argparse.ArgumentParser(description="api_keys 主密钥轮换（全表重加密）")
    ap.add_argument("--dry-run", action="store_true", help="只逐行解密校验并统计，不写库")
    ap.add_argument("--new-key-file", default=None, help="新主密钥文件（内容为 32 字节 base64 一行）")
    args = ap.parse_args()

    from fastapi_app.core import logic as server  # noqa: E402  复用加解密函数与 DB 连接

    new_master = load_new_master(args)
    old_master = os.environ.get("KEY_ENCRYPTION_KEY", "").strip()
    if old_master and old_master == new_master:
        raise SystemExit("新主密钥与旧主密钥相同，无需轮换")

    conn = server.connect()
    try:
        with conn.cursor() as cur:
            rows = fetch_rows(cur)
    finally:
        conn.close()

    result = {
        "ok": True,
        "dry_run": bool(args.dry_run),
        "total": len(rows),
        "by_algo": {},
        "decrypt_errors": [],
        "reencrypted": 0,
        "verify_ok": False,
    }

    # 第一阶段：用旧主密钥（当前环境）逐行解密；明文只在内存，失败/为空的行跳过并记录
    plaintext_by_id = {}
    for row in rows:
        algo = row["algo_version"]
        result["by_algo"][algo] = result["by_algo"].get(algo, 0) + 1
        try:
            pt = server.decrypt_api_key(
                row["ciphertext"], row.get("nonce"), algo, row["user_id"], row["purpose"]
            )
        except Exception:  # noqa: BLE001
            result["decrypt_errors"].append({"id": row["id"], "algo": algo, "reason": "decrypt_failed"})
            continue
        if not pt:
            result["decrypt_errors"].append({"id": row["id"], "algo": algo, "reason": "empty_plaintext"})
            continue
        plaintext_by_id[row["id"]] = pt
    if result["decrypt_errors"]:
        result["ok"] = False

    if args.dry_run:
        result["verify_ok"] = not result["decrypt_errors"]
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1

    # 第二阶段：切换到新主密钥，重加密并回写（失败的行不动，保持原密文待排查）
    os.environ["KEY_ENCRYPTION_KEY"] = new_master
    now_ms = int(time.time() * 1000)
    conn = server.connect()
    try:
        with conn.cursor() as cur:
            for row_id, pt in plaintext_by_id.items():
                row = next(r for r in rows if r["id"] == row_id)
                ct, nonce, algo = server.encrypt_api_key(row["user_id"], row["purpose"], pt)
                cur.execute(
                    "UPDATE api_keys SET ciphertext=%s, nonce=%s, algo_version=%s, updated_at=%s WHERE id=%s",
                    (ct, nonce, algo, now_ms, row_id),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    result["reencrypted"] = len(plaintext_by_id)

    # 第三阶段：用新主密钥回读校验，解密结果须与第一阶段一致
    conn = server.connect()
    try:
        with conn.cursor() as cur:
            after = fetch_rows(cur)
    finally:
        conn.close()
    verify_ok = True
    for row in after:
        if row["id"] not in plaintext_by_id:
            continue
        try:
            got = server.decrypt_api_key(
                row["ciphertext"], row.get("nonce"), row["algo_version"], row["user_id"], row["purpose"]
            )
        except Exception:  # noqa: BLE001
            verify_ok = False
            break
        if got != plaintext_by_id[row["id"]]:
            verify_ok = False
            break
    result["verify_ok"] = verify_ok
    if not verify_ok:
        result["ok"] = False
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
