"""Jobs come from applier: its scanner already finds open entry-level roles and decides who
they fit. Here we take the open roles that fit this member, fetch each description once (via
applier's own ATS client, cached in data/cache/jd/), and split it into requirements.
"""

from __future__ import annotations

import json
import re
import sys

from bs4 import BeautifulSoup

from . import jdparse, taxonomy
from .config import ME, P, Config
from .http import Http
from .util import clean_ws, safe_name

H_MUST = re.compile(r"(requirement|qualification|what you('| wi)ll need|what we('re| are) looking for|who you are|"
                    r"must[- ]have|you (should |must |will )?(have|bring)|minimum|basic|required|eligibility|"
                    r"about you|skills|what you('ll| will)? bring|^tech\b|technolog|ideal candidate|you are|we expect|competenc|look(ing)? for|tech stack|work with)", re.I)
H_NICE = re.compile(r"(preferred|nice[- ]to[- ]have|bonus|good[- ]to[- ]have|plus|desir|additional|extra credit)", re.I)
H_RESP = re.compile(r"(responsibilit|what you('| wi)ll (do|work)|the role|your role|in this role|day[- ]to[- ]day|"
                    r"what you'll be doing|job description|key (duties|areas)|the work|your impact|what you will)", re.I)
H_SKIP = re.compile(r"(about (us|the company|the team)|benefits|perks|why (join|work)|what we offer|equal opportunity|"
                    r"compensation|our values|life at|diversity|privacy|how to apply|our culture|who we are|"
                    r"accommodation|disclaimer|salary|employment type|interview process|hiring process|application)", re.I)
WEIGHT = {"must": 1.0, "resp": 0.7, "nice": 0.4, "other": 0.5}
# asks no evidence can show (regex parser only; the LLM parser flags these itself as verifiable=false)
SOFT = re.compile(r"(communicat|interpersonal|team ?player|eager|passion|enthusias|proactive|attitude|attention to detail|"
                  r"detail[- ]oriented|self[- ]?(starter|motivated)|\bmotivated\b|work ethic|curio|willing(ness)? to learn|"
                  r"learn quickly|quick learner|growth mindset|good judg|team meetings|brainstorm|fast[- ]paced|empathy|"
                  r"adaptab|availability|\bbe available|available (to|for) (start|join|work|the)|can start|start date|"
                  r"duration of|notice period|relocat|work from (the )?office|official communication)", re.I)
TEAM = re.compile(r"(collaborat|cross[- ]?(functional|disciplinary)|stakeholder|ownership|team ?work|work closely with)", re.I)
HARD = re.compile(r"(experience|degree|bachelor|master|b\.?tech|\byears?\b|proficien|knowledge of|familiar)", re.I)
ENG = re.compile(r"\b(design|implement|build|develop|architect|deploy|test|debug|code|ship|integrat|optimi[sz]e|automat)", re.I)


def verifiable(text: str, skills) -> bool:
    """False for soft or logistics asks that name no skill (the regex parser's stand-in for the LLM's flag).
    An ask that also names engineering work or a hard qualification stays ("collaborate to design X", "passionate
    engineer with a CS degree")."""
    if skills or ENG.search(text) or HARD.search(text):
        return True
    return not (SOFT.search(text) or TEAM.search(text))
CLOSED = re.compile(r"(not accepting (new )?applications|no longer (accepting|available|open)|position (has been )?(filled|closed)|"
                    r"job (is )?(no longer|not) available|this job has expired)", re.I)


def _applier_ats(cfg: Config):
    scripts = cfg.applier_root / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from applier import ats  # type: ignore  # noqa: E402  (the original applier package)
    return ats


EXTRA = ME / "jobs_extra.json"  # roles the person adds here that applier doesn't list (applier stays read-only)


def extra_jobs() -> list[dict]:
    return json.loads(EXTRA.read_text(encoding="utf-8")) if EXTRA.exists() else []


def add_extra(url: str, company: str, title: str, kind: str = "intern", note: str = "") -> dict:
    if not re.match(r"https?://", url):
        raise SystemExit("--add needs the job's http(s) URL")
    rows = [r for r in extra_jobs() if r["url"] != url]
    jid = f"extra:{re.sub(r'[^a-z0-9]+', '-', company.lower()).strip('-')}:"           f"{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40]}"
    rec = {"id": jid, "company": company, "title": title, "url": url, "type": kind, "status": "open",
           "first_seen": __import__("datetime").date.today().isoformat(), "note": note, "source": "applier2"}
    rows.append(rec)
    EXTRA.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return rec


def close_extra(jid: str) -> None:
    rows = extra_jobs()
    if not any(r["id"] == jid for r in rows):
        raise SystemExit(f"no added role {jid} (see {EXTRA})")
    for r in rows:
        if r["id"] == jid:
            r["status"] = "closed"
    EXTRA.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")


def open_jobs(cfg: Config) -> list[dict]:
    root = cfg.applier_root
    state = json.loads((root / "data" / "state" / "jobs.json").read_text(encoding="utf-8"))
    manual = json.loads((root / "data" / "manual_jobs.json").read_text(encoding="utf-8"))
    companies = {c["id"]: c for c in json.loads((root / "data" / "companies.json").read_text(encoding="utf-8"))}
    m = cfg.member
    prio = [re.compile(x, re.I) for x in m.get("priority_companies", [])]
    prefer = [re.compile(x, re.I) for x in m.get("prefer", [])]
    out = []
    for j in list(state.values()) + manual:
        if j.get("status", "open") != "open" or cfg.member_id not in (j.get("fits") or {}):
            continue
        c = companies.get(j.get("company_id"), {})
        out.append({**j, "tier": c.get("tier", 0), "pay": c.get("pay", ""), "company_tags": c.get("tags", []),
                    "company_notes": c.get("notes", ""), "careers": c.get("careers", ""), "startup": c.get("startup", False),
                    "priority": any(p.search(j["company"]) for p in prio),
                    "preferred_title": any(p.search(j["title"]) for p in prefer),
                    "_ats": c.get("ats")})
    seen = {j["id"] for j in out}
    for j in extra_jobs():  # added by the person here; they fit by definition
        if j.get("status", "open") == "open" and j["id"] not in seen:
            out.append({**j, "tier": 0, "pay": "", "company_tags": [], "company_notes": "", "careers": "",
                        "startup": False, "priority": any(p.search(j["company"]) for p in prio),
                        "preferred_title": any(p.search(j["title"]) for p in prefer), "_ats": None})
    return out


def _page_text(http: Http, url: str) -> str:
    r = http.get(url, ttl=30 * 86400, interval=1.5)
    if not r.ok or "html" not in r.headers.get("content-type", "html"):
        return ""
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        t.decompose()
    return clean_ws((soup.find("main") or soup.body or soup).get_text("\n", strip=True))


def description(cfg: Config, job: dict, http: Http, refresh: bool = False) -> str:
    path = P.jd_cache / f"{safe_name(job['id'])}.txt"
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    text = ""
    ats_cfg = job.get("_ats")
    if ats_cfg and not job["id"].startswith("manual:"):
        try:
            ats = _applier_ats(cfg)
            text = ats.describe(ats_cfg, dict(job)) or ""
            if not text:
                for j in ats.fetch(ats_cfg):
                    if j["id"] == job["id"]:
                        text = ats.describe(ats_cfg, {**job, **j}) or ""
                        break
        except Exception as e:  # board down, API changed: fall back to the page
            print(f"  {job['id']}: ATS describe failed ({e.__class__.__name__}); trying the page", file=sys.stderr)
    if len(text) < 200 and job.get("url"):
        page = _page_text(http, job["url"])
        if len(page) > len(text):
            text = page
    text = clean_ws(text)
    if CLOSED.search(text[:3000]):
        job["page_says_closed"] = True
        return ""
    if len(text) < 300:
        return ""  # a shell page (JS-rendered board): not worth caching; fill it with `jd --set`
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


ABOUT_ROLE = re.compile(r"^about (the |this )?(role|you|job|position|opportunity|internship|team you)", re.I)
STRICT_HINT = re.compile(r"(experience (in|with)|knowledge of|familiar|proficien|understanding of|ability to|hands[- ]on|"
                         r"exposure to|degree|\byears?\b|\byou (have|will|are|can|should)\b|\bmust\b|\bshould\b|"
                         r"\bbuild|\bdesign|\bdevelop|\bimplement|\bwrite\b)", re.I)


def _header(line: str, raw: str) -> str | None:
    """Section a header line opens (must/nice/resp/skip/other), or None if it isn't a header."""
    s = line.strip().rstrip(":").strip()
    if not 3 <= len(s) <= 70 or s.endswith((".", "!", "?")) or len(s.split()) > 8:
        return None
    shouty = s.isupper() or raw.strip().endswith(":") or raw.lstrip().startswith("#")
    if re.match(r"^about\b", s, re.I):
        return "resp" if ABOUT_ROLE.search(s) else "skip"
    if re.match(r"^why\b", s, re.I) or H_SKIP.search(s) and not H_MUST.search(s):
        return "skip"
    if H_NICE.search(s):
        return "nice"
    if H_RESP.search(s):
        return "resp"
    if H_MUST.search(s):
        return "must"
    return "other" if shouty else None   # an unknown header ("HUMANS AND AGENTS"): strict section


def is_list(text: str) -> bool:
    """'Everyday tools: GitHub, Postman, pgAdmin, Figma' — a list, not a requirement to match bullets on."""
    commas = text.count(",")
    return commas >= 3 and len(text.split()) / (commas + 1) < 3.5 or text.startswith("Tech stack:")


def requirements(text: str) -> list[dict]:
    section = "other"
    out, seen = [], set()
    stack: dict[str, list[str]] = {}
    text = text.replace("’", "'").replace("‘", "'")
    for raw in text.splitlines():
        line = raw.strip(" \t•·-*–—▪●◦.,;:>#")
        if not line:
            continue
        hdr = _header(line, raw)
        if hdr:
            section = hdr
            continue
        if section == "skip":
            continue
        parts = [line] if len(line) < 260 else re.split(r"(?<=[.;])\s+(?=[A-Z])", line)
        for p in parts:
            p = p.strip()
            sk = taxonomy.find_in_text(p)
            if len(p) < 25 and sk and section != "other":
                stack.setdefault(section, []).append(p)
                continue
            if len(p) < 25 or len(p) > 400:
                continue
            if section == "other" and not (sk or STRICT_HINT.search(p)):
                continue  # outside a requirements section: only lines that ask for something
            key = p.lower()[:80]
            if key in seen:
                continue
            seen.add(key)
            out.append({"text": p, "section": section, "weight": WEIGHT[section], "skills": sorted(sk),
                        "verifiable": verifiable(p, sk)})
    for sec, items in stack.items():
        p = "Tech stack: " + ", ".join(items)
        out.insert(0, {"text": p, "section": sec, "weight": max(WEIGHT[sec], 0.9), "skills": sorted(taxonomy.find_in_text(p)),
                       "verifiable": True})
    return out[:40]


def from_llm(items: list[dict]) -> list[dict]:
    """LLM-parsed requirements (see jdparse.py) in the same shape as requirements(); skills from the taxonomy."""
    out = []
    for r in items:
        w = WEIGHT[r["section"]]
        if r["text"].startswith("Tech stack:"):
            w = max(w, 0.9)
        out.append({"text": r["text"], "section": r["section"], "weight": w, "skills": sorted(taxonomy.find_in_text(r["text"])),
                    "verifiable": r.get("verifiable", True)})
    return out


def job_skills(reqs: list[dict], text: str) -> dict[str, float]:
    """skill -> importance (must 1.0, nice 0.5); skills only in the blurb count 0.3."""
    w: dict[str, float] = {}
    for r in reqs:
        for s in r["skills"]:
            w[s] = max(w.get(s, 0.0), 1.0 if r["section"] in ("must", "resp") else 0.5 if r["section"] == "nice" else 0.7)
    for s in taxonomy.find_in_text(text):
        w.setdefault(s, 0.3)
    return w


def sync(cfg: Config, refresh: bool = False, only: str | None = None) -> list[dict]:
    http = Http(P.cache / "http", cfg.crawl.get("user_agent", "applier2-crawler/0.1"))
    jobs = open_jobs(cfg)
    if only:
        jobs = [j for j in jobs if j["id"] == only]
    out = []
    api = jdparse.ApiParser(cfg)
    for i, j in enumerate(jobs, 1):
        text = description(cfg, j, http, refresh)
        reqs, how = [], "no description"
        if text:
            llm = jdparse.load(j["id"], text) or api.parse(j["id"], j["title"], text)
            reqs, how = (from_llm(llm), "LLM") if llm else (requirements(text), "regex")
        rec = {k: v for k, v in j.items() if not k.startswith("_")}
        rec["page_says_closed"] = j.get("page_says_closed", False)
        rec.update({"jd_chars": len(text), "requirements": reqs, "skills": job_skills(reqs, text) if text else {}})
        out.append(rec)
        print(f"  [{i}/{len(jobs)}] {j['company']} | {j['title']}: {len(text)} chars, {len(reqs)} requirements ({how})",
              file=sys.stderr, flush=True)
    if api.note:
        print(f"LLM parsing off this run: {api.note}. Unparsed descriptions use the regex parser; "
              f"/parse-jds can fill them without an API key.", file=sys.stderr)
    return out
