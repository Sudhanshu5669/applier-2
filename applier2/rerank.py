"""ONNX cross-encoder reranker: reads a requirement and one evidence chunk together and scores
"does this evidence answer this requirement?". Sharper than the bi-encoder, which only compares two
separately-made vectors and so rewards similar wording (a README that says "end to end") over proof.

Default: BAAI/bge-reranker-base (XLM-RoBERTa, 278M) as ONNX (Xenova export, fp32: the int8 build was slower
on this CPU). Uses the GPU if onnxruntime-gpu (CUDA) or onnxruntime-directml is installed. About 5 pairs/s on CPU, so the first full match is slow.
Scores are raw logits, cached on disk by (model, requirement, evidence) hash in me/index/rerank.sqlite,
so a re-run only scores new pairs. config.toml [rerank] sets the model, candidates and calibration.
"""

from __future__ import annotations

import sqlite3
from functools import cached_property

import numpy as np

from .config import P, Config
from .util import sha1


class Reranker:
    def __init__(self, cfg: Config):
        r = cfg.section("rerank")
        self.enabled = bool(r.get("enabled", True))
        self.model = r.get("model", "Xenova/bge-reranker-base")
        self.onnx_file = r.get("onnx_file", "onnx/model.onnx")
        self.max_length = int(r.get("max_length", 320))
        self.batch = int(r.get("batch_size", 16))
        self.candidates = int(r.get("candidates", 10))
        self.lo = float(r.get("logit_low", -4.0))     # "no evidence"
        self.hi = float(r.get("logit_high", 2.0))     # "fully covered"
        P.index.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(P.index / "rerank.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS rr (key TEXT PRIMARY KEY, score REAL)")

    @cached_property
    def _session(self):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        local = P.models / self.model.replace("/", "__")
        model_path, tok_path = local / self.onnx_file, local / "tokenizer.json"
        if not (model_path.exists() and tok_path.exists()):  # first run: download once
            model_path = hf_hub_download(self.model, self.onnx_file, local_dir=local)
            tok_path = hf_hub_download(self.model, "tokenizer.json", local_dir=local)
        tok = Tokenizer.from_file(str(tok_path))
        tok.enable_truncation(self.max_length, strategy="longest_first")
        pad = tok.token_to_id("<pad>")
        tok.enable_padding(pad_id=pad if pad is not None else 0)
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        from .util import ort_session
        sess = ort_session(str(model_path), so)
        return sess, tok, {i.name for i in sess.get_inputs()}

    def _run(self, pairs: list[tuple[str, str]]) -> list[float]:
        sess, tok, inputs = self._session
        out: list[float] = []
        for i in range(0, len(pairs), self.batch):
            enc = tok.encode_batch(pairs[i:i + self.batch])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64)}
            if "token_type_ids" in inputs:
                feed["token_type_ids"] = np.array([e.type_ids for e in enc], dtype=np.int64)
            logits = sess.run(None, feed)[0]
            out.extend(float(x) for x in np.asarray(logits).reshape(len(enc), -1)[:, 0])
        return out

    def scores(self, query: str, docs: list[str]) -> list[float]:
        """Raw logits for (query, doc) pairs, from the cache where possible."""
        keys = [sha1(self.model + "\x00" + query + "\x00" + d) for d in docs]
        found = dict(self.db.execute(f"SELECT key, score FROM rr WHERE key IN ({','.join('?' * len(keys))})", keys)) if keys else {}
        todo = [(k, d) for k, d in zip(keys, docs) if k not in found]
        if todo:
            uniq = dict(todo)
            got = self._run([(query, d) for d in uniq.values()])
            found.update(zip(uniq.keys(), got))
            self.db.executemany("INSERT OR REPLACE INTO rr VALUES (?, ?)", [(k, found[k]) for k in uniq])
            self.db.commit()
        return [found[k] for k in keys]

    def calibrate(self, logit: float) -> float:
        return float(min(1.0, max(0.0, (logit - self.lo) / (self.hi - self.lo))))
