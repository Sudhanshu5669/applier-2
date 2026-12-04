"""Measure the search step: does each keyword ranking get the reranker's best fact into the top 10?

For a seeded sample of verifiable asks, the reranker judges *every* evidence chunk (not just a shortlist).
That gives each ask's true best facts, with no search method involved. Then every method's top 10 is
checked against them:

    found best   the top 10 holds a fact within 0.05 of the best possible coverage
    kept         coverage from the top 10 / best possible coverage (1.0 = nothing lost)
    lost         best possible coverage - coverage from the top 10, in points (mean over asks)
    as judge     the method's own #1 is a near-best fact (what you'd get with no reranker at all)
    nDCG@10      the method's own order, graded by the reranker (1.0 = same order as the judge)

Coverage here is what match.py uses: calibrated reranker score x how much the kind of fact counts.
Asks where no fact reaches 0.2 are left out (nothing to find). Results go to me/index/eval_search_k<k>.json.
"""

from __future__ import annotations

import json
import math
import random
import sys

import numpy as np

from . import store as storemod
from .config import P, Config
from .util import read_json
from .embed import Encoder
from .index import evidence_chunks
from .match import KIND_TRUST
from .rerank import Reranker
from .store import bm25f, rrf
from .store.local import _NS

NEAR = 0.05
MIN_BEST = 0.2


def _ndcg(order: list[int], gain: np.ndarray, k: int = 10) -> float:
    dcg = sum(gain[i] / math.log2(r + 2) for r, i in enumerate(order[:k]))
    ideal = sum(g / math.log2(r + 2) for r, g in enumerate(sorted(gain, reverse=True)[:k]))
    return dcg / ideal if ideal else 0.0


def run(cfg: Config, sample: int = 150, seed: int = 7, k: int = 10) -> dict:
    chunks = evidence_chunks()
    ids = [c["id"] for c in chunks]
    pos = {c: i for i, c in enumerate(ids)}
    rows = [(c["id"], c["text"], c) for c in chunks]
    enc, rr = Encoder(cfg), Reranker(cfg)
    mat = enc.encode([c["text"] for c in chunks])

    jobs = read_json(P.matches / "jobs.json", []) or []
    asks = sorted({r["text"] for j in jobs for r in j.get("requirements", []) if r.get("verifiable", True)})
    asks = random.Random(seed).sample(asks, min(sample, len(asks)))
    qv = enc.encode(asks, query=True)

    local = _NS([(c["id"], c["text"], json.dumps({}), np.asarray(v, np.float32).tobytes()) for c, v in zip(chunks, mat)])
    w = cfg.store.get("bm25f_weights")
    lex = {
        "BM25 (local, one field)": lambda t: _top(ids, local.bm25(_tok(t))),
        "BM25F (config weights)": (lambda ix: lambda t: ix.rank(t))(bm25f.build(rows, w)),
        "BM25F without skills field": (lambda ix: lambda t: ix.rank(t))(bm25f.build(rows, {**(w or {}), "skills": 0.0})),
    }
    try:
        pg = storemod.get(cfg, "pgvector")
        if pg.count("evidence") == len(ids):
            lex = {"Postgres ts_rank_cd (old default)": lambda t: pg._lex_native("evidence", t), **lex}
        else:
            print("pgvector index is out of date: skipping its ranking (run index)", file=sys.stderr)
    except SystemExit:
        print("pgvector not reachable: skipping its ranking", file=sys.stderr)

    methods = {"Dense only (meaning)": None, **{f"{n} alone": n for n in lex}, **{f"Hybrid: dense + {n}": n for n in lex}}
    trust = np.array([KIND_TRUST.get(c["kind"], 1.0) for c in chunks])
    stats = {m: {"found": 0, "kept": 0.0, "lost": 0.0, "top1": 0, "ndcg": 0.0, "per_ask": []} for m in methods}
    used = 0
    for n, (text, v) in enumerate(zip(asks, qv), 1):
        if n % 10 == 0:
            print(f"  {n}/{len(asks)} asks judged", file=sys.stderr)
        gain = np.array([rr.calibrate(x) for x in rr.scores(text, [c["text"] for c in chunks])]) * trust
        best = float(gain.max())
        if best < MIN_BEST:
            continue
        used += 1
        dense = [ids[i] for i in np.argsort(-(mat @ v))][:50]
        ranks = {name: f(text) for name, f in lex.items()}
        for m, name in methods.items():
            if name is None:
                order = dense
            elif m.endswith(" alone"):
                order = ranks[name]
            else:
                fused = rrf(dense, ranks[name])
                order = sorted(fused, key=lambda c: -fused[c])
            top = [pos[c] for c in order[:k]]
            got = max((gain[i] for i in top), default=0.0)
            s = stats[m]
            s["found"] += got >= best - NEAR
            s["per_ask"].append(bool(got >= best - NEAR))
            s["kept"] += got / best
            s["lost"] += best - got
            s["top1"] += bool(top) and gain[top[0]] >= best - NEAR
            s["ndcg"] += _ndcg(top, gain)
    out = {"asks_sampled": len(asks), "asks_with_evidence": used, "seed": seed, "k": k, "chunks": len(ids), "methods": {
        m: {"found_best": round(s["found"] / used, 3), "kept": round(s["kept"] / used, 3),
            "lost_points": round(100 * s["lost"] / used, 2), "as_judge_top1": round(s["top1"] / used, 3),
            "ndcg10": round(s["ndcg"] / used, 3), "per_ask": s["per_ask"]} for m, s in stats.items()} if used else {}}
    P.index.mkdir(parents=True, exist_ok=True)
    (P.index / f"eval_search_k{k}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def _top(ids: list[str], s: np.ndarray, limit: int = 50) -> list[str]:
    return [ids[i] for i in np.argsort(-s) if s[i] > 0][:limit]


def _tok(t: str):
    from .store.local import tokens
    return tokens(t)


def report(out: dict) -> str:
    lines = [f"{out['asks_with_evidence']} of {out['asks_sampled']} sampled asks have a fact worth finding "
             f"({out['chunks']} chunks, every one judged by the reranker). Shortlist size {out['k']}.", "",
             f"{'method':48} {'found best':>10} {'kept':>6} {'lost':>6} {'as judge':>9} {'nDCG@10':>8}"]
    for m, s in out["methods"].items():
        lines.append(f"{m:48} {s['found_best']:>10.1%} {s['kept']:>6.1%} {s['lost_points']:>6.2f} "
                     f"{s['as_judge_top1']:>9.1%} {s['ndcg10']:>8.3f}")
    hyb = [m for m in out["methods"] if m.startswith("Hybrid")]
    if len(hyb) > 1:
        base = out["methods"][hyb[0]]["per_ask"]
        lines += ["", f"Ask by ask against {hyb[0]} (finds the best where it doesn't / misses where it does):"]
        for m in hyb[1:]:
            pa = out["methods"][m]["per_ask"]
            lines.append(f"  {m:46} +{sum(a and not b for a, b in zip(pa, base))} / "
                         f"-{sum(b and not a for a, b in zip(pa, base))}")
    return "\n".join(lines)
