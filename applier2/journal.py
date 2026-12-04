"""Work journal: what the person did today, in their own words, turned into evidence.

Two steps, so nothing reaches the profile that the person didn't say:

1. Capture (no LLM): the Journal page (`python -m applier2 serve`) or `journal --add` appends a raw entry to
   me/journal/inbox.jsonl: their text, any links, the date. The server only tags skills with the taxonomy and
   spots their own repos, so the page can nudge ("add a link so it counts as proof").
2. Structure (/log skill, Claude Code): reads new entries, asks follow-ups where vague, and saves evidence items
   with `journal --save <entry> <file>`. Items land in me/evidence/journal.jsonl as kind "journal".

Journal evidence is self-reported: lower trust in coverage, and it alone can't lift a skill past "working"
(see profile.py). A link to the person's own repo/PR ties the item to that project.
"""

from __future__ import annotations

import datetime as dt
import json
import re

from . import evidence as evmod
from . import taxonomy
from .config import ME, P
from .util import read_jsonl, write_jsonl

DIR = ME / "journal"
INBOX = DIR / "inbox.jsonl"
OUT = P.evidence / "journal.jsonl"
URL = re.compile(r"https?://[^\s)<>\]\"']+")
MAX_TEXT, MAX_TITLE, MAX_ITEMS = 700, 120, 8


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def entries() -> list[dict]:
    return read_jsonl(INBOX) if INBOX.exists() else []


def _write(rows: list[dict]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    write_jsonl(INBOX, rows)


def _own_repos() -> dict[str, dict]:
    """lowercased repo name -> repo evidence (only the person's own repos, from the crawl)."""
    out = {}
    for e in evmod.load_all():
        if e["kind"] == "repo":
            out[e["title"].lower()] = e
    return out


def hints(text: str, links: list[str]) -> dict:
    """What the page shows back after an entry: skills it recognised, repos it mentions, missing proof."""
    repos = _own_repos()
    low = text.lower()
    hit = sorted({r["title"] for name, r in repos.items() if len(name) > 2 and re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", low)})
    for u in links:
        for name, r in repos.items():
            if r.get("url") and u.lower().startswith(r["url"].lower()):
                hit.append(r["title"])
    skills = [s for s, _ in taxonomy.find_in_text(text).most_common()]
    ask = []
    if not links:
        ask.append("Add a link (PR, commit, repo, demo) so this counts as proof, not just a claim.")
    if not skills:
        ask.append("Name the tools or tech you used (languages, frameworks, services).")
    if len(text.split()) < 15:
        ask.append("Say what you built or fixed and what your part was.")
    return {"skills": skills, "repos": sorted(set(hit)), "ask": ask}


def add(text: str, links: list[str] | None = None, date: str | None = None) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty entry")
    if len(text) > 5000:
        raise ValueError("entry too long (5000 characters max)")
    links = [u.strip() for u in (links or []) if u.strip()]
    links += [u for u in URL.findall(text) if u not in links]
    for u in links:
        if not URL.fullmatch(u):
            raise ValueError(f"not a link: {u}")
    day = date or str(dt.date.today())
    dt.date.fromisoformat(day)
    rows = entries()
    n = 1 + sum(1 for r in rows if r["date"] == day)
    e = {"id": f"{day}-{n}", "date": day, "ts": _now(), "text": text, "links": links, "status": "new",
         "evidence": [], "note": ""}
    rows.append(e)
    _write(rows)
    return {**e, "hints": hints(text, links)}


def remove(entry_id: str) -> None:
    rows = entries()
    hit = next((r for r in rows if r["id"] == entry_id), None)
    if not hit:
        raise KeyError(entry_id)
    if hit["status"] == "logged":
        raise ValueError("already saved as evidence; remove it with `journal --skip` from Claude Code")
    _write([r for r in rows if r["id"] != entry_id])


def _set(entry_id: str, **kw) -> dict:
    rows = entries()
    hit = next((r for r in rows if r["id"] == entry_id), None)
    if not hit:
        raise KeyError(f"no journal entry {entry_id}")
    hit.update(kw)
    _write(rows)
    return hit


def _replace_items(entry_id: str, items: list[evmod.Evidence]) -> None:
    keep = [r for r in (read_jsonl(OUT) if OUT.exists() else []) if r.get("meta", {}).get("entry") != entry_id]
    write_jsonl(OUT, keep + [i.to_dict() for i in items])


def save(entry_id: str, data: dict) -> list[str]:
    """Validate structured items for one entry and write them as journal evidence.

    data = {"items": [{"title", "text", "date"?, "url"?}]}. A url must be one the person gave in that entry
    or the URL of their own crawled repo: no invented links.
    """
    entry = next((r for r in entries() if r["id"] == entry_id), None)
    if not entry:
        raise KeyError(f"no journal entry {entry_id}")
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError('expected {"items": [...]} with at least one item')
    if len(items) > MAX_ITEMS:
        raise ValueError(f"at most {MAX_ITEMS} items per entry")
    repos = _own_repos()
    by_url = {r["url"].lower().rstrip("/"): r for r in repos.values() if r.get("url")}
    allowed = {u.lower().rstrip("/") for u in entry["links"]} | set(by_url)
    out = []
    for n, it in enumerate(items, 1):
        title, text = str(it.get("title", "")).strip(), str(it.get("text", "")).strip()
        if not title or not text:
            raise ValueError(f"item {n}: title and text are required")
        if len(title) > MAX_TITLE or len(text) > MAX_TEXT:
            raise ValueError(f"item {n}: title <= {MAX_TITLE} and text <= {MAX_TEXT} characters")
        url = str(it.get("url", "") or "").strip()
        if url and url.lower().rstrip("/") not in allowed:
            raise ValueError(f"item {n}: url {url} is not in the entry's links or the person's repos")
        day = str(it.get("date") or entry["date"])
        dt.date.fromisoformat(day)
        parent = ""
        if url:  # tie to the person's own repo when the link points into it
            for ru, r in by_url.items():
                if url.lower().startswith(ru):
                    parent = r["id"]
        skills = [s for s, _ in taxonomy.find_in_text(f"{title}. {text}").most_common()]
        out.append(evmod.Evidence(id=f"journal:{entry_id}:{n}", source="journal", kind="journal", title=title,
                                  text=text, url=url, date=day, parent=parent, skills=skills,
                                  meta={"entry": entry_id, "self_reported": True, "linked": bool(url)}))
    _replace_items(entry_id, out)
    _set(entry_id, status="logged", evidence=[e.id for e in out], note="")
    return [e.id for e in out]


def skip(entry_id: str, note: str = "") -> None:
    """Mark an entry as not evidence (and drop any items saved from it)."""
    _replace_items(entry_id, [])
    _set(entry_id, status="skipped", evidence=[], note=note)


def save_file(entry_id: str, path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        return save(entry_id, json.load(f))
