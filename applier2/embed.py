"""ONNX bi-encoder (BERT family) for embeddings, with a disk cache keyed by text hash.

Default: BAAI/bge-small-en-v1.5 (BERT, 384-d, CLS pooling). For multilingual text set
config.toml [embed] to intfloat/multilingual-e5-small (mean pooling, "query: "/"passage: ")
or sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 (mBERT-style, mean pooling).
Runs on CPU; uses CUDA if onnxruntime-gpu is installed.
"""

from __future__ import annotations

import sqlite3
from functools import cached_property

import numpy as np

from .config import P, Config
from .util import sha1


class Encoder:
    def __init__(self, cfg: Config):
        e = cfg.embed
        self.model = e.get("model", "BAAI/bge-small-en-v1.5")
        self.onnx_file = e.get("onnx_file", "onnx/model.onnx")
        self.pooling = e.get("pooling", "cls")
        self.query_prefix = e.get("query_prefix", "")
        self.doc_prefix = e.get("doc_prefix", "")
        self.max_length = int(e.get("max_length", 512))
        self.batch = int(e.get("batch_size", 32))
        P.index.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(P.index / "embeddings.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS emb (key TEXT PRIMARY KEY, vec BLOB)")

    @cached_property
    def _session(self):
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        local = P.models / self.model.replace("/", "__")
        model_path, tok_path = local / self.onnx_file, local / "tokenizer.json"
        if not (model_path.exists() and tok_path.exists()):  # first run: download once
            model_path = hf_hub_download(self.model, self.onnx_file, local_dir=local)
            tok_path = hf_hub_download(self.model, "tokenizer.json", local_dir=local)
        model_path, tok_path = str(model_path), str(tok_path)
        tok = Tokenizer.from_file(tok_path)
        tok.enable_truncation(self.max_length)
        tok.enable_padding(pad_id=tok.token_to_id("[PAD]") if tok.token_to_id("[PAD]") is not None else 0)
        from .util import ort_session
        sess = ort_session(model_path)
        inputs = {i.name for i in sess.get_inputs()}
        return sess, tok, inputs

    @property
    def dim(self) -> int:
        return int(self.encode(["dimension probe"])[0].shape[0])

    def _run(self, texts: list[str]) -> np.ndarray:
        sess, tok, inputs = self._session
        out = []
        for i in range(0, len(texts), self.batch):
            enc = tok.encode_batch(texts[i:i + self.batch])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = sess.run(None, feed)[0]
            if hidden.ndim == 2:          # model already pooled
                vec = hidden
            elif self.pooling == "cls":
                vec = hidden[:, 0]
            else:                          # mean over real tokens
                m = mask[..., None].astype(np.float32)
                vec = (hidden * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
            vec = vec / np.clip(np.linalg.norm(vec, axis=1, keepdims=True), 1e-12, None)
            out.append(vec.astype(np.float32))
        return np.vstack(out) if out else np.zeros((0, 0), dtype=np.float32)

    def encode(self, texts: list[str], query: bool = False) -> np.ndarray:
        prefix = self.query_prefix if query else self.doc_prefix
        full = [prefix + t for t in texts]
        keys = [sha1(self.model + "\x00" + t) for t in full]
        found: dict[str, np.ndarray] = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            q = f"SELECT key, vec FROM emb WHERE key IN ({','.join('?' * len(chunk))})"
            for k, v in self.db.execute(q, chunk):
                found[k] = np.frombuffer(v, dtype=np.float32)
        todo = [(k, t) for k, t in zip(keys, full) if k not in found]
        if todo:
            uniq = dict(todo)
            vecs = self._run(list(uniq.values()))
            for k, v in zip(uniq.keys(), vecs):
                found[k] = v
            self.db.executemany("INSERT OR REPLACE INTO emb VALUES (?, ?)", [(k, found[k].tobytes()) for k in uniq])
            self.db.commit()
        return np.vstack([found[k] for k in keys]) if keys else np.zeros((0, 0), dtype=np.float32)
