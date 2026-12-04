"""Small helpers shared by every module."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Iterable


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    tmp.replace(path)


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def slug(text: str, maxlen: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:maxlen].rstrip("-") or "x"


def safe_name(text: str) -> str:
    """File-system safe version of an id like gh:rubrik:8258200."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text)[:120]


def today() -> dt.date:
    return dt.date.today()


def parse_date(s: str | None) -> dt.date | None:
    if not s:
        return None
    s = s.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d", "%Y-%m", "%b %Y", "%B %Y", "%Y"):
        try:
            return dt.datetime.strptime(s[: len(s)], fmt).date()
        except ValueError:
            continue
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"(\d{4})", s)
    return dt.date(int(m[1]), 6, 1) if m else None


def months_since(d: dt.date | None) -> float:
    if not d:
        return 36.0
    return max(0.0, (today() - d).days / 30.44)


def recency(d: dt.date | None, half_life_months: float = 18.0) -> float:
    """1.0 for today, 0.5 after one half-life."""
    return 0.5 ** (months_since(d) / half_life_months)


def squash(x: float, k: float = 1.0) -> float:
    """Map [0, inf) to [0, 1): 1 - e^(-x/k)."""
    return 1.0 - math.exp(-max(0.0, x) / k)


def clean_ws(text: str) -> str:
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def strip_markdown(md: str) -> str:
    """README text without badges, images, html tags and link urls."""
    md = re.sub(r"```.*?```", " ", md, flags=re.S)                 # code blocks
    md = re.sub(r"<!--.*?-->", " ", md, flags=re.S)
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", md)                    # images / badges
    md = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", md)      # linked badges
    md = re.sub(r"<img[^>]*>", " ", md, flags=re.I)
    md = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", md)                 # links -> text
    md = re.sub(r"<[^>]+>", " ", md)                                 # html tags
    md = re.sub(r"^#{1,6}\s*", "", md, flags=re.M)                   # headings
    md = re.sub(r"[*_`]{1,3}", "", md)
    md = re.sub(r"^\s*[-+*]\s+", "- ", md, flags=re.M)
    md = re.sub(r"^\s*\|?[-:| ]{3,}\|?\s*$", "", md, flags=re.M)     # table rules
    return clean_ws(md)


def truncate(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def ort_session(path: str, so=None):
    """onnxruntime session on the best device: CUDA (onnxruntime-gpu), DirectML (onnxruntime-directml, any
    Windows GPU), else CPU. Install one of those builds in place of plain onnxruntime to use the GPU."""
    import onnxruntime as ort
    so = so or ort.SessionOptions()
    have = ort.get_available_providers()
    providers = [p for p in ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider") if p in have]
    if providers[0] == "DmlExecutionProvider":  # DirectML needs these
        so.enable_mem_pattern = False
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    return ort.InferenceSession(path, so, providers=providers)
