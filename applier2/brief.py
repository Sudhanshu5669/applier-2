"""Turn a match pack into a readable brief (me/briefs/<company>-<role>.md).

This is the evidence-backed draft. /insights then adds what needs judgement and research:
how to approach the company, talking points, the outreach note.
"""

from __future__ import annotations

from .config import P
from .util import read_json, safe_name, slug, truncate


def find_pack(ref: str) -> dict:
    """ref: a job id, or a rank number from ranked.md."""
    if ref.isdigit():
        ranked = read_json(P.matches / "ranked.json", [])
        i = int(ref) - 1
        if not 0 <= i < len(ranked):
            raise SystemExit(f"rank {ref} is out of range (1-{len(ranked)})")
        ref = ranked[i]["id"]
    p = P.packs / f"{safe_name(ref)}.json"
    if not p.exists():
        raise SystemExit(f"no pack for {ref}; run: python -m applier2 match")
    return read_json(p)


def path_for(pack: dict):
    j = pack["job"]
    return P.briefs / f"{slug(j['company'], 30)}-{slug(j['title'], 40)}.md"


def render(pack: dict) -> str:
    j, s = pack["job"], pack["skills"]
    L = [f"# {j['company']}: {j['title']}", "",
         f"- **Match:** {pack['score']} / 100 (requirement coverage {pack['coverage']:.0%}, skill fit {pack['skill_fit']:.0%})",
         f"- **Where:** {j.get('location', '')} · {j.get('type', '')} · posted {j.get('posted') or 'n/a'}",
         f"- **Pay tier:** {j.get('tier', 0)} ({j.get('pay') or 'not published'})" + (" · **priority company**" if j.get("priority") else ""),
         f"- **Link:** {j.get('url', '')}",
         f"- **Job ID:** `{j['id']}`", ""]
    if j.get("page_says_closed"):
        L += ["> The posting page says it is not accepting applications. Check before spending time on it.", ""]
    if not pack["requirements"]:
        L += ["> No job description on file. Fetch it (WebFetch / Chrome), save it with "
              f"`python -m applier2 jobs --set {j['id']} <file>`, then rerun `match --job {j['id']}`.", ""]

    strong = sorted([r for r in pack["requirements"] if r["coverage"] >= 0.6], key=lambda r: -r["coverage"])
    weak = [r for r in pack["requirements"] if r["coverage"] < 0.35 and r["section"] in ("must", "resp", "other")]
    if strong:
        L += ["## Where you already fit", ""]
        for r in strong[:8]:
            e = r["evidence"][0] if r["evidence"] else None
            src = f" → **{e['title']}**" + (f" ({e['url']})" if e and e.get("url") else "") if e else ""
            L.append(f"- *{truncate(r['text'], 140)}*{src}")
        L.append("")
    L += ["## Gaps and how to cover them", ""]
    if s["missing"]:
        L.append("- **Missing skills (no evidence):** " + ", ".join(m["skill"] for m in s["missing"]))
    if s["thin_evidence"]:
        L.append("- **Thin evidence (claimed, little code):** " + ", ".join(f"{m['skill']} ({m['strength']})" for m in s["thin_evidence"])
                 + ". Be ready to defend these with a concrete story, or don't lead with them.")
    for r in weak[:6]:
        L.append(f"- *{truncate(r['text'], 140)}* (coverage {r['coverage']:.0%})")
    if not (s["missing"] or s["thin_evidence"] or weak):
        L.append("- Nothing significant.")
    L.append("")
    if pack.get("soft_requirements"):
        L += ["## Asked, not scored: have a story ready", "",
              "No evidence can show these, so they don't count in the score. Expect them in the interview.", ""]
        L += [f"- *{truncate(r['text'], 140)}*" for r in pack["soft_requirements"]]
        L.append("")
    if pack["lead_projects"]:
        L += ["## Projects to lead with", ""]
        for p in pack["lead_projects"][:3]:
            tag = "" if p.get("on_resume") else " · *not on your resume*"
            L.append(f"- **{p['title']}**{tag} {p.get('url', '')}")
            for c in p["covers"][:3]:
                L.append(f"  - answers: *{truncate(c, 120)}*")
        L.append("")
    rz = pack["resume"]
    L += ["## Resume plan", "",
          "- **Skills line, lead with:** " + (", ".join(rz["lead_with_skills"]) or "keep as is")]
    adds = [a for a in rz["skills_to_add"]]
    if adds:
        L.append("- **Skills the posting wants that your code shows but your resume omits:** "
                 + ", ".join(f"{a['skill']}{'' if a['defendable'] else ' (confirm you can defend it)'}" for a in adds))
    if rz["projects_not_on_resume"]:
        L.append("- **Consider swapping in:** " + ", ".join(p["title"] for p in rz["projects_not_on_resume"][:2])
                 + " (more relevant here than a current project; facts must come from the repo)")
    if rz["bullet_order"]:
        L += ["- **Bullet order (most relevant first):**"]
        for b in rz["bullet_order"][:6]:
            L.append(f"  1. {b['text']}  \n     ↳ *{truncate(b['best_requirement'], 100)}*")
    L += ["", "## Approach", "", "_Run `/insights` on this job to fill in: what the team builds, who to contact, "
          "talking points, and a short outreach note._", ""]
    return "\n".join(L)


def write(ref: str) -> str:
    pack = find_pack(ref)
    path = path_for(pack)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(pack), encoding="utf-8")
    return str(path)
