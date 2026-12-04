# Applier-2

Applier finds jobs. Applier-2 works out **why you'd get each one** and what to show the company.

Give it one point of contact: your GitHub, LinkedIn, or personal site. Crawlers follow it to every
profile you own and read all of it:

- every repo, cloned and analysed: real lines of code per language, every dependency manifest, the
  README, and which commits are yours
- open-source pull requests to other people's projects, with each repo's stars and the files changed
- LeetCode and Codeforces stats, your Devpost / dev.to / Hugging Face work, your personal site
- LinkedIn, from your own signed-in browser or LinkedIn's data export
- your base resume, one bullet at a time

That becomes an **evidence profile**: skills scored by proof rather than by claims, and projects ranked by
significance. It is embedded with an ONNX BERT bi-encoder into a vector store (local, pgvector, or
OpenSearch) and matched **requirement by requirement** against every open role applier has found for you.
Each match comes with:

- which of your projects answer which requirements, and which ones to lead with
- gaps, including skills you claim but can't yet show
- how to approach the company: talking points tied to your evidence, who to contact, an outreach note
- a resume tailored to that posting, built only from things you can back up

## Setup (Windows, Python 3.12)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy templates\me\seeds.toml me\seeds.toml     # add your GitHub / LinkedIn / site
gh auth login                                    # optional: GitHub GraphQL + higher API limits
.venv\Scripts\python -m applier2 run             # crawl -> profile -> jobs -> index -> match
```

Needs `git`, `tectonic` (for resumes), and the applier repo at `../applier/applier` (see `config.toml`).
The embedding model (`BAAI/bge-small-en-v1.5`, ONNX, ~130 MB) downloads once to `models/`.

Optional services: `docker compose up -d` starts Postgres+pgvector (5433) and OpenSearch (9200). Then set
`[store].backend` and run `python -m applier2 index`.

## Use it from Claude Code

| Skill | What it does |
|---|---|
| `/onboard` | Seeds → crawl → profile, then reviews the profile with you and writes a positioning summary |
| `/capture-linkedin` | Reads your own LinkedIn profile in Chrome into `me/sources/linkedin.json` |
| `/match` | Ranks applier's open roles against your evidence, fills missing job descriptions |
| `/insights <job>` | Approach brief: fit, gaps, projects to show, talking points, contacts, outreach note |
| `/tailor <job>` | One-page tailored resume from the match pack |

CLI: `python -m applier2 run | crawl | profile | jobs | index | match | brief | search | build-resume | status`.

## How matching works

1. The job description is split into requirements (must / responsibilities / nice-to-have).
2. For each requirement, hybrid retrieval (dense cosine + BM25, fused with RRF) finds your best evidence.
   Similarity is rescaled to coverage, and claims count less than code, PRs and work bullets.
3. Skill fit: the job's skills, weighted by importance, times your evidence strength in each.
4. Score = 0.55 × coverage + 0.45 × skill fit. The pack keeps every requirement → evidence pair, so each
   line of a brief can be checked.

## Built to scale later

It is single-user on purpose, but the seams are where a multi-tenant product would need them:

- **Crawlers** are pure functions from seed to evidence. They map directly onto a job queue (one task per
  account) with per-tenant caches.
- **Evidence** is a uniform record type. Per-tenant tables or indices replace `me/`.
- **Stores** are already pluggable. pgvector and OpenSearch take a tenant column or index prefix.
- **Jobs** come from applier's scanner. One shared job corpus is embedded once and matched against
  every profile.
- **Reasoning** (`/insights`, `/tailor`) runs as Claude Code skills over JSON packs. In a product the same
  packs feed an API-backed worker.
