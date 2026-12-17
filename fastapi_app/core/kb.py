# -*- coding: utf-8 -*-
"""凌时 · K2 本地知识库底层。

职责：本地 Markdown 读取与分块、调用公有 embedding 通道、余弦相似度检索。
- 向量以 JSON 数组文本存 kb_chunks.embedding（1024 维），不依赖任何向量库；
- key 只在内存使用，不落盘、不写日志、不出现在接口响应；
- scope=shared 为全站共享知识库，u:<id> 为账号私有（预留）。
"""
import json
import math
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = ROOT / "knowledge"

EMBED_MODEL = os.environ.get("KB_EMBED_MODEL", "text-embedding-v4").strip() or "text-embedding-v4"
EMBED_DIM = int(os.environ.get("KB_EMBED_DIM", "1024") or 1024)
CHUNK_MAX_CHARS = int(os.environ.get("KB_CHUNK_MAX_CHARS", "700") or 700)
CHUNK_OVERLAP = int(os.environ.get("KB_CHUNK_OVERLAP", "90") or 90)
DEFAULT_TOP_K = 4
MIN_SCORE = 0.15
_BATCH = 10  # DashScope embeddings 单请求最多 10 条


def _embed_config():
    """公有 embedding 配置：系统级 key + 服务端 .env 的 base（不读用户自定义）。"""
    from .logic import resolve_api_key

    cfg = resolve_api_key(None)
    base = (os.environ.get("KB_EMBED_BASE_URL", "").strip() or cfg["base"]).rstrip("/")
    return {"base": base, "key": cfg["key"], "model": EMBED_MODEL, "source": cfg["source"]}


def embed_configured():
    return bool(_embed_config()["key"])


def embed_texts(texts, timeout=60):
    """批量取向量。失败抛 RuntimeError（文案不含 key）。"""
    texts = [str(t or "") for t in texts]
    if not texts:
        return []
    cfg = _embed_config()
    if not cfg["key"]:
        raise RuntimeError("知识库尚未配置：服务端没有可用的 embedding 密钥")
    url = cfg["base"] + "/embeddings"
    vectors = []
    for i in range(0, len(texts), _BATCH):
        part = texts[i:i + _BATCH]
        payload = json.dumps({
            "model": cfg["model"],
            "input": part,
            "dimensions": EMBED_DIM,
            "encoding_format": "float",
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload,
            headers={"Authorization": "Bearer " + cfg["key"], "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError("embedding 调用失败：HTTP {}".format(exc.code))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("embedding 调用失败：{}".format(str(exc)[:120]))
        rows = data.get("data") or []
        if len(rows) != len(part):
            raise RuntimeError("embedding 返回条数不匹配")
        for row in rows:
            vectors.append(row.get("embedding") or [])
    return vectors


def chunk_text(text, max_chars=CHUNK_MAX_CHARS, overlap=CHUNK_OVERLAP):
    """按空行分段聚合成块；超长段落按 max_chars 硬切（步长 max_chars-overlap 保留重叠）。"""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces = []
    for p in paras:
        if len(p) <= max_chars:
            pieces.append(p)
        else:
            step = max(1, max_chars - overlap)
            for i in range(0, len(p), step):
                pieces.append(p[i:i + max_chars])
    chunks, buf = [], ""
    for p in pieces:
        if not buf:
            buf = p
        elif len(buf) + 2 + len(p) <= max_chars:
            buf = buf + "\n\n" + p
        else:
            chunks.append(buf)
            buf = p
    if buf:
        chunks.append(buf)
    return [c for c in chunks if len(c) >= 30]


def read_documents(directory=None):
    """读取目录下全部 .md / .txt，返回 [(文件名, 文本)]，按文件名排序。"""
    base = Path(directory) if directory else KNOWLEDGE_DIR
    if not base.exists():
        return []
    docs = []
    for path in sorted(base.iterdir()):
        if path.suffix.lower() not in (".md", ".txt") or not path.is_file():
            continue
        try:
            docs.append((path.name, path.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001  单个文件损坏不影响整体
            continue
    return docs


def serialize_vector(vec):
    return json.dumps([round(float(v), 6) for v in vec], separators=(",", ":"))


def deserialize_vector(text):
    try:
        return json.loads(text or "[]")
    except Exception:  # noqa: BLE001
        return []


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def scopes_for(uid=None):
    """检索范围：共享库 + （可选）该账号私有库。"""
    scopes = ["shared"]
    if uid is not None:
        scopes.append("u:{}".format(int(uid)))
    return scopes


def count_chunks(cur, scopes=None):
    scopes = scopes or ["shared"]
    marks = ",".join(["%s"] * len(scopes))
    cur.execute("SELECT COUNT(*) AS n FROM kb_chunks WHERE scope IN ({})".format(marks), tuple(scopes))
    return int((cur.fetchone() or {}).get("n") or 0)


def search(cur, query, uid=None, top_k=DEFAULT_TOP_K, min_score=MIN_SCORE):
    """向量检索：返回 [{source, chunkIndex, content, score, model}]。

    库为空或未配置 embedding 时返回空列表（不抛错，不阻塞对话）。
    """
    query = str(query or "").strip()
    if not query:
        return []
    scopes = scopes_for(uid)
    if count_chunks(cur, scopes) <= 0:
        return []
    try:
        qvec = embed_texts([query])[0]
    except RuntimeError:
        return []
    marks = ",".join(["%s"] * len(scopes))
    cur.execute(
        "SELECT source, chunk_index, content, embedding, model FROM kb_chunks WHERE scope IN ({})".format(marks),
        tuple(scopes),
    )
    hits = []
    for row in cur.fetchall():
        score = cosine(qvec, deserialize_vector(row.get("embedding")))
        if score >= min_score:
            hits.append({
                "source": row.get("source"),
                "chunkIndex": row.get("chunk_index"),
                "content": row.get("content"),
                "score": round(score, 4),
                "model": row.get("model"),
            })
    hits.sort(key=lambda h: h["score"], reverse=True)
    return hits[:max(1, min(int(top_k or DEFAULT_TOP_K), 8))]
