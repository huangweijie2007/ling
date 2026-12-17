#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""凌时 · K2 知识库离线构建（只创建，不自动执行）。

读取 knowledge/ 下的 .md/.txt → 分块 → 公有 embedding → 写 kb_chunks。
同一 source 重跑会先删旧片段再写入（幂等）。

示例：
  python scripts/build_kb.py --dry-run          # 只看将处理哪些文件、多少片段
  python scripts/build_kb.py                    # 正式入库（shared 共享库）
  python scripts/build_kb.py --scope u:187      # 写入指定账号私有库（预留）
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi_app.core import kb  # noqa: E402
from fastapi_app.core import logic as server  # noqa: E402


def log(**fields):
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **fields}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description="凌时知识库离线构建")
    parser.add_argument("--dir", default=None, help="知识库目录，默认 knowledge/")
    parser.add_argument("--scope", default="shared", help="写入范围：shared（默认）或 u:<用户id>")
    parser.add_argument("--dry-run", action="store_true", help="只输出分块统计，不写库、不调 embedding")
    parser.add_argument("--purge", action="store_true", help="只删除该 scope 下已有片段，不入库")
    args = parser.parse_args()

    scope = args.scope.strip() or "shared"
    docs = kb.read_documents(args.dir)
    if not docs:
        log(action="empty", dir=str(args.dir or kb.KNOWLEDGE_DIR), scope=scope)
        return 1

    plan = []
    for name, text in docs:
        chunks = kb.chunk_text(text)
        plan.append({"source": name, "chars": len(text), "chunks": chunks})
    total = sum(len(p["chunks"]) for p in plan)

    log(action="plan", scope=scope, dir=str(args.dir or kb.KNOWLEDGE_DIR),
        files=len(plan), chunks=total, model=kb.EMBED_MODEL, dim=kb.EMBED_DIM,
        detail=[{"source": p["source"], "chars": p["chars"], "chunks": len(p["chunks"])} for p in plan])

    if args.dry_run:
        log(action="dry-run", scope=scope, wouldWrite=total)
        return 0

    conn = server.connect()
    try:
        if args.purge:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM kb_chunks WHERE scope = %s", (scope,))
                removed = cur.rowcount
            conn.commit()
            log(action="purged", scope=scope, removed=removed)
            return 0

        if not kb.embed_configured():
            log(action="error", reason="没有可用的 embedding 密钥")
            return 2

        now_ms = int(time.time() * 1000)
        written = 0
        for item in plan:
            chunks = item["chunks"]
            if not chunks:
                log(action="skip", source=item["source"], reason="无有效片段")
                continue
            vectors = kb.embed_texts(chunks)
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM kb_chunks WHERE scope = %s AND source = %s",
                    (scope, item["source"]),
                )
                cur.executemany(
                    "INSERT INTO kb_chunks (scope, source, chunk_index, content, embedding, dim, model, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (scope, item["source"], idx, chunk,
                         kb.serialize_vector(vec), len(vec), kb.EMBED_MODEL, now_ms)
                        for idx, (chunk, vec) in enumerate(zip(chunks, vectors))
                    ],
                )
            conn.commit()
            written += len(chunks)
            log(action="ingested", source=item["source"], chunks=len(chunks))
        log(action="done", scope=scope, written=written, model=kb.EMBED_MODEL)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
