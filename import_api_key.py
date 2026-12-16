#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API key 初始导入（附录A · 幂等）：.env 明文 key → 加密入库（系统默认 key）→ 删除 .env 明文行。

用法：
    python3 import_api_key.py [--env /path/to/.env]

行为：
    1. 读取 .env 中的明文模型 key（变量名 DEEPSEEK_API_KEY，兼容旧变量名 AI_API_KEY）；
    2. save_api_key(None, "deepseek", key) 加密入库（user_id 为 NULL = 系统/管理员默认 key）；
       库中已有相同 key 时跳过导入（幂等，save_api_key 按版本留痕不覆盖）；
    3. 成功后从 .env 删除明文 key 行；
    4. 输出单行 JSON：{"ok":true,"imported":N,"skipped":N,"removed":["AI_API_KEY"]}。

安全：明文不打印、不写日志、不写入任何文件（.env 仅删除该行）。
前置：.env 必须已配置 KEY_ENCRYPTION_KEY（32 字节 base64 主密钥）。
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

KEY_VARS = ["DEEPSEEK_API_KEY", "AI_API_KEY"]  # 优先 DEEPSEEK_API_KEY，AI_API_KEY 为旧变量名
LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def main():
    ap = argparse.ArgumentParser(description="API key 初始导入（幂等）")
    ap.add_argument(
        "--env",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
        help=".env 路径（默认项目根 .env）",
    )
    args = ap.parse_args()

    with open(args.env, "r", encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)

    # 直接解析 .env 文件（不经 load_env，避免被外部环境变量干扰），只收集 key 明文变量
    found = {}  # name -> (行号, 值)
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = LINE_RE.match(stripped)
        if m and m.group(1) in KEY_VARS:
            found[m.group(1)] = (idx, m.group(2).strip())

    result = {"ok": True, "imported": 0, "skipped": 0, "removed": []}
    key = None
    for name in KEY_VARS:
        if name in found and found[name][1]:
            key = found[name][1]
            break
    if not key:
        result["note"] = ".env 中无明文模型 key（已导入或未设置），无需处理"
        print(json.dumps(result, ensure_ascii=False))
        return 0

    import server  # noqa: E402  复用 save/load_api_key；app.run 受 __main__ 保护，不会启动 Web 服务

    if server.load_api_key(None, "deepseek") == key:
        result["skipped"] += 1  # 幂等：库中已有相同 key
    else:
        server.save_api_key(None, "deepseek", key)
        result["imported"] += 1

    # 从 .env 删除全部明文 key 行（两个变量名都清）
    drop_idx = {found[name][0] for name in KEY_VARS if name in found}
    kept = [line for idx, line in enumerate(lines) if idx not in drop_idx]
    with open(args.env, "w", encoding="utf-8") as f:
        f.writelines(kept)
    result["removed"] = [name for name in KEY_VARS if name in found]
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
