"""Postgres + pgvector. `docker compose up -d postgres` starts one on port 5433."""

from __future__ import annotations

import json
import re

import numpy as np

from . import Store, rrf


def _vec(v) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in np.asarray(v, dtype=np.float32)) + "]"


class PgStore(Store):
    def __init__(self, dsn: str):
        import psycopg
        self.conn = psycopg.connect(dsn, autocommit=True)
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        self._dims: dict[str, int] = {}

    def _table(self, ns: str) -> str:
        return f"applier2_{ns}"

    def _ensure(self, ns: str, dim: int) -> None:
        t = self._table(ns)
        self.conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {t} (
                id TEXT PRIMARY KEY, text TEXT NOT NULL, meta JSONB NOT NULL, kind TEXT,
                embedding vector({dim}) NOT NULL,
                tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED)""")
        self.conn.execute(f"CREATE INDEX IF NOT EXISTS {t}_hnsw ON {t} USING hnsw (embedding vector_cosine_ops)")
        self.conn.execute(f"CREATE INDEX IF NOT EXISTS {t}_tsv ON {t} USING gin (tsv)")

    def replace(self, ns, chunks, vecs):
        if not chunks:
            return
        dim = int(np.asarray(vecs).shape[1])
        t = self._table(ns)
        self.conn.execute(f"DROP TABLE IF EXISTS {t}")
        self._ensure(ns, dim)
        with self.conn.cursor() as cur:
            cur.executemany(f"INSERT INTO {t} (id, text, meta, kind, embedding) VALUES (%s, %s, %s, %s, %s::vector)", [
                (c["id"], c["text"], json.dumps({k: v for k, v in c.items() if k not in ("id", "text")}),
                 c.get("kind"), _vec(v)) for c, v in zip(chunks, vecs)])
        self._forget(ns)

    def _rows(self, ns):
        return [(r[0], r[1], r[2] if isinstance(r[2], dict) else json.loads(r[2]))
                for r in self.conn.execute(f"SELECT id, text, meta FROM {self._table(ns)} ORDER BY id").fetchall()]

    def _lex_native(self, ns, text, kinds=None) -> list[str]:
        """Postgres full-text ranking (ts_rank_cd: word proximity and frequency, no IDF)."""
        # OR the words (plainto_tsquery ANDs them, which almost never matches a whole requirement)
        words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if len(w) > 1][:40]
        if not words:
            return []
        tsq = " | ".join(words)
        return [r[0] for r in self.conn.execute(
            f"SELECT id FROM {self._table(ns)} WHERE tsv @@ to_tsquery('english', %s) "
            f"{'AND kind = ANY(%s)' if kinds else ''} ORDER BY ts_rank_cd(tsv, to_tsquery('english', %s)) DESC LIMIT 50",
            [tsq, *([kinds] if kinds else []), tsq]).fetchall()]

    def count(self, ns):
        try:
            return self.conn.execute(f"SELECT COUNT(*) FROM {self._table(ns)}").fetchone()[0]
        except Exception:
            return 0

    def search(self, ns, text, vec, k=10, kinds=None):
        t = self._table(ns)
        where, params = ("WHERE kind = ANY(%s)", [kinds]) if kinds else ("", [])
        q = _vec(vec)
        dense = self.conn.execute(
            f"SELECT id, text, meta, 1 - (embedding <=> %s::vector) FROM {t} {where} "
            f"ORDER BY embedding <=> %s::vector LIMIT 50", [q, *params, q] if not kinds else [q, kinds, q]).fetchall()
        l_rank = self._bm25f_rank(ns, text, kinds) if self.lexical == "bm25f" else self._lex_native(ns, text, kinds)
        rows = {r[0]: r for r in dense}
        need = [c for c in l_rank if c not in rows]
        if need:
            rows |= {r[0]: r for r in self.conn.execute(
                f"SELECT id, text, meta, 1 - (embedding <=> %s::vector) FROM {t} WHERE id = ANY(%s)", [q, need]).fetchall()}
        fused = rrf([r[0] for r in dense], l_rank)
        lex_pos = {c: i for i, c in enumerate(l_rank)}
        top = sorted(fused, key=lambda c: -fused[c])[:k]
        out = []
        for c in top:
            _id, txt, meta, cos = rows[c]
            meta = meta if isinstance(meta, dict) else json.loads(meta)
            out.append(meta | {"id": _id, "text": txt, "dense": float(cos), "rrf": fused[c], "lex_rank": lex_pos.get(c)})
        return out
