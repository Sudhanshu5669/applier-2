"""Chunk evidence, embed with the ONNX encoder, and load the vector store.

Namespaces:
  evidence   chunks of everything known about the person (what jobs are matched against)
  jobs       requirement lines of open jobs (for "which jobs want this project?" lookups)
"""

from __future__ import annotations

import re
import sys

from . import evidence as evmod
from . import store as storemod
from .config import P, Config
from .embed import Encoder
from .util import read_json

WORDS = 180
OVERLAP = 40


def split(text: str, words: int = WORDS, overlap: int = OVERLAP) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n|(?<=;)\s", text) if p.strip()]
    chunks, cur = [], []
    for p in paras:
        w = p.split()
        while len(w) > words:                       # a giant paragraph: window it
            if cur:
                chunks.append(" ".join(cur))
                cur = []
            chunks.append(" ".join(w[:words]))
            w = w[words - overlap:]
        if len(cur) + len(w) > words and cur:
            chunks.append(" ".join(cur))
            cur = cur[-overlap:] if overlap else []
        cur += w
    if cur:
        chunks.append(" ".join(cur))
    return chunks or [text[:2000]]


def evidence_chunks() -> list[dict]:
    prof = read_json(P.profile / "profile.json", {}) or {}
    project_of = prof.get("project_of", {})
    out = []
    for e in evmod.load_all():
        if e["kind"] == "experience" and not e["parent"] and e["source"] == "resume":
            continue  # the role summary repeats its bullets; index the bullets
        if e["kind"] == "project" and not e["parent"] and e["source"] == "resume":
            continue
        head = f"[{e['source']} {e['kind']}] {e['title']}: "
        for i, piece in enumerate(split(e["text"])):
            out.append({"id": f"{e['id']}#{i}", "text": head + piece, "evidence_id": e["id"], "source": e["source"],
                        "kind": e["kind"], "title": e["title"], "url": e.get("url", ""), "parent": e.get("parent", ""),
                        "date": e.get("date", ""), "skills": e.get("skills", []),
                        "project": project_of.get(e["id"], e.get("parent") or e["id"]),
                        "bullet": bool(e.get("meta", {}).get("bullet"))})
    return out


def build(cfg: Config, backend: str | None = None) -> dict:
    enc = Encoder(cfg)
    st = storemod.get(cfg, backend)
    chunks = evidence_chunks()
    if not chunks:
        raise SystemExit("No evidence to index. Run: python -m applier2 crawl")
    print(f"embedding {len(chunks)} evidence chunks with {enc.model}", file=sys.stderr)
    vecs = enc.encode([c["text"] for c in chunks])
    st.replace("evidence", chunks, vecs)
    counts = {"evidence": len(chunks)}

    jobs = read_json(P.matches / "jobs.json", []) or []
    jchunks = [{"id": f"{j['id']}#r{i}", "text": r["text"], "job_id": j["id"], "company": j["company"],
                "title": j["title"], "kind": r["section"], "source": "job", "weight": r["weight"]}
               for j in jobs for i, r in enumerate(j.get("requirements", []))]
    if jchunks:
        jv = enc.encode([c["text"] for c in jchunks], query=False)
        st.replace("jobs", jchunks, jv)
        counts["jobs"] = len(jchunks)
    return counts
