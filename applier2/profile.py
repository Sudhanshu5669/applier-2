"""Build the structured profile from evidence: skills with evidence-weighted strength, ranked
projects (resume projects linked to their repos), open-source work, experience, achievements.

Writes me/profile/profile.json (machine) and me/profile/profile.md (for you to read and correct).
Every number traces back to evidence ids.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict

import numpy as np

from . import evidence as evmod
from . import taxonomy
from .config import P, Config
from .util import parse_date, read_json, recency, slug, squash, today, truncate, write_json

TOY = re.compile(r"(qualif|assignment|tutorial|practice|submissions|mockups?|clone|hello|test-?repo|leetcode|"
                 r"neetcode|homework|lab\d*|exercise)", re.I)
# Journal entries are self-reported: each counts a little, and together they can't lift a skill past "working"
# (squash(JOURNAL_CAP, 2) ~ 0.39). A link to their own repo/PR counts more.
JOURNAL_W, JOURNAL_W_LINKED, JOURNAL_CAP = 0.25, 0.4, 1.0
TIERS = ((0.8, "expert"), (0.6, "strong"), (0.35, "working"), (0.0, "familiar"))


def tier(x: float) -> str:
    return next(name for cut, name in TIERS if x >= cut)


def _link_resume_projects(ev: list[dict], cfg: Config) -> dict[str, str]:
    """resume/linkedin project id -> github repo evidence id (by name, then by text similarity)."""
    repos = [e for e in ev if e["kind"] == "repo"]
    projs = [e for e in ev if e["kind"] == "project" and not e["parent"] and e["source"] in ("resume", "linkedin")]
    links: dict[str, str] = {}
    by_slug = {slug(r["title"]).replace("-", ""): r["id"] for r in repos}
    rest = []
    for p in projs:
        key = slug(p["title"]).replace("-", "")
        hit = by_slug.get(key) or next((rid for s, rid in by_slug.items() if key and (key in s or s in key) and len(min(key, s, key=len)) >= 5), None)
        if hit:
            links[p["id"]] = hit
        else:
            rest.append(p)
    if rest and repos:
        from .embed import Encoder
        enc = Encoder(cfg)
        readme = {e["parent"]: e["text"] for e in ev if e["kind"] == "readme"}
        rtexts = [r["text"] + " " + readme.get(r["id"], "")[:1500] for r in repos]
        rv = enc.encode(rtexts)
        pv = enc.encode([p["text"] for p in rest])
        sims = pv @ rv.T
        for i, p in enumerate(rest):
            j = int(np.argmax(sims[i]))
            if sims[i, j] >= 0.80:
                links[p["id"]] = repos[j]["id"]
    return links


def build(cfg: Config) -> dict:
    ev = evmod.load_all()
    if not ev:
        raise SystemExit("No evidence yet. Run: python -m applier2 crawl")
    by_id = {e["id"]: e for e in ev}
    defendable = {taxonomy.canonical(s) for s in cfg.defendable_skills} - {None}
    never = {taxonomy.canonical(s) for s in cfg.never_claim} - {None}
    links = _link_resume_projects(ev, cfg)
    linked_repos = set(links.values())

    # ---- skill strength ------------------------------------------------------------------------
    raw: dict[str, float] = defaultdict(float)
    contrib: dict[str, list[tuple[float, str]]] = defaultdict(list)
    signals: dict[str, dict] = defaultdict(lambda: defaultdict(float))

    def add(skill: str, amount: float, eid: str, signal: str):
        if amount <= 0 or not skill:
            return
        raw[skill] += amount
        contrib[skill].append((amount, eid))
        signals[skill][signal] += round(amount, 3)

    on_resume: set[str] = set()
    journal: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for e in ev:
        k, m, d = e["kind"], e.get("meta", {}), parse_date(e.get("date"))
        if k == "repo":
            mine = m.get("commits_mine", 0)
            if mine == 0 and m.get("fork"):
                continue
            rec = recency(d)
            size = min(1.0, (m.get("weight", 1.0)) / 3.0)
            share = max(0.3, m.get("share", 1.0))
            toy = 0.4 if TOY.search(e["title"]) or m.get("loc", 0) < 300 else 1.0
            base = rec * size * share * toy
            loc_total = max(1, m.get("loc", 0))
            for lang, share_l in m.get("lang_share", {}).items():
                lang_loc = share_l * loc_total
                add(lang, base * min(1.2, lang_loc / 2500), e["id"], "code")
            langs = set(m.get("lang_share", {}))
            for s in m.get("skills_code", []):
                if s not in langs:
                    add(s, 0.6 * base, e["id"], "code")
            for s in m.get("skills_text", []):
                add(s, 0.12 * base, e["id"], "readme")
        elif k == "oss_pr":
            merged = m.get("state") == "merged"
            w = (0.9 if merged else 0.35) * (1 + math.log1p(m.get("stars", 0)) / 5) * recency(d, 24)
            for s in e["skills"]:
                add(s, w, e["id"], "open_source")
        elif k == "experience" and e.get("meta", {}).get("bullet") or (k == "experience" and e["source"] == "linkedin"):
            rec = 1.0 if not d or "present" in (e.get("date") or "").lower() else recency(d, 24)
            for s in e["skills"]:
                add(s, 0.9 * rec, e["id"], "work")
        elif k == "project" and e.get("meta", {}).get("bullet"):
            for s in e["skills"]:
                add(s, 0.45, e["id"], "resume_project")
        elif k == "project" and e["source"] in ("devpost", "huggingface", "linkedin"):
            for s in e["skills"]:
                add(s, 0.4, e["id"], "project")
        elif k == "skill_claim":
            for s in e["skills"]:
                add(s, 0.35 if e["source"] == "resume" else 0.2, e["id"], "claimed")
                if e["source"] == "resume":
                    on_resume.add(s)
        elif k == "cp_stats":
            solved = (m.get("solved") or {}).get("All", 0)
            rating = m.get("rating") or (m.get("contest") or {}).get("rating") or 0
            add("Data Structures & Algorithms", min(2.0, solved / 120 + rating / 1500), e["id"], "competitive")
            for lang in m.get("languages", [])[:2]:
                c = taxonomy.canonical(lang.get("languageName", ""))
                if c:
                    add(c, min(0.6, lang.get("problemsSolved", 0) / 300), e["id"], "competitive")
        elif k == "journal":
            w = (JOURNAL_W_LINKED if m.get("linked") else JOURNAL_W) * recency(d, 12)
            for s in e["skills"]:
                journal[s].append((w, e["id"]))
        elif k in ("achievement", "article", "page", "readme", "commit_log"):
            for s in e["skills"]:
                add(s, 0.08, e["id"], k)

    for s, ws in journal.items():  # capped total per skill, credited to entries in order of weight
        left = JOURNAL_CAP
        for w, eid in sorted(ws, reverse=True):
            take = min(w, left)
            add(s, take, eid, "journal")
            left -= take
            if left <= 0:
                break

    for e in ev:  # skills named on resume bullets count as on the resume too
        if e["source"] == "resume":
            on_resume.update(e["skills"])

    skills = []
    cats = {s.name: s.cat for s in taxonomy.skills().values()}
    for s, r in raw.items():
        strength = round(squash(r, 2.0), 3)
        top = [eid for _, eid in sorted(contrib[s], reverse=True)[:6]]
        skills.append({"name": s, "cat": cats.get(s, "other"), "strength": strength, "tier": tier(strength),
                       "signals": {k: round(v, 2) for k, v in signals[s].items()}, "evidence": top,
                       "on_resume": s in on_resume, "defendable": s in defendable, "never_claim": s in never})
    skills.sort(key=lambda x: -x["strength"])

    # ---- projects --------------------------------------------------------------------------------
    resume_for_repo = {v: k for k, v in links.items()}
    projects = []
    for e in ev:
        m = e.get("meta", {})
        if e["kind"] == "repo":
            if m.get("fork") and m.get("commits_mine", 0) == 0:
                continue
            d = parse_date(e["date"])
            score = m.get("weight", 1.0) * (0.35 + 0.65 * recency(d, 18))
            if TOY.search(e["title"]) or m.get("loc", 0) < 300:
                score *= 0.4
            if e["id"] in linked_repos:
                score *= 1.4
            if m.get("pinned"):
                score *= 1.2
            projects.append({"key": e["id"], "title": e["title"], "url": e["url"], "score": round(score, 3),
                             "summary": truncate(e["text"], 400), "skills": m.get("skills_code", []) + m.get("skills_text", [])[:5],
                             "stars": m.get("stars", 0), "loc": m.get("loc", 0), "commits_mine": m.get("commits_mine", 0),
                             "first": m.get("first_commit", ""), "last": m.get("last_commit", ""),
                             "homepage": m.get("homepage", ""), "on_resume": e["id"] in linked_repos,
                             "resume_id": resume_for_repo.get(e["id"], ""), "source": "github"})
        elif e["kind"] == "project" and not e["parent"]:
            if e["id"] in links:
                continue  # represented by its repo
            score = 3.0 if e["source"] == "resume" else 2.0
            projects.append({"key": e["id"], "title": e["title"], "url": e.get("url", ""), "score": score,
                             "summary": truncate(e["text"], 400), "skills": e["skills"], "on_resume": e["source"] == "resume",
                             "resume_id": e["id"] if e["source"] == "resume" else "", "source": e["source"]})
    projects.sort(key=lambda p: -p["score"])

    # project key for every evidence id (used by the index to aggregate hits per project)
    project_of: dict[str, str] = {}
    for e in ev:
        pid = e["parent"] or e["id"]
        if e["kind"] in ("repo", "readme", "commit_log"):
            project_of[e["id"]] = e["parent"] or e["id"]
        elif e["kind"] == "project":
            project_of[e["id"]] = links.get(pid, pid)
        elif e["kind"] == "experience":
            project_of[e["id"]] = pid
        elif e["kind"] == "oss_pr":
            project_of[e["id"]] = e["id"]
        elif e["kind"] == "journal" and e["parent"]:
            project_of[e["id"]] = e["parent"]

    person = cfg.applier_profile.get("person", {})
    accounts = (read_json(P.profile / "accounts.json", {}) or {}).get("accounts", {})
    prof = {
        "generated": str(today()),
        "person": {k: person.get(k, "") for k in ("name", "location", "github", "linkedin", "graduation", "cgpa",
                                                  "current_role", "available_from")},
        "accounts": accounts,
        "skills": skills,
        "projects": projects,
        "open_source": [{"title": e["title"], "url": e["url"], "state": e["meta"].get("state"), "stars": e["meta"].get("stars", 0),
                         "date": e["date"], "id": e["id"]} for e in ev if e["kind"] == "oss_pr"],
        "experience": [{"title": e["title"], "text": e["text"], "date": e["date"], "id": e["id"], "source": e["source"]}
                       for e in ev if e["kind"] == "experience" and not e["parent"]],
        "achievements": [{"title": e["title"], "text": truncate(e["text"], 300), "id": e["id"]}
                         for e in ev if e["kind"] == "achievement"],
        "competitive": [{"title": e["title"], "text": e["text"], "url": e["url"]} for e in ev if e["kind"] == "cp_stats"],
        "education": [{"title": e["title"], "text": e["text"]} for e in ev if e["kind"] == "education"],
        "links": links,
        "project_of": project_of,
        "evidence_count": len(ev),
    }
    write_json(P.profile / "profile.json", prof)
    (P.profile / "profile.md").write_text(render_md(prof, by_id), encoding="utf-8")
    return prof


def render_md(p: dict, by_id: dict) -> str:
    L = [f"# Profile: {p['person'].get('name', '')}", "",
         f"_Built {p['generated']} from {p['evidence_count']} evidence items. Correct anything wrong at the source "
         f"(resume, README, LinkedIn capture) and rebuild; never edit this file by hand._", ""]
    if p["accounts"]:
        L += ["## Accounts found", ""] + [f"- **{k}**: {v}" for k, v in p["accounts"].items()] + [""]
    L += ["## Skills (strength from evidence)", "",
          "| Skill | Tier | Strength | On resume | Evidence |", "|---|---|---|---|---|"]
    for s in p["skills"][:60]:
        sig = ", ".join(f"{k} {v}" for k, v in sorted(s["signals"].items(), key=lambda x: -x[1])[:3])
        flag = "yes" if s["on_resume"] else ("**no** (defendable)" if s["defendable"] else "no")
        L.append(f"| {s['name']} | {s['tier']} | {s['strength']:.2f} | {flag} | {sig} |")
    L += ["", "## Projects (ranked by significance)", ""]
    for pr in p["projects"][:20]:
        tag = " · on resume" if pr["on_resume"] else ""
        L.append(f"- **{pr['title']}** ({pr['score']:.2f}{tag}) {pr['url']}  \n  {pr['summary']}")
    if p["open_source"]:
        L += ["", "## Open source", ""] + [f"- {o['title']} ({o['state']}, {o['stars']}★) {o['url']}" for o in p["open_source"]]
    if p["experience"]:
        L += ["", "## Experience", ""] + [f"- **{x['title']}** ({x['source']}): {truncate(x['text'], 300)}" for x in p["experience"]]
    if p["competitive"]:
        L += ["", "## Competitive programming", ""] + [f"- {c['text']}" for c in p["competitive"]]
    if p["achievements"]:
        L += ["", "## Achievements", ""] + [f"- {a['text']}" for a in p["achievements"]]
    hidden = [s for s in p["skills"] if not s["on_resume"] and s["strength"] >= 0.35 and s["cat"] not in ("concept",)]
    if hidden:
        L += ["", "## Strong in your code, missing from your resume", ""]
        for s in hidden[:15]:
            ids = [by_id[i]["title"] for i in s["evidence"][:3] if i in by_id]
            L.append(f"- **{s['name']}** ({s['tier']}): {', '.join(ids)}")
    return "\n".join(L) + "\n"
