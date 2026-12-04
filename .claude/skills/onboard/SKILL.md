---
name: onboard
description: Set up Applier-2 for the person on this machine - take one point of contact (GitHub, LinkedIn, a site), crawl everything reachable from it, build the evidence profile, and review it with them. Use on first run, or when they say "rebuild my profile" / "recrawl me".
---

# Onboard (build the evidence profile)

Applier-2 serves one person: the one in applier's `me/profile.toml` (`config.toml` → `[applier]`).

1. **Seeds.** If `me/seeds.toml` is missing, copy `templates/me/seeds.toml` there. Ask for at least one
   point of contact (GitHub, LinkedIn, personal site, Devpost, LeetCode...). One is enough: the crawler
   follows links from their GitHub profile, social accounts, profile README and personal site. Add any
   git author names/emails they've committed under (helps attribute commits).
2. **GitHub token (recommended).** Without one the API allows 60 requests/hour; repo content comes from
   `git clone` and costs nothing, but pinned repos and the contribution calendar need GraphQL. Suggest
   `! gh auth login` (the crawler reads `gh auth token`), or `GITHUB_TOKEN`, or `me/secrets.toml`
   (`github_token = "..."`). Never print or commit a token.
3. **LinkedIn.** LinkedIn can't be crawled. Offer `/capture-linkedin` (reads their own profile in Chrome
   while they're signed in), or ask them to unzip LinkedIn's data export into `me/sources/linkedin-export/`.
4. **Crawl and build:** `.venv/Scripts/python -m applier2 crawl`, then `python -m applier2 profile`.
   Show the `notes` from the crawl output (rate limits, missing LinkedIn data, unreadable accounts).
5. **Review `me/profile/profile.md` with them.** Ask with AskUserQuestion, a few at a time:
   - Accounts found: are they all theirs? (A wrong account means a wrong identity: remove its seed / fix
     `names`/`emails`, and delete its `me/evidence/<source>.jsonl`.)
   - "Strong in your code, missing from your resume": which can they defend in a 30-minute interview?
     Tell them to add those to `defendable_skills` in applier's `me/profile.toml` (that file is theirs;
     edit it only if they ask you to).
   - Skills claimed on the resume with thin evidence (strength < 0.3): can they back each with a story?
   - Projects: is the ranking right? Anything private or unpublished that should be known (add it to the
     resume or a LinkedIn capture; Applier-2 only knows what it can read)?
6. **Write `me/profile/summary.md`**: a one-page positioning of the person from `profile.json`: who they are
   in one line, 3 themes their evidence supports (each with 2-3 evidence links), what kinds of roles fit
   best and why, and honest gaps. Every claim must point at evidence; no adjectives without proof.
7. **Index and match:** `python -m applier2 index`, then `/match`.
