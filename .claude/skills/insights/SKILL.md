---
name: insights
description: Write an evidence-backed approach brief for one job - why you fit, gaps, which projects to show and how, talking points, who to contact, an outreach note. Use when asked "how should I approach <company>", "insights for <job>", "prep me for <role>", or after /match.
---

# Insights for one job

Input: a job id or a rank from `me/matches/ranked.md`.

1. `.venv/Scripts/python -m applier2 brief <ref>` → `me/briefs/<company>-<role>.md` (the draft: fit,
   gaps, projects to lead with, resume plan). Read it, the pack (`me/matches/packs/<job>.json`), the
   description (`jd_path` in the pack) and `me/profile/profile.json`.
2. **Research the company** (WebSearch / WebFetch, 4-6 lookups, recent first): what the team builds,
   their stack (engineering blog, GitHub org, job posts), recent launches/funding/news, how they
   interview (Glassdoor/LeetCode discuss/blogs; label as reported). Note anything in applier's
   `data/companies.json` entry (pay note, careers page).
3. **Fill the Approach section** of the brief (replace the placeholder), keeping the draft above it:
   - **What they're building and why it matters to this role** (3-4 lines, with links).
   - **Your angle**: the one-sentence story that connects their problem to your evidence.
   - **Talking points** (3-5): each = their need → your evidence (repo/PR/bullet URL) → the specific
     decision or trade-off you'd talk about. Pull real details from READMEs, commit logs and PR text in
     the pack; never invent numbers.
   - **Projects to show and how**: which repo/demo link goes in the application, what to point at
     (a file, a PR, a benchmark), and what to fix first if the README undersells it.
   - **Gaps, handled honestly**: for each must-have gap, either a transferable piece of evidence, a
     1-2 week mini-project that would close it, or "don't claim it".
   - **Who to contact**: roles to look for (team lead, recent hires from their college); suggest
     applier's `/referrals` for names. Don't look up private individuals here.
   - **Outreach note** (≤ 80 words) to a recruiter or engineer: specific, one evidence link, one ask.
   - **Interview prep**: 5 likely topics from the JD + their reported process, each mapped to what to revise.
4. Show a 6-line summary in chat with the brief's path. Offer `/tailor` for this job.

Rules: every claim about the person cites evidence from the pack/profile. Company facts cite a URL.
Pay is "reported" unless official. Emails/notes are drafts; never send anything.
