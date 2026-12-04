"""Applier-2 command line.

    python -m applier2 run                       crawl -> profile -> jobs -> index -> match
    python -m applier2 crawl [--seed URL ...] [--only github,web,coding,linkedin,resume]
    python -m applier2 profile                   rebuild me/profile/profile.{json,md}
    python -m applier2 jobs [--refresh]          open roles from applier + their descriptions
    python -m applier2 jobs --set JOB_ID FILE    save a description you fetched by hand ("-" = stdin)
    python -m applier2 jds --todo                descriptions without a fresh LLM parse (for /parse-jds)
    python -m applier2 jds --save JOB_ID FILE    store an LLM parse ({"requirements": [{text, section}]}; "-" = stdin)
    python -m applier2 jds --api [--job JOB_ID]  parse the missing ones with the Anthropic API now
    python -m applier2 index [--backend B]       embed evidence + requirements into the vector store
    python -m applier2 match [--job JOB_ID]      score jobs, write packs and me/matches/ranked.md
    python -m applier2 dashboard                 write me/matches/dashboard.html (filter/sort all matches)
    python -m applier2 brief JOB_ID|RANK         write me/briefs/<company>-<role>.md
    python -m applier2 search "query" [--ns evidence|jobs] [-k N]
    python -m applier2 build-resume me/resumes/x.tex
    python -m applier2 status
"""

from __future__ import annotations

import argparse
import json
import sys

from . import config
from .config import P
from .util import read_json, safe_name, write_json


def _jobs(cfg, args):
    from . import jobs
    if getattr(args, "add", None):
        if not (args.company and args.title):
            raise SystemExit("--add needs --company and --title")
        print("added", jobs.add_extra(args.add, args.company, args.title, args.type, args.note)["id"])
    if getattr(args, "close", None):
        jobs.close_extra(args.close)
        print("closed", args.close)
    if args.set:
        jid, src = args.set
        text = sys.stdin.read() if src == "-" else open(src, encoding="utf-8").read()
        P.jd_cache.mkdir(parents=True, exist_ok=True)
        (P.jd_cache / f"{safe_name(jid)}.txt").write_text(text.strip(), encoding="utf-8")
        print(f"saved {len(text)} chars for {jid}")
        args.refresh = False
    got = jobs.sync(cfg, refresh=args.refresh)
    write_json(P.matches / "jobs.json", got)
    print(f"{len(got)} open roles fit {cfg.member_id}; {sum(1 for j in got if j['requirements'])} with a description")


def _jds(cfg, args):
    from . import jdparse
    jobs = read_json(P.matches / "jobs.json", []) or []
    if args.save:
        jid, src = args.save
        jd = P.jd_cache / f"{safe_name(jid)}.txt"
        if not jd.exists():
            raise SystemExit(f"no cached description for {jid}")
        raw = sys.stdin.read() if src == "-" else open(src, encoding="utf-8").read()
        reqs = jdparse.save(jid, jd.read_text(encoding="utf-8"), json.loads(raw), "skill")
        print(f"saved {len(reqs)} requirements for {jid}")
        return
    todo = []
    for j in jobs:
        jd = P.jd_cache / f"{safe_name(j['id'])}.txt"
        if (not args.job or j["id"] == args.job) and jd.exists() and not jdparse.load(j["id"], jd.read_text(encoding="utf-8")):
            todo.append((j, jd))
    if args.api:
        api = jdparse.ApiParser(cfg)
        api.on = True
        done = 0
        for n, (j, jd) in enumerate(todo, 1):
            got = api.parse(j["id"], j["title"], jd.read_text(encoding="utf-8"))
            done += bool(got)
            print(f"  [{n}/{len(todo)}] {j['company']} | {j['title']}: {len(got) if got else 'failed'}", file=sys.stderr)
            if not api.on:
                break
        print(f"parsed {done} of {len(todo)}" + (f"; stopped: {api.note}" if api.note else ""))
        if done:
            print("next: python -m applier2 jobs && python -m applier2 index && python -m applier2 match")
        return
    for j, jd in todo:
        print(f"{j['id']}	{jd}	{j['company']} | {j['title']}")
    print(f"{len(todo)} description(s) without a fresh LLM parse", file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="applier2", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("crawl")
    c.add_argument("--seed", action="append", default=[])
    c.add_argument("--only", default="")
    sub.add_parser("profile")
    j = sub.add_parser("jobs")
    j.add_argument("--refresh", action="store_true")
    j.add_argument("--set", nargs=2, metavar=("JOB_ID", "FILE"))
    j.add_argument("--add", metavar="URL", help="add a role applier doesn't list (with --company and --title)")
    j.add_argument("--company")
    j.add_argument("--title")
    j.add_argument("--type", default="intern")
    j.add_argument("--note", default="")
    j.add_argument("--close", metavar="JOB_ID", help="mark an added role closed")
    jd = sub.add_parser("jds")
    jd.add_argument("--todo", action="store_true")
    jd.add_argument("--save", nargs=2, metavar=("JOB_ID", "FILE"))
    jd.add_argument("--api", action="store_true")
    jd.add_argument("--job")
    i = sub.add_parser("index")
    i.add_argument("--backend")
    m = sub.add_parser("match")
    m.add_argument("--backend")
    m.add_argument("--job")
    sub.add_parser("dashboard")
    b = sub.add_parser("brief")
    b.add_argument("ref")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--ns", default="evidence")
    s.add_argument("-k", type=int, default=8)
    s.add_argument("--backend")
    r = sub.add_parser("run")
    r.add_argument("--no-crawl", action="store_true")
    r.add_argument("--backend")
    br = sub.add_parser("build-resume")
    br.add_argument("tex")
    sub.add_parser("status")
    jr = sub.add_parser("journal", help="work journal: list / add / save structured items / skip")
    jr.add_argument("--list", action="store_true", help="entries not yet turned into evidence")
    jr.add_argument("--all", action="store_true", help="with --list: every entry")
    jr.add_argument("--add", metavar="TEXT")
    jr.add_argument("--link", action="append", default=[])
    jr.add_argument("--save", nargs=2, metavar=("ENTRY_ID", "FILE"))
    jr.add_argument("--skip", metavar="ENTRY_ID")
    jr.add_argument("--note", default="")
    sv = sub.add_parser("serve", help="local UI: dashboard + journal page")
    sv.add_argument("--port", type=int, default=8765)
    ev = sub.add_parser("eval-search", help="does search get the reranker's best fact into the top 10? (per method)")
    ev.add_argument("--sample", type=int, default=150)
    ev.add_argument("--seed", type=int, default=7)
    ev.add_argument("--k", type=int, default=10, help="shortlist size handed to the reranker")
    args = ap.parse_args(argv)

    cfg = config.load()
    config.ensure_dirs()

    if args.cmd in ("crawl", "run") and not getattr(args, "no_crawl", False):
        from . import crawl
        only = set(x.strip() for x in getattr(args, "only", "").split(",") if x.strip()) or None
        summary = crawl.run(cfg, getattr(args, "seed", []), only)
        print(json.dumps({k: summary[k] for k in ("accounts", "counts", "notes")}, indent=2))
    if args.cmd in ("profile", "run"):
        from . import profile
        p = profile.build(cfg)
        print(f"profile: {len(p['skills'])} skills, {len(p['projects'])} projects -> {P.profile / 'profile.md'}")
    if args.cmd == "jds":
        _jds(cfg, args)
    if args.cmd == "jobs" or args.cmd == "run":
        if args.cmd == "run":
            args.set, args.refresh = None, False
        _jobs(cfg, args)
    if args.cmd in ("index", "run"):
        from . import index
        print("indexed", index.build(cfg, args.backend))
    if args.cmd in ("match", "run"):
        from . import match
        ranked = match.run(cfg, args.backend, getattr(args, "job", None))
        for n, x in enumerate([x for x in ranked if x["score"] is not None][:10], 1):
            print(f"{n:>2}. {x['score']:>5}  {x['company']} | {x['title']}  ({x['id']})")
        if not getattr(args, "job", None):
            from . import dashboard
            print(f"full table: {P.matches / 'ranked.md'}")
            print(f"dashboard: {dashboard.build(cfg)}")
    if args.cmd == "dashboard":
        from . import dashboard
        print(dashboard.build(cfg))
    if args.cmd == "brief":
        from . import brief
        print(brief.write(args.ref))
    if args.cmd == "search":
        from . import store
        from .embed import Encoder
        enc = Encoder(cfg)
        st = store.get(cfg, args.backend)
        hits = st.search(args.ns, args.query, enc.encode([args.query], query=True)[0], k=args.k)
        for h in hits:
            print(f"{h['dense']:.3f}  [{h.get('kind')}] {h.get('title', h.get('company', ''))}: {h['text'][:160]!r}")
    if args.cmd == "build-resume":
        from . import resume
        resume.build(args.tex)
    if args.cmd == "journal":
        from . import journal
        if args.add:
            e = journal.add(args.add, args.link)
            print(json.dumps({k: e[k] for k in ("id", "date", "links", "hints")}, indent=2, ensure_ascii=False))
        elif args.save:
            ids = journal.save_file(*args.save)
            print(f"saved {len(ids)} evidence item(s): {', '.join(ids)}")
        elif args.skip:
            journal.skip(args.skip, args.note)
            print(f"skipped {args.skip}")
        else:
            rows = [r for r in journal.entries() if args.all or r["status"] == "new"]
            for r in rows:
                h = journal.hints(r["text"], r["links"])
                print(json.dumps({"id": r["id"], "status": r["status"], "date": r["date"], "text": r["text"],
                                  "links": r["links"], "skills_seen": h["skills"], "repos_seen": h["repos"]},
                                 ensure_ascii=False))
            print(f"{len(rows)} entr{'y' if len(rows) == 1 else 'ies'}", file=sys.stderr)
    if args.cmd == "eval-search":
        from . import evalsearch
        print(evalsearch.report(evalsearch.run(cfg, args.sample, args.seed, args.k)))
    if args.cmd == "serve":
        from . import serve
        serve.run(cfg, args.port)
    if args.cmd == "status":
        prof = read_json(P.profile / "profile.json", {}) or {}
        ranked = read_json(P.matches / "ranked.json", []) or []
        acc = read_json(P.profile / "accounts.json", {}) or {}
        print(json.dumps({
            "store": cfg.store.get("backend", "local"), "embed_model": cfg.embed.get("model"),
            "accounts": acc.get("accounts", {}), "notes": acc.get("notes", []),
            "evidence_files": sorted(f.name for f in P.evidence.glob("*.jsonl")),
            "profile_built": prof.get("generated"), "skills": len(prof.get("skills", [])),
            "projects": len(prof.get("projects", [])), "jobs_matched": len(ranked),
            "jobs_without_description": [x["id"] for x in ranked if not x["has_jd"]],
            "github_token": bool(cfg.github_token)}, indent=2))


if __name__ == "__main__":
    main()
