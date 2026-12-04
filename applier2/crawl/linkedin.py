"""LinkedIn, from what the person gives us (LinkedIn blocks crawlers and forbids scraping).

Two inputs, either or both, under me/sources/:
  linkedin.json            written by the /capture-linkedin skill (Claude in Chrome reads your
                           own profile while you're signed in)
  linkedin-export/*.csv    LinkedIn's official data export (Settings -> Data privacy -> Get a
                           copy of your data), unzipped
"""

from __future__ import annotations

import csv
import json

from .. import taxonomy
from ..config import P
from ..evidence import Evidence
from ..util import slug, truncate
from .base import Ctx


def _csv(name: str) -> list[dict]:
    p = P.sources / "linkedin-export" / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _from_export() -> dict:
    prof = (_csv("Profile.csv") or [{}])[0]
    if not prof and not _csv("Positions.csv"):
        return {}
    return {
        "headline": prof.get("Headline", ""), "about": prof.get("Summary", ""),
        "experience": [{"title": r.get("Title", ""), "company": r.get("Company Name", ""), "location": r.get("Location", ""),
                        "start": r.get("Started On", ""), "end": r.get("Finished On", ""), "description": r.get("Description", "")}
                       for r in _csv("Positions.csv")],
        "education": [{"school": r.get("School Name", ""), "degree": r.get("Degree Name", ""), "start": r.get("Start Date", ""),
                       "end": r.get("End Date", ""), "notes": r.get("Notes", "")} for r in _csv("Education.csv")],
        "skills": [r.get("Name", "") for r in _csv("Skills.csv")],
        "projects": [{"title": r.get("Title", ""), "description": r.get("Description", ""), "url": r.get("Url", ""),
                      "start": r.get("Started On", ""), "end": r.get("Finished On", "")} for r in _csv("Projects.csv")],
        "certifications": [{"name": r.get("Name", ""), "authority": r.get("Authority", ""), "date": r.get("Started On", "")}
                           for r in _csv("Certifications.csv")],
        "honors": [{"title": r.get("Title", ""), "description": r.get("Description", ""), "date": r.get("Issued On", "")}
                   for r in _csv("Honors.csv")],
    }


def crawl(profile_url: str, ctx: Ctx) -> list[Evidence]:
    ctx.accounts["linkedin"] = profile_url
    data: dict = {}
    cap = P.sources / "linkedin.json"
    if cap.exists():
        data = json.loads(cap.read_text(encoding="utf-8"))
    exp = _from_export()
    for k, v in exp.items():  # the export fills whatever the capture lacks
        if v and not data.get(k):
            data[k] = v
    if not data:
        ctx.notes.append("LinkedIn: no data yet. Run /capture-linkedin, or unzip LinkedIn's data export into "
                         "me/sources/linkedin-export/.")
        return []

    url = data.get("url") or profile_url
    ev: list[Evidence] = []
    about = " ".join(x for x in (data.get("headline", ""), data.get("about", "")) if x)
    if about:
        ev.append(Evidence(id="linkedin:profile", source="linkedin", kind="profile", title="LinkedIn headline and about",
                           text=about, url=url, skills=sorted(taxonomy.find_in_text(about))))
    for x in data.get("experience", []):
        text = f"{x.get('title', '')} at {x.get('company', '')} ({x.get('start', '')} to {x.get('end') or 'present'}). {x.get('description', '')}"
        ev.append(Evidence(id=f"linkedin:experience:{slug(x.get('company', '') + '-' + x.get('title', ''))}", source="linkedin",
                           kind="experience", title=f"{x.get('title', '')}, {x.get('company', '')}", text=text, url=url,
                           date=x.get("end") or x.get("start", ""), skills=sorted(taxonomy.find_in_text(text)),
                           meta={k: x.get(k, "") for k in ("company", "title", "start", "end", "location")}))
    for x in data.get("projects", []):
        text = f"{x.get('title', '')}: {x.get('description', '')}"
        ev.append(Evidence(id=f"linkedin:project:{slug(x.get('title', ''))}", source="linkedin", kind="project",
                           title=x.get("title", ""), text=text, url=x.get("url") or url, date=x.get("end") or x.get("start", ""),
                           skills=sorted(taxonomy.find_in_text(text))))
    for x in data.get("education", []):
        text = f"{x.get('degree', '')}, {x.get('school', '')} ({x.get('start', '')} to {x.get('end', '')}). {x.get('notes', '')}"
        ev.append(Evidence(id=f"linkedin:education:{slug(x.get('school', ''))}", source="linkedin", kind="education",
                           title=x.get("school", ""), text=text, url=url, date=x.get("end", "")))
    for x in data.get("honors", []) + data.get("certifications", []):
        title = x.get("title") or x.get("name", "")
        text = f"{title}. {x.get('authority', '')} {x.get('description', '')}".strip()
        ev.append(Evidence(id=f"linkedin:achievement:{slug(title)}", source="linkedin", kind="achievement", title=title,
                           text=text, url=url, date=x.get("date", "")))
    if data.get("skills"):
        names = [s for s in data["skills"] if s]
        ev.append(Evidence(id="linkedin:skills", source="linkedin", kind="skill_claim", title="LinkedIn skills",
                           text="Skills listed on LinkedIn: " + ", ".join(names), url=url,
                           skills=sorted({c for s in names if (c := taxonomy.canonical(s))})))
    for x in data.get("posts", [])[:30]:
        text = x.get("text", "")
        if len(text) > 100:
            ev.append(Evidence(id=f"linkedin:post:{slug(text[:40])}", source="linkedin", kind="article",
                               title=truncate(text, 80), text=truncate(text, 3000), url=x.get("url") or url,
                               date=x.get("date", ""), skills=sorted(taxonomy.find_in_text(text))))
    return ev
