"""Match open jobs to the profile, requirement by requirement, and write a context pack per job.

score = w_coverage * coverage + w_skills * skill_fit           (0-100)
  coverage   for each requirement: hybrid search (dense + BM25) fetches candidate evidence, a
             cross-encoder reranker (rerank.py) scores each (requirement, evidence) pair, and the best
             score rescaled between logit_low (nothing) and logit_high (fully covered) is the coverage.
             Without the reranker ([rerank] enabled = false) the best cosine between sim_low and sim_high is
             used. Either way the skill strength of skills it names wins if higher; averaged with
             must > responsibilities > nice weights
  skill_fit  the job's skills weighted by importance, times your evidence strength in each

A pack (me/matches/packs/<job>.json) holds everything /insights and /tailor need: requirement ->
evidence, skills matched / thin / missing, projects to lead with, and a bullet ordering.
"""

from __future__ import annotations

import sys
from collections import defaultdict

import numpy as np

from . import store as storemod
from .config import P, Config
from .embed import Encoder
from .rerank import Reranker
from .index import evidence_chunks
from .jobs import is_list
from .util import read_json, safe_name, slug, truncate, write_json

# Claims and bios are weaker proof than code, PRs and work bullets.
KIND_TRUST = {"skill_claim": 0.7, "journal": 0.7, "profile": 0.8, "page": 0.85, "commit_log": 0.9}
GENERIC = {"Backend": 0.3, "Frontend": 0.3, "Full-Stack": 0.3, "Agile": 0.2, "Git": 0.3, "REST APIs": 0.6,
           "Testing": 0.6, "Linux": 0.5, "Cloud": 0.5}


def _cal(x: float, lo: float, hi: float) -> float:
    return float(min(1.0, max(0.0, (x - lo) / (hi - lo))))


def run(cfg: Config, backend: str | None = None, only: str | None = None) -> list[dict]:
    prof = read_json(P.profile / "profile.json")
    jobs = read_json(P.matches / "jobs.json", [])
    if not prof or not jobs:
        raise SystemExit("Need a profile and jobs first: python -m applier2 profile && python -m applier2 jobs")
    if only:
        jobs = [j for j in jobs if j["id"] == only]
    enc, st, rr = Encoder(cfg), storemod.get(cfg, backend), Reranker(cfg)
    if st.count("evidence") == 0:
        raise SystemExit("The vector store is empty: python -m applier2 index")
    lo, hi = float(cfg.embed.get("sim_low", 0.5)), float(cfg.embed.get("sim_high", 0.78))
    k = rr.candidates if rr.enabled else int(cfg.match.get("evidence_per_requirement", 5))
    w_cov, w_sk = float(cfg.match.get("w_coverage", 0.55)), float(cfg.match.get("w_skills", 0.45))
    soft_w = float(cfg.match.get("soft_weight", 0.0))  # unverifiable asks: 0 = not scored (listed in the pack only)

    strength = {s["name"]: s for s in prof["skills"]}
    projects = {p["key"]: p for p in prof["projects"]}
    exp_titles = {x["id"]: x["title"] for x in prof["experience"]}
    defendable = {s["name"] for s in prof["skills"] if s["defendable"]}

    # resume bullets, for ordering suggestions
    bullets = [c for c in evidence_chunks() if c["source"] == "resume" and c["bullet"]]
    bvec = enc.encode([b["text"] for b in bullets]) if bullets else np.zeros((0, 1))

    all_reqs = [(ji, r) for ji, j in enumerate(jobs) for r in j.get("requirements", [])]
    rvec = enc.encode([r["text"] for _, r in all_reqs], query=True) if all_reqs else np.zeros((0, 1))
    rvec_by_job: dict[int, list] = defaultdict(list)
    for (ji, r), v in zip(all_reqs, rvec):
        rvec_by_job[ji].append((r, v))

    ranked = []
    for ji, job in enumerate(jobs):
        reqs = rvec_by_job.get(ji, [])
        sectioned = any(r["section"] in ("must", "resp") for r, _ in reqs)
        req_out, soft_out, cov_num, cov_den = [], [], 0.0, 0.0
        proj_score: dict[str, float] = defaultdict(float)
        proj_reqs: dict[str, list[str]] = defaultdict(list)
        for n, (r, v) in enumerate(reqs, 1):
            w_r = r["weight"]
            if not r.get("verifiable", True):
                if soft_w <= 0:
                    soft_out.append({"text": r["text"], "section": r["section"]})
                    continue
                w_r *= soft_w
            hits = st.search("evidence", r["text"], v, k=k)
            if rr.enabled and hits and (r["section"] != "other" or not sectioned):
                for h, x in zip(hits, rr.scores(r["text"], [h["text"] for h in hits])):
                    h["rerank"], h["rel"] = round(x, 3), rr.calibrate(x)
                hits.sort(key=lambda h: -h["rel"])
            else:  # bi-encoder only; +0.02 when the top keyword (BM25) hit is also this one
                for h in hits:
                    h["rel"] = _cal(h["dense"] + (0.02 if h.get("lex_rank") == 0 else 0.0), lo, hi)
            c_dense = max((h["rel"] * KIND_TRUST.get(h["kind"], 1.0) for h in hits), default=0.0)
            sk = [strength[s]["strength"] for s in r["skills"] if s in strength]
            c_skill = (sum(sk) / len(r["skills"])) if r["skills"] else 0.0
            c = max(c_dense, c_skill)
            cov_num += w_r * c
            cov_den += w_r
            for h in hits[:10]:  # project credit from the best 10, however many were reranked
                if h["rel"] > 0 and (r["section"] != "other" or not sectioned):
                    key = h.get("project") or h["evidence_id"]
                    proj_score[key] += w_r * h["rel"]
                    if r["text"] not in proj_reqs[key]:
                        proj_reqs[key].append(r["text"])
            req_out.append({"text": r["text"], "section": r["section"], "skills": r["skills"], "coverage": round(c, 3),
                            "verifiable": r.get("verifiable", True),
                            "evidence": [{"title": h["title"], "kind": h["kind"], "source": h["source"], "url": h.get("url", ""),
                                          "text": truncate(h["text"], 300), "sim": round(h["dense"], 3),
                                          "rerank": h.get("rerank"), "rel": round(h["rel"], 3),
                                          "evidence_id": h["evidence_id"]} for h in hits[:3]]})
        coverage = cov_num / cov_den if cov_den else 0.0

        js = job.get("skills", {})
        num = den = 0.0
        matched, thin, missing = [], [], []
        for s, w in js.items():
            w = w * GENERIC.get(s, 1.0)
            st_s = strength.get(s, {}).get("strength", 0.0)
            num += w * st_s
            den += w
            entry = {"skill": s, "importance": round(w, 2), "strength": round(st_s, 2),
                     "on_resume": strength.get(s, {}).get("on_resume", False)}
            if st_s >= 0.35:
                matched.append(entry)
            elif st_s >= 0.15:
                thin.append(entry)
            elif w >= 0.5:
                missing.append(entry)
        skill_fit = num / den if den else 0.0
        has_jd = bool(reqs)
        if not has_jd:
            score = None
        elif cov_den:
            score = round(100 * (w_cov * coverage + w_sk * skill_fit), 1)
        else:  # every ask is soft: nothing to cover, so skill fit alone
            score = round(100 * skill_fit, 1)

        # projects to lead with: relevance x significance
        lead = []
        for key, sc in sorted(proj_score.items(), key=lambda x: -x[1]):
            p = projects.get(key)
            if p:
                if p.get("loc", 1000) < 300 and not p["on_resume"]:
                    continue  # docs-only or tiny repos are not what you lead with
                sig = min(1.0, p["score"] / 5.0)
                lead.append({"key": key, "title": p["title"], "url": p["url"], "on_resume": p["on_resume"],
                             "relevance": round(sc * (0.15 + 0.85 * sig), 3), "covers": proj_reqs[key][:4],
                             "summary": p["summary"]})
            elif key in exp_titles:
                lead.append({"key": key, "title": exp_titles[key], "url": "", "on_resume": True, "kind": "experience",
                             "relevance": round(sc, 3), "covers": proj_reqs[key][:4]})
        lead.sort(key=lambda x: -x["relevance"])

        # resume bullets ordered by relevance to this job
        order = []
        hard = [(r, v) for r, v in reqs if r.get("verifiable", True)] or reqs
        breqs = [(r, v) for r, v in hard if r["section"] != "nice" and not is_list(r["text"])] or hard
        if len(bullets) and breqs:
            R = np.vstack([v for _, v in breqs])
            W = np.array([r["weight"] for r, _ in breqs])
            sims = (bvec @ R.T) * W
            top2 = np.sort(sims, axis=1)[:, -2:].mean(axis=1)   # a bullet that answers two asks beats one lucky hit
            for b, s, row in zip(bullets, top2, sims):
                order.append({"evidence_id": b["evidence_id"], "group": b["title"], "text": truncate(b["text"].split(": ", 1)[-1], 160),
                              "relevance": round(float(s), 3), "best_requirement": breqs[int(np.argmax(row))][0]["text"][:120]})
            order.sort(key=lambda x: -x["relevance"])

        lead_skills = sorted((m for m in matched if m["on_resume"] or m["skill"] in defendable),
                             key=lambda m: -(m["importance"] * m["strength"]))
        add_skills = [m for m in matched if not m["on_resume"]]
        pack = {"job": {k2: job.get(k2) for k2 in ("id", "company", "company_id", "title", "location", "url", "type", "posted",
                                                   "tier", "pay", "priority", "preferred_title", "fits", "company_notes",
                                                   "careers", "startup", "jd_chars", "page_says_closed")},
                "score": score, "coverage": round(coverage, 3), "skill_fit": round(skill_fit, 3),
                "requirements": req_out,
                "soft_requirements": soft_out,
                "skills": {"matched": matched, "thin_evidence": thin, "missing": missing},
                "lead_projects": lead[:5],
                "resume": {"lead_with_skills": [m["skill"] for m in lead_skills][:12],
                           "skills_to_add": [{"skill": m["skill"], "defendable": m["skill"] in defendable,
                                              "evidence": strength.get(m["skill"], {}).get("evidence", [])[:3]} for m in add_skills],
                           "bullet_order": order,
                           "projects_not_on_resume": [p for p in lead[:5] if not p.get("on_resume")]},
                "jd_path": str(P.jd_cache / f"{safe_name(job['id'])}.txt")}
        write_json(P.packs / f"{safe_name(job['id'])}.json", pack)
        print(f"  [{ji + 1}/{len(jobs)}] {job['company']} | {job['title'][:50]}: {score}", file=sys.stderr, flush=True)
        ranked.append({"id": job["id"], "company": job["company"], "title": job["title"], "location": job.get("location", ""),
                       "url": job.get("url", ""), "score": score, "coverage": round(coverage, 3),
                       "skill_fit": round(skill_fit, 3), "tier": job.get("tier", 0), "priority": job.get("priority", False),
                       "type": job.get("type", ""), "has_jd": has_jd, "page_says_closed": job.get("page_says_closed", False),
                       "top_project": lead[0]["title"] if lead else "",
                       "missing": [m["skill"] for m in missing][:5]})
        print(f"  {job['company']} | {job['title']}: {score}", file=sys.stderr, flush=True)

    if only:
        return ranked
    ranked.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0)))
    write_json(P.matches / "ranked.json", ranked)
    (P.matches / "ranked.md").write_text(render(ranked), encoding="utf-8")
    return ranked


def render(ranked: list[dict]) -> str:
    L = ["# Matches", "", "Score = requirement coverage by your evidence + skill overlap (0-100). "
         "★ = priority company. Tier: 3 = ₹35 LPA+, 2 = ₹20-35, 1 = ₹12-20 (reported).", "",
         "| # | Score | Company | Role | Tier | Lead with | Missing | Job ID |", "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(ranked, 1):
        sc = f"{r['score']:.0f}" if r["score"] is not None else "no JD"
        star = "★ " if r["priority"] else ""
        L.append(f"| {i} | {sc} | {star}{r['company']} | [{r['title']}]({r['url']}) | {r['tier']} | {r['top_project']} | "
                 f"{', '.join(r['missing'])} | `{r['id']}` |")
    return "\n".join(L) + "\n"
