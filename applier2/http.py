"""HTTP with an on-disk cache, ETag revalidation and per-host politeness.

The cache lives in me/cache/http (responses can hold personal data). A GitHub 304 does not
count against the rate limit, so re-crawls are nearly free.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlparse

import httpx

from .util import sha1


@dataclass
class Resp:
    status: int
    text: str
    headers: dict
    url: str
    from_cache: bool = False

    def json(self):
        return json.loads(self.text) if self.text else None

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class Http:
    def __init__(self, cache_dir: Path, user_agent: str, min_interval: float = 1.0, timeout: float = 25.0):
        self.cache_dir = cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(headers={"User-Agent": user_agent}, follow_redirects=True, timeout=timeout)
        self.min_interval = min_interval
        self._last: dict[str, float] = {}

    def _wait(self, host: str, interval: float) -> None:
        last = self._last.get(host, 0.0)
        delay = interval - (time.monotonic() - last)
        if delay > 0:
            time.sleep(delay)
        self._last[host] = time.monotonic()

    def _paths(self, key: str) -> tuple[Path, Path]:
        h = sha1(key)
        d = self.cache_dir / h[:2]
        return d / f"{h}.json", d / f"{h}.body"

    def get(self, url: str, *, params: dict | None = None, headers: dict | None = None,
            ttl: float = 86400.0, interval: float | None = None, method: str = "GET",
            body: dict | None = None) -> Resp:
        full = url + ("?" + urlencode(params) if params else "")
        key = method + " " + full + (json.dumps(body, sort_keys=True) if body else "")
        meta_p, body_p = self._paths(key)
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else None
        if meta and body_p.exists() and time.time() - meta["at"] < ttl:
            return Resp(meta["status"], body_p.read_text(encoding="utf-8"), meta["headers"], meta["url"], True)

        hdrs = dict(headers or {})
        if meta and meta.get("etag") and method == "GET":
            hdrs["If-None-Match"] = meta["etag"]
        host = urlparse(url).netloc
        self._wait(host, self.min_interval if interval is None else interval)
        try:
            if method == "POST":
                r = self.client.post(full, headers=hdrs, json=body)
            else:
                r = self.client.get(full, headers=hdrs)
        except httpx.HTTPError as e:
            if meta and body_p.exists():  # offline: serve stale
                return Resp(meta["status"], body_p.read_text(encoding="utf-8"), meta["headers"], meta["url"], True)
            return Resp(0, str(e), {}, full)

        if r.status_code == 304 and meta and body_p.exists():
            meta["at"] = time.time()
            meta_p.write_text(json.dumps(meta), encoding="utf-8")
            return Resp(meta["status"], body_p.read_text(encoding="utf-8"), meta["headers"], meta["url"], True)

        resp_headers = {k.lower(): v for k, v in r.headers.items()}
        ctype = resp_headers.get("content-type", "")
        text = r.text if ("text" in ctype or "json" in ctype or "xml" in ctype or not ctype) else ""
        if r.status_code < 500 and r.status_code not in (403, 429):  # don't cache throttling
            meta_p.parent.mkdir(parents=True, exist_ok=True)
            keep = {k: v for k, v in resp_headers.items()
                    if k in ("content-type", "etag", "link", "x-ratelimit-remaining", "x-ratelimit-reset")}
            meta_p.write_text(json.dumps({"at": time.time(), "status": r.status_code, "url": str(r.url),
                                          "etag": resp_headers.get("etag"), "headers": keep}), encoding="utf-8")
            body_p.write_text(text, encoding="utf-8")
        return Resp(r.status_code, text, resp_headers, str(r.url))
