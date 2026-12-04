"""Local match dashboard: me/matches/dashboard.html from ranked.json + packs.

One self-contained HTML file (data embedded, opened from disk). It stays in me/ and is never
uploaded: the page template lives in templates/dashboard.html and holds nothing personal.
"""

from __future__ import annotations

import json
import re

from .config import P, ROOT, Config
from .util import read_json, safe_name

TEMPLATE = ROOT / "templates" / "dashboard.html"

CITIES = [("bengaluru", "Bengaluru"), ("bangalore", "Bengaluru"), ("hyderabad", "Hyderabad"),
          ("chennai", "Chennai"), ("pune", "Pune"), ("mumbai", "Mumbai"), ("gurugram", "Gurugram"),
          ("gurgaon", "Gurugram"), ("noida", "Noida"), ("delhi", "Delhi"), ("ahmedabad", "Ahmedabad"),
          ("kolkata", "Kolkata"), ("remote", "Remote")]


def _city(loc: str) -> str:
    low = (loc or "").lower()
    found = [name for key, name in CITIES if key in low]
    if not found:
        return "India" if "india" in low or not low.strip() else loc.split(",")[0].strip()[:24]
    uniq = list(dict.fromkeys(found))
    return uniq[0] if len(uniq) == 1 else f"{uniq[0]} +{len(uniq) - 1}"


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _job(r: dict) -> dict:
    pack = read_json(P.packs / f"{safe_name(r['id'])}.json", {}) or {}
    sk = pack.get("skills", {}) or {}
    reqs = []
    for q in pack.get("requirements", []):
        ev = (q.get("evidence") or [{}])[0]
        reqs.append({"t": _clip(q.get("text", ""), 220), "sec": q.get("section", "other"),
                     "cov": round(q.get("coverage", 0), 3),
                     "ev": {"ti": ev.get("title", ""), "u": ev.get("url", ""), "k": ev.get("kind", "")} if ev else None})
    return {
        "id": r["id"], "co": r["company"], "t": r["title"], "loc": _city(r.get("location", "")),
        "rawloc": r.get("location", ""), "url": r.get("url", ""),
        "s": r["score"], "cov": round(r.get("coverage") or 0, 3), "fit": round(r.get("skill_fit") or 0, 3),
        "tier": r.get("tier", 0), "type": "intern" if r.get("type") == "intern" else "fulltime",
        "jd": bool(r.get("has_jd")), "closed": bool(r.get("page_says_closed")), "prio": bool(r.get("priority")),
        "top": r.get("top_project", ""), "miss": r.get("missing", []),
        "thin": [x["skill"] for x in sk.get("thin_evidence", [])],
        "matched": [{"k": x["skill"], "imp": x.get("importance", 0), "str": x.get("strength", 0),
                     "res": x.get("on_resume", False)} for x in sk.get("matched", [])],
        "reqs": reqs,
        "soft": [_clip(q.get("text", ""), 220) for q in pack.get("soft_requirements", [])],
        "leads": [{"ti": x.get("title", ""), "u": x.get("url", ""), "res": x.get("on_resume", False),
                   "rel": round(x.get("relevance", 0), 3)} for x in pack.get("lead_projects", [])[:4]],
        "add": [x["skill"] for x in (pack.get("resume", {}) or {}).get("skills_to_add", [])],
    }


def build(cfg: Config) -> str:
    ranked = read_json(P.matches / "ranked.json", []) or []
    if not ranked:
        raise SystemExit("no matches yet: run `python -m applier2 match` first")
    data = {
        "jobs": [_job(r) for r in ranked],
        "w": {"cov": float(cfg.match.get("w_coverage", 0.55)), "fit": float(cfg.match.get("w_skills", 0.45))},
        "member": cfg.member_id,
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", blob, 1)
    out = P.matches / "dashboard.html"
    out.write_text(html, encoding="utf-8")
    return str(out)
