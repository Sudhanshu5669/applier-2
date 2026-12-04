"""SQLite + NumPy store with in-process BM25. Fine for one person's few thousand chunks."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter

import numpy as np

from ..config import P
from . import Store, rrf

TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.]*")
STOP = set("a an and are as at be by for from has have in is it of on or that the this to with we you your our "
           "will can using use used work working experience strong knowledge ability".split())


def tokens(text: str) -> list[str]:
    return [t.rstrip(".") for t in TOKEN.findall(text.lower()) if t not in STOP and len(t) > 1]


class _NS:
    def __init__(self, rows):
        self.ids = [r[0] for r in rows]
        self.meta = [json.loads(r[2]) | {"id": r[0], "text": r[1]} for r in rows]
        self.mat = np.vstack([np.frombuffer(r[3], dtype=np.float32) for r in rows]) if rows else np.zeros((0, 1), np.float32)
        self.docs = [Counter(tokens(r[1])) for r in rows]
        self.len = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 1.0
        df: Counter = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def bm25(self, q: list[str], k1: float = 1.2, b: float = 0.75) -> np.ndarray:
        s = np.zeros(len(self.docs), dtype=np.float32)
        for i, d in enumerate(self.docs):
            for t in q:
                f = d.get(t)
                if f:
                    s[i] += self.idf[t] * f * (k1 + 1) / (f + k1 * (1 - b + b * self.len[i] / self.avg))
        return s


class LocalStore(Store):
    def __init__(self):
        P.index.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(P.index / "store.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS chunks (ns TEXT, id TEXT, text TEXT, meta TEXT, vec BLOB, "
                        "PRIMARY KEY (ns, id))")
        self._cache: dict[str, _NS] = {}

    def replace(self, ns, chunks, vecs):
        self.db.execute("DELETE FROM chunks WHERE ns = ?", (ns,))
        self.db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?)", [
            (ns, c["id"], c["text"], json.dumps({k: v for k, v in c.items() if k not in ("id", "text")}),
             np.asarray(v, dtype=np.float32).tobytes()) for c, v in zip(chunks, vecs)])
        self.db.commit()
        self._cache.pop(ns, None)
        self._forget(ns)

    def _rows(self, ns):
        n = self._ns(ns)
        return [(i, m["text"], m) for i, m in zip(n.ids, n.meta)]

    def _ns(self, ns) -> _NS:
        if ns not in self._cache:
            rows = self.db.execute("SELECT id, text, meta, vec FROM chunks WHERE ns = ?", (ns,)).fetchall()
            self._cache[ns] = _NS(rows)
        return self._cache[ns]

    def count(self, ns):
        return self.db.execute("SELECT COUNT(*) FROM chunks WHERE ns = ?", (ns,)).fetchone()[0]

    def search(self, ns, text, vec, k=10, kinds=None):
        n = self._ns(ns)
        if not n.ids:
            return []
        dense = n.mat @ np.asarray(vec, dtype=np.float32)
        allowed = np.ones(len(n.ids), dtype=bool)
        if kinds:
            allowed = np.array([m.get("kind") in kinds for m in n.meta])
        d_rank = [n.ids[i] for i in np.argsort(-dense) if allowed[i]][:50]
        if self.lexical == "bm25f":
            l_rank = self._bm25f_rank(ns, text, kinds)
        else:
            lexical = n.bm25(tokens(text))
            l_rank = [n.ids[i] for i in np.argsort(-lexical) if allowed[i] and lexical[i] > 0][:50]
        fused = rrf(d_rank, l_rank)
        pos = {cid: i for i, cid in enumerate(n.ids)}
        lex_pos = {cid: r for r, cid in enumerate(l_rank)}
        top = sorted(fused, key=lambda c: -fused[c])[:k]
        return [n.meta[pos[c]] | {"dense": float(dense[pos[c]]), "rrf": fused[c], "lex_rank": lex_pos.get(c)} for c in top]
