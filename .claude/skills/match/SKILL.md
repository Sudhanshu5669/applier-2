---
name: match
description: Rank applier's open roles against the evidence profile and show the best fits. Use when asked "what should I apply to", "match me", "which jobs fit me best", or after a scan/profile change.
---

# Match open roles to the profile

1. `.venv/Scripts/python -m applier2 run --no-crawl` (profile → jobs → index → match). Run a full
   `run` (with crawl) only if the last crawl is over a week old (`me/profile/accounts.json` mtime) or
   they pushed new work.
2. **Fill missing descriptions** for roles worth it. `python -m applier2 status` lists jobs without a
   description. For priority companies, tier ≥ 2, or anything they ask about: WebFetch the job URL (or read
   it in Chrome if WebFetch gets an empty JS shell), save the description text to a scratch file, then
   `python -m applier2 jobs --set <JOB_ID> <file>` and `python -m applier2 match --job <JOB_ID>`.
   Skip ones whose page says the role is closed; tell them so (applier's scanner owns the Posting column).
3. Show the top 10 from `me/matches/ranked.md` as a short table: score, company, role, tier, the project to
   lead with, the biggest gap. Then 2-3 lines on patterns: what kind of role scores highest and why
   (cite the evidence), and which gap recurs most (worth a weekend project?).
4. Offer `/insights <rank or job id>` for any of them, and `/tailor` for the ones they'll apply to.

Scores are relative (coverage of each requirement by evidence + skill overlap), not a probability of an
offer. Say so if they ask what a number means.
