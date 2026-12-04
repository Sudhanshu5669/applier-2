"""OpenSearch 2.x: k-NN (Lucene HNSW, cosine) + BM25. `docker compose up -d opensearch`."""

from __future__ import annotations

import numpy as np

from . import Store, rrf


class OsStore(Store):
    def __init__(self, url: str):
        from opensearchpy import OpenSearch
        self.client = OpenSearch(hosts=[url], timeout=30)

    def _index(self, ns: str) -> str:
        return f"applier2-{ns}"

    def replace(self, ns, chunks, vecs):
        from opensearchpy import helpers
        if not chunks:
            return
        idx, dim = self._index(ns), int(np.asarray(vecs).shape[1])
        if self.client.indices.exists(index=idx):
            self.client.indices.delete(index=idx)
        self.client.indices.create(index=idx, body={
            "settings": {"index": {"knn": True, "number_of_shards": 1, "number_of_replicas": 0}},
            "mappings": {"properties": {
                "text": {"type": "text", "analyzer": "english"},
                "kind": {"type": "keyword"}, "source": {"type": "keyword"},
                "meta": {"type": "object", "enabled": False},
                "embedding": {"type": "knn_vector", "dimension": dim,
                              "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "lucene"}}}}})
        actions = [{"_index": idx, "_id": c["id"], "_source": {
            "text": c["text"], "kind": c.get("kind"), "source": c.get("source"),
            "meta": {k: v for k, v in c.items() if k not in ("id", "text")},
            "embedding": np.asarray(v, dtype=np.float32).tolist()}} for c, v in zip(chunks, vecs)]
        helpers.bulk(self.client, actions, refresh=True)
        self._forget(ns)

    def _rows(self, ns):
        from opensearchpy import helpers
        return [(h["_id"], h["_source"]["text"], h["_source"]["meta"]) for h in helpers.scan(
            self.client, index=self._index(ns), query={"query": {"match_all": {}}}, _source=["text", "meta"])]

    def count(self, ns):
        idx = self._index(ns)
        return self.client.count(index=idx)["count"] if self.client.indices.exists(index=idx) else 0

    def search(self, ns, text, vec, k=10, kinds=None):
        idx = self._index(ns)
        flt = [{"terms": {"kind": kinds}}] if kinds else []
        v = np.asarray(vec, dtype=np.float32)
        knn = {"knn": {"embedding": {"vector": v.tolist(), "k": 50, **({"filter": {"bool": {"filter": flt}}} if flt else {})}}}
        dense = self.client.search(index=idx, body={"size": 50, "query": knn})["hits"]["hits"]
        if self.lexical == "bm25f":
            l_rank = self._bm25f_rank(ns, text, kinds)
            need = [c for c in l_rank if c not in {h["_id"] for h in dense}]
            lex = self.client.mget(index=idx, body={"ids": need})["docs"] if need else []
        else:
            lex = self.client.search(index=idx, body={"size": 50, "query": {"bool": {
                "must": [{"match": {"text": text}}], "filter": flt}}})["hits"]["hits"]
            l_rank = [h["_id"] for h in lex]
        hits = {h["_id"]: h for h in dense + lex}
        fused = rrf([h["_id"] for h in dense], l_rank)
        lex_pos = {c: i for i, c in enumerate(l_rank)}
        top = sorted(fused, key=lambda c: -fused[c])[:k]
        out = []
        for c in top:
            src = hits[c]["_source"]
            cos = float(np.dot(np.asarray(src["embedding"], dtype=np.float32), v))
            out.append(src["meta"] | {"id": c, "text": src["text"], "dense": cos, "rrf": fused[c], "lex_rank": lex_pos.get(c)})
        return out
