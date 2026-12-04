"""Crawl from one or more points of contact and follow links to the person's other profiles.

Frontier rules (to stay on *this* person):
  - seeds are trusted;
  - a discovered link is followed only if it was found on a page the person owns (their GitHub
    profile / profile README / social accounts, their personal site, their Devpost profile), and
    only if it is a profile on a known platform or the personal site the GitHub profile names;
  - at most one account per platform (the first one found), unless it was given as a seed.
"""

from __future__ import annotations

from collections import deque

from .. import evidence as evmod
from ..config import P, Config
from ..evidence import Evidence
from ..http import Http
from ..util import write_json
from . import coding, github, linkedin, resume, web
from .base import Ctx, classify

TRUSTED_ORIGINS = ("github profile", "github social accounts", "github profile README", "seed")


def _seeds(cfg: Config, extra: list[str]) -> list[str]:
    seeds = list(extra) or list(cfg.seeds.get("seeds", []))
    person = cfg.applier_profile.get("person", {})
    if not extra:
        for k in ("github", "linkedin"):
            if person.get(k) and person[k] not in seeds:
                seeds.append(person[k])
    return seeds


def run(cfg: Config, extra_seeds: list[str] | None = None, only: set[str] | None = None) -> dict:
    http = Http(P.cache / "http", cfg.crawl.get("user_agent", "applier2-crawler/0.1"), min_interval=1.0)
    person = cfg.applier_profile.get("person", {})
    ident = {"logins": set(), "names": {n.lower() for n in cfg.seeds.get("names", [])} | ({person["name"].lower()} if person.get("name") else set()),
             "emails": {e.lower() for e in cfg.seeds.get("emails", [])} | ({person["email"].lower()} if person.get("email") else set())}
    ctx = Ctx(cfg=cfg, http=http, ident=ident)

    seeds = _seeds(cfg, extra_seeds or [])
    if not seeds:
        raise SystemExit("No seeds. Put your GitHub/LinkedIn/site in me/seeds.toml or pass --seed.")

    by_source: dict[str, list[Evidence]] = {}
    queue: deque = deque((s, "seed") for s in seeds)
    done_keys: set[tuple[str, str]] = set()
    done_platforms: set[str] = set()
    site_hosts: set[str] = set()

    def want(platform: str) -> bool:
        return only is None or platform in only or (platform in ("devto", "devpost", "huggingface", "web") and "web" in only) \
            or (platform in ("leetcode", "codeforces") and "coding" in only)

    while queue:
        url, origin = queue.popleft()
        platform, key = classify(url)
        if platform == "skip" or (platform, key.lower()) in done_keys:
            continue
        if origin != "seed":
            if not any(origin.startswith(t) for t in TRUSTED_ORIGINS) and origin not in site_hosts:
                continue
            if platform in done_platforms and platform != "web":
                continue
            if platform == "web" and origin not in ("github profile", "github social accounts", "github profile README"):
                continue  # personal sites only when the GitHub profile points at them
        done_keys.add((platform, key.lower()))
        if not want(platform):
            continue
        ctx.log(f"[{platform}] {key} (from {origin})")
        items: list[Evidence] = []
        before = len(ctx.discovered)
        if platform == "github":
            items = github.crawl(key, ctx)
        elif platform == "linkedin":
            items = linkedin.crawl(url if url.startswith("http") else f"https://www.linkedin.com/in/{key}/", ctx)
        elif platform == "leetcode":
            items = coding.leetcode(key, ctx)
        elif platform == "codeforces":
            items = coding.codeforces(key, ctx)
        elif platform == "devpost":
            items = web.devpost(key, ctx)
        elif platform == "devto":
            items = web.devto(key, ctx)
        elif platform == "huggingface":
            items = web.huggingface(key, ctx)
        elif platform == "web":
            items = web.crawl_site(url, ctx)
            ctx.accounts.setdefault("sites", []).append(url)
            for it in items:
                site_hosts.add(it.url)  # links found on the person's own site pages are trusted
        else:
            ctx.accounts[platform] = url  # known profile we can't read (X, Kaggle, CodeChef): recorded only
        done_platforms.add(platform)
        if items:
            src = items[0].source if platform != "web" else "web"
            by_source.setdefault(src, []).extend(items)
        for link, on in ctx.discovered[before:]:
            p, _ = classify(link)
            if p != "skip":
                queue.append((link, on))

    if only is None or "resume" in only:
        items = resume.crawl(cfg.base_resume)
        if items:
            by_source["resume"] = items
        else:
            ctx.notes.append(f"No base resume at {cfg.base_resume}")

    for src, items in by_source.items():
        dedup = {e.id: e for e in items}
        evmod.save(src, list(dedup.values()))
    summary = {"accounts": ctx.accounts, "notes": ctx.notes,
               "counts": {k: len(v) for k, v in by_source.items()},
               "identity": {"logins": sorted(ctx.ident["logins"]), "names": sorted(ctx.ident["names"]),
                            "emails_learned": len(ctx.ident["emails"])}}
    write_json(P.profile / "accounts.json", summary)
    return summary
