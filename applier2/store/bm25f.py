"""BM25F: BM25 over several fields of a chunk, each with its own weight and length normalisation.

Fields of an evidence chunk:
    title   the evidence title ("my-app README", "Acme Corp - Backend Intern")
    skills  the taxonomy skills tagged on the evidence (canonical names, e.g. "skill:node.js")
    body    the chunk text without its "[source kind] title: " header

The query gets the same treatment: its words match title and body, and the taxonomy skills named in it
("Node", "NodeJS" -> Node.js) match the skills field. So "Node" in an ask meets a repo tagged Node.js even if
the README never spells it that way.

Simple BM25F (Zaragoza et al., TREC 2004): per-field normalised term frequencies are weighted and summed
into one pseudo-frequency, which then saturates once, so a word repeated across fields isn't counted twice
over.

    tf~(t, d) = sum_f  w_f * tf(t, d, f) / ((1 - b_f) + b_f * len(d, f) / avglen(f))
    score     = sum_t  idf(t) * tf~ / (k1 + tf~)

This runs in-process over one person's few hundred chunks. Many users on one index would use the search
engine's own BM25 (OpenSearch, or ParadeDB pg_search in Postgres).
"""

from __future__ import annotations

import math
import re
from collections import Counter

from .. import taxonomy

TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.]*")
STOP = set("a an and are as at be by for from has have in is it of on or that the this to with we you your our "
           "will can using use used work working experience strong knowledge ability etc also into".split())

DEFAULT_WEIGHTS = {"title": 2.0, "skills": 3.0, "body": 1.0}
B = {"title": 0.5, "skills": 0.0, "body": 0.75}
K1 = 1.2


def words(text: str) -> list[str]:
    """Lowercase tokens; plurals folded ("APIs" -> "api", "deployments" -> "deployment")."""
    out = []
    for t in TOKEN.findall(text.lower()):
        t = t.rstrip(".")
        if len(t) < 2 or t in STOP:
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us", "js")):
            t = t[:-1]
        out.append(t)
    return out


def skill_terms(names) -> list[str]:
    return ["skill:" + n.lower() for n in names]


def fields_of(text: str, meta: dict) -> dict[str, list[str]]:
    title = meta.get("title", "") or ""
    head = f"[{meta.get('source', '')} {meta.get('kind', '')}] {title}: "
    body = text[len(head):] if text.startswith(head) else text
    return {"title": words(title), "skills": skill_terms(meta.get("skills") or []), "body": words(body)}


def query_terms(text: str) -> list[str]:
    return words(text) + skill_terms(taxonomy.find_in_text(text))


class BM25F:
    def __init__(self, ids: list[str], docs: list[dict[str, list[str]]], weights: dict | None = None):
        self.ids = ids
        self.w = {**DEFAULT_WEIGHTS, **(weights or {})}
        self.tf = [{f: Counter(toks) for f, toks in d.items()} for d in docs]
        self.len = [{f: len(toks) for f, toks in d.items()} for d in docs]
        n = len(docs)
        self.avg = {f: (sum(l.get(f, 0) for l in self.len) / n) or 1.0 for f in self.w} if n else {}
        df: Counter = Counter()
        for d in docs:
            df.update({t for toks in d.values() for t in toks})
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, terms: list[str]) -> list[float]:
        q = Counter(terms)
        out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for t in q:
                if t not in self.idf:
                    continue
                pseudo = 0.0
                for f, w in self.w.items():
                    c = tf.get(f, {}).get(t)
                    if c:
                        pseudo += w * c / ((1 - B[f]) + B[f] * ln.get(f, 0) / self.avg[f])
                if pseudo:
                    s += self.idf[t] * pseudo / (K1 + pseudo)
            out.append(s)
        return out

    def rank(self, text: str, allowed=None, limit: int = 50) -> list[str]:
        s = self.scores(query_terms(text))
        order = sorted((i for i in range(len(s)) if s[i] > 0 and (allowed is None or allowed[i])), key=lambda i: -s[i])
        return [self.ids[i] for i in order[:limit]]


def build(rows, weights: dict | None = None) -> BM25F:
    """rows: (id, text, meta) tuples."""
    rows = list(rows)
    return BM25F([r[0] for r in rows], [fields_of(r[1], r[2]) for r in rows], weights)
