# Applier-2

Evidence-driven job matching for one person. From a single point of contact (GitHub, LinkedIn, a site)
crawlers find everything public about the person, turn it into evidence, build a profile, embed it
(ONNX BERT bi-encoder) into a vector store, and match it requirement by requirement against the open
roles that **applier** (`../applier/applier`) already finds. Skills turn the match packs into approach
briefs and tailored resumes.

**Start of a session:** read `HANDOFF.md` (local, git-ignored: it holds personal state). **Before you finish:** update it.

## Rules (do not break)

- **Privacy.** `me/` is personal and git-ignored: seeds, secrets, evidence, raw crawl cache, cloned repos,
  profile, matches, briefs, resumes. Never commit it, never copy it elsewhere, never upload it.
  `config.toml` and code hold nothing personal.
- **Evidence or nothing.** Every claim about the person in a brief or resume must trace to an evidence
  item (URL, repo, PR, resume line). Never invent numbers, scope, skills or titles. Skills go on a resume
  only if on the base resume, in `defendable_skills`, or confirmed by the person.
- **One person only.** Crawl only the person in applier's `me/profile.toml` and accounts reachable from
  their own profiles. No crawling other people. LinkedIn: only via `/capture-linkedin` (their own profile)
  or their data export.
- **applier is read-only from here.** Read its jobs, JDs, companies, team filters and base resume. Never
  write to the applier repo or the Sheet from Applier-2.
- **Polite crawling.** Cached HTTP with ETags, per-host delays, robots.txt for sites, a generic User-Agent
  (no personal details in requests).

## Pipeline

```
seeds ─► crawl (github: API + git clone · web · leetcode/codeforces · devpost/dev.to/HF · linkedin · resume)
journal page (serve) ─► me/journal/inbox.jsonl ─► /log ─► me/evidence/journal.jsonl (self-reported, capped)
      ─► me/evidence/*.jsonl ─► profile (skill strength, project ranking) ─► me/profile/profile.{json,md}
      ─► index (chunk → ONNX bge-small → store: local | pgvector | opensearch, hybrid dense+BM25F, RRF)
applier open roles ─► jobs (JD via applier's ATS client, cached; LLM-parsed into requirements, regex fallback)
      ─► match (per requirement: hybrid retrieve → cross-encoder rerank; + skill overlap) ─► me/matches/{ranked.md, packs/, dashboard.html}
      ─► brief / /insights (approach) · /tailor (resume)
```

## Layout

| Path | What |
|---|---|
| `config.toml` | applier path + member id, crawl limits, embedding model, store backend, match weights |
| `data/skills.toml` | Skill taxonomy: aliases (text), package names (manifests), file globs, extensions |
| `applier2/crawl/` | `github.py` (API + `gitlocal.py` clones), `web.py`, `coding.py`, `linkedin.py`, `resume.py`, frontier in `__init__.py` |
| `applier2/profile.py` | Evidence → skills with strength/tier/evidence ids, ranked projects, resume↔repo links |
| `applier2/embed.py` | ONNX encoder (downloads to `models/` once), embedding cache in `me/index/` |
| `applier2/store/` | `local.py` (SQLite+NumPy+BM25), `pg.py` (pgvector), `opensearch.py`; `bm25f.py` = the keyword side on every backend (title/skills/body fields) |
| `applier2/evalsearch.py` | `eval-search`: reranker judges every chunk for sampled asks, then checks each search method's top 10 (`me/index/eval_search.json`) |
| `applier2/jobs.py` | Open roles for `[me].member_id` from applier, JD fetch/cache, requirement parsing (regex fallback) |
| `applier2/jdparse.py` | LLM JD parsing: Anthropic API (`[llm]`) or `/parse-jds`; cached as `data/cache/jd/<job>.req.json`, tied to the JD's hash |
| `applier2/rerank.py` | ONNX cross-encoder (bge-reranker-base) scoring (requirement, evidence) pairs; cache in `me/index/rerank.sqlite` |
| `applier2/match.py` | Scoring, packs, ranked table |
| `applier2/dashboard.py` | `me/matches/dashboard.html` (fit map, filters, sortable table) from `templates/dashboard.html`; rebuilt after every full `match` |
| `applier2/journal.py` | Work journal: raw entries in `me/journal/inbox.jsonl`, `/log` saves them as `journal` evidence (links must be the entry's own or their repos') |
| `applier2/serve.py` | Local UI on 127.0.0.1:8765: dashboard at `/`, Journal page at `/journal` (`templates/journal.html`); stdlib, localhost-only |
| `applier2/brief.py`, `resume.py` | Brief draft; Tectonic resume build (one page, `me/` only) |
| `me/` | Everything personal (see Rules) |
| `data/cache/jd/` | Cached job descriptions (not personal; git-ignored) |

Commands: `.venv/Scripts/python -m applier2 <run|crawl|profile|jobs|jds|index|match|dashboard|brief|search|build-resume|status|journal|serve|eval-search>`.
Skills: `/onboard`, `/capture-linkedin`, `/match`, `/insights`, `/tailor`, `/parse-jds`, `/log`.

## Gotchas

- Python 3.12 venv in `.venv` (Windows: `.venv/Scripts/python`). Set `PYTHONIOENCODING=utf-8` when printing.
- No GitHub token → 60 API calls/hour. The crawler spends ~8 + one per external PR repo; repo content
  comes from clones in `me/cache/repos/`. A 403 rate limit is reported in crawl `notes`, not fatal.
- `sim_low`/`sim_high` in `config.toml` are tuned for bge-small (top-1 requirement similarity: median
  ~0.59, p95 ~0.69). Retune if you change the model: look at the percentiles across packs.
- pgvector/OpenSearch need Docker Desktop running and `docker compose up -d`. In Git Bash the docker CLI
  isn't on PATH: prepend `/c/Program Files/Docker/Docker/resources/bin`. The default is `backend = "pgvector"` (Docker must be running);
  switching needs only `python -m applier2 index --backend <b>` (then `match --backend <b>`).
- Coverage comes from the reranker (`[rerank]`), not cosine: `logit_low`/`logit_high` are its calibration. It runs about
  5 pairs/s on CPU (GPU if onnxruntime-gpu is installed); the first full `match` takes a while, re-runs only score
  new (requirement, evidence) pairs. Changing requirement text (a new LLM parse) means new pairs.
- LLM JD parsing needs `ANTHROPIC_API_KEY` or `ant auth login`; without it `jobs` says so and uses the regex parser
  (or run `/parse-jds`). Roles parsed different ways are less comparable: parse all or none when ranking.
- Requirements carry `verifiable`. Soft and logistics asks (no evidence can show them) are left out of coverage
  (`[match] soft_weight = 0`) and listed in the pack as `soft_requirements` (brief: "Asked, not scored"). The LLM sets
  the flag; the regex parser uses `SOFT`/`TEAM` phrases unless the ask names a skill, engineering verb or hard qualification.
- GPU: models run through `util.ort_session` (CUDA, then DirectML, then CPU). The venv has CPU onnxruntime; swap in
  `onnxruntime-directml` (or `onnxruntime-gpu`) to use the RTX 4050. Stop any running match first (DLLs are locked).
- Journal: no LLM in the UI (the person chose this). The page only saves their words and tags skills with the taxonomy;
  `/log` structures entries in a Claude Code session. Journal evidence is self-reported: trust 0.7 in coverage, and
  `JOURNAL_CAP` in profile.py keeps journal-only skills at "working" or below. A linked PR/repo counts more.
