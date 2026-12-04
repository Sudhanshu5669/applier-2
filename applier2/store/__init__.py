"""Vector stores. Each backend does hybrid retrieval: dense kNN + a keyword ranking, fused with RRF.

The keyword side is `[store] lexical`: "bm25f" (default; field-weighted BM25 over title, skills and body, see
bm25f.py, the same on every backend) or "native" (the backend's own: in-process BM25 for local, ts_rank_cd for
pgvector, BM25 on the whole text for OpenSearch).

    local       SQLite + NumPy + in-process BM25 (no services; the default)
    pgvector    Postgres 17 + pgvector (HNSW cosine) + Postgres full-text search
    opensearch  OpenSearch 2.x k-NN (Lucene HNSW, cosine) + BM25

Every hit carries `dense` (cosine similarity), so scoring is identical across backends.
Stores are indexes, not the source of truth: `python -m applier2 index` rebuilds them from
me/evidence/*.jsonl.
"""

from __future__ import annotations

import numpy as np

from ..config import Config

RRF_K = 60


def rrf(*rankings: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for ranking in rankings:
        for r, cid in enumerate(ranking):
            out[cid] = out.get(cid, 0.0) + 1.0 / (RRF_K + r + 1)
    return out


class Store:
    lexical = "bm25f"
    weights: dict | None = None

    def _rows(self, ns: str) -> list[tuple[str, str, dict]]:
        """(id, text, meta) of every chunk in ns, for the in-process BM25F."""
        raise NotImplementedError

    def _bm25f_rank(self, ns: str, text: str, kinds: list[str] | None = None) -> list[str]:
        from . import bm25f
        cache = self.__dict__.setdefault("_bm25f", {})
        if ns not in cache:
            rows = self._rows(ns)
            cache[ns] = (bm25f.build(rows, self.weights), [r[2].get("kind") for r in rows])
        idx, kind_of = cache[ns]
        allowed = [k in kinds for k in kind_of] if kinds else None
        return idx.rank(text, allowed)

    def _forget(self, ns: str) -> None:
        self.__dict__.get("_bm25f", {}).pop(ns, None)

    def replace(self, ns: str, chunks: list[dict], vecs: np.ndarray) -> None:
        raise NotImplementedError

    def search(self, ns: str, text: str, vec: np.ndarray, k: int = 10, kinds: list[str] | None = None) -> list[dict]:
        raise NotImplementedError

    def count(self, ns: str) -> int:
        raise NotImplementedError


def get(cfg: Config, backend: str | None = None) -> Store:
    b = backend or cfg.store.get("backend", "local")
    st = _open(cfg, b)
    st.lexical = cfg.store.get("lexical", "bm25f")
    st.weights = cfg.store.get("bm25f_weights")
    return st


def _open(cfg: Config, b: str) -> Store:
    hint = (f"\nThe {b} store isn't reachable. Start Docker Desktop, run `docker compose up -d` in Applier-2, "
            f"or use --backend local.")
    if b == "pgvector":
        from .pg import PgStore
        try:
            return PgStore(cfg.store.get("pg_dsn") + ("&" if "?" in cfg.store.get("pg_dsn", "") else "?") + "connect_timeout=5")
        except Exception as e:
            raise SystemExit(f"{e.__class__.__name__}: {e}".strip() + hint)
    if b == "opensearch":
        from .opensearch import OsStore
        st = OsStore(cfg.store.get("opensearch_url"))
        if not st.client.ping():
            raise SystemExit(hint.strip())
        return st
    from .local import LocalStore
    return LocalStore()
