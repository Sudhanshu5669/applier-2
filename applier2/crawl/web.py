"""Personal sites, portfolios, blogs, Devpost, dev.to: fetch politely, keep the readable text.

A personal site is crawled within its own host (robots.txt honoured, depth and page caps from
config.toml). Links on it to other profiles (LeetCode, Devpost, ...) go back to the frontier.
"""

from __future__ import annotations

import re
from collections import deque
from urllib.parse import urljoin, urldefrag, urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from .. import taxonomy
from ..evidence import Evidence
from ..util import clean_ws, sha1, truncate
from .base import Ctx

ASSET = re.compile(r"\.(png|jpe?g|gif|svg|webp|ico|pdf|zip|mp4|mp3|woff2?|ttf|css|js|json|xml|rss)(\?|$)", re.I)
ARTICLE = re.compile(r"/(blog|posts?|articles?|writing|notes)/[^/]+", re.I)


def _robots(ctx: Ctx, url: str) -> RobotFileParser:
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    rp = RobotFileParser()
    r = ctx.http.get(base + "/robots.txt", ttl=7 * 86400)
    rp.parse(r.text.splitlines() if r.ok else [])
    return rp


def extract(html: str, url: str) -> tuple[str, str, list[str]]:
    """(title, readable text, absolute links)."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        href = urldefrag(urljoin(url, a["href"]))[0]
        if href.startswith("http"):
            links.append(href)
    title = (soup.title.get_text(strip=True) if soup.title else "") or url
    desc = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "iframe", "form"]):
        t.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = main.get_text("\n", strip=True)
    if desc and desc.get("content"):
        text = desc["content"].strip() + "\n\n" + text
    return title, clean_ws(text), links


def crawl_site(url: str, ctx: Ctx, *, same_host_only: bool = True, follow: re.Pattern | None = None,
               max_pages: int | None = None, source: str = "web") -> list[Evidence]:
    max_pages = max_pages or ctx.cfg.crawl.get("max_web_pages", 25)
    max_depth = ctx.cfg.crawl.get("max_depth", 2)
    host = urlparse(url).netloc
    rp = _robots(ctx, url)
    q, seen, ev = deque([(url, 0)]), {url}, []
    while q and len(ev) < max_pages:
        u, depth = q.popleft()
        if not rp.can_fetch(ctx.cfg.crawl.get("user_agent", "*"), u):
            ctx.log(f"  robots.txt disallows {u}")
            continue
        r = ctx.http.get(u, ttl=3 * 86400, interval=1.5)
        if not r.ok or "html" not in r.headers.get("content-type", "html"):
            continue
        title, text, links = extract(r.text, r.url)
        for link in links:
            ctx.found(link, u)
        if len(text) > 80:
            kind = "project" if "/software/" in u else ("article" if ARTICLE.search(urlparse(u).path) else "page")
            ev.append(Evidence(id=f"{source}:{kind}:{sha1(u)[:12]}", source=source, kind=kind, title=truncate(title, 120),
                               text=truncate(text, 8000), url=u, skills=sorted(taxonomy.find_in_text(text)),
                               meta={"host": host}))
        if depth >= max_depth:
            continue
        for link in links:
            p = urlparse(link)
            if link in seen or ASSET.search(p.path) or p.scheme not in ("http", "https"):
                continue
            if follow is not None:
                if not follow.search(link):
                    continue
            elif same_host_only and p.netloc != host:
                continue
            seen.add(link)
            q.append((link, depth + 1))
    ctx.log(f"web {url}: {len(ev)} pages")
    return ev


def devpost(user: str, ctx: Ctx) -> list[Evidence]:
    url = f"https://devpost.com/{user}"
    ctx.accounts["devpost"] = url
    return crawl_site(url, ctx, follow=re.compile(r"^https://devpost\.com/software/[^/?#]+$"), max_pages=30,
                      source="devpost")


def devto(user: str, ctx: Ctx) -> list[Evidence]:
    ctx.accounts["devto"] = f"https://dev.to/{user}"
    r = ctx.http.get("https://dev.to/api/articles", params={"username": user, "per_page": 100}, ttl=86400)
    ev = []
    for a in (r.json() or []) if r.ok else []:
        full = ctx.http.get(f"https://dev.to/api/articles/{a['id']}", ttl=7 * 86400)
        body = (full.json() or {}).get("body_markdown", "") if full.ok else a.get("description", "")
        text = f"{a['title']}. Tags: {', '.join(a.get('tag_list', []))}. {a.get('public_reactions_count', 0)} reactions.\n{body}"
        ev.append(Evidence(id=f"devto:article:{a['id']}", source="devto", kind="article", title=a["title"],
                           text=truncate(clean_ws(text), 8000), url=a["url"], date=a.get("published_at", "")[:10],
                           skills=sorted(taxonomy.find_in_text(text))))
    return ev


def huggingface(user: str, ctx: Ctx) -> list[Evidence]:
    ctx.accounts["huggingface"] = f"https://huggingface.co/{user}"
    ev = []
    for kind in ("models", "spaces", "datasets"):
        r = ctx.http.get(f"https://huggingface.co/api/{kind}", params={"author": user, "limit": 100}, ttl=86400)
        for it in (r.json() or []) if r.ok else []:
            rid = it.get("id") or it.get("modelId", "")
            text = (f"Hugging Face {kind[:-1]} {rid}. Tags: {', '.join(it.get('tags', [])[:15])}. "
                    f"{it.get('downloads', 0)} downloads, {it.get('likes', 0)} likes.")
            ev.append(Evidence(id=f"huggingface:{kind}:{rid}", source="huggingface", kind="project", title=rid,
                               text=text, url=f"https://huggingface.co/{'' if kind == 'models' else kind + '/'}{rid}",
                               date=(it.get("lastModified") or "")[:10], skills=["Hugging Face"]))
    return ev
