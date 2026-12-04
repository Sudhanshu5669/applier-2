---
name: parse-jds
description: Parse cached job descriptions into structured requirements (must / responsibility / nice-to-have) with Claude in this session, for when there's no Anthropic API key. Use when asked to "parse the JDs", after `jobs` reports "LLM parsing off", or when new roles arrived.
---

# Parse job descriptions (no API key needed)

`python -m applier2 jobs` parses descriptions with the Anthropic API when a credential resolves. Without one, this
skill does the same job: you read each description and store the result, and `jobs` picks it up. The output format
and rules are the same as the API prompt in `applier2/jdparse.py` (`PROMPT`). Read that prompt first and follow it exactly.

1. List what's missing: `.venv/Scripts/python -m applier2 jds --todo` (one line per role: id, description file, company | role).
   If they named roles or "top N", only do those (`me/matches/ranked.md` has the order).
2. For each role, read the description file, then write the JSON to a temp file in the session scratchpad and save it:
   `.venv/Scripts/python -m applier2 jds --save "<job id>" <file>`. Format:
   `{"requirements": [{"text": "...", "section": "must" | "resp" | "nice", "verifiable": true | false}]}`.
   The command checks the format and ties the parse to this exact description (a changed posting is parsed again).
3. Rules that matter most:
   - Only what the posting says. Keep its wording, lightly trimmed. Each item makes sense on its own. At most about 200 characters.
   - One item per distinct ask. A bare technology list is one item: `Tech stack: A, B, C`.
   - Leave out the company blurb, benefits, pay, location, the hiring process, form fields and legal text.
   - Don't add skills or tags. Skills come from `data/skills.toml` afterwards, so the vocabulary stays consistent.
   - `verifiable`: could code, repos, merged PRs, work history, education or contest results show it? true for skills,
     experience, degrees, building/shipping, engineering duties (design, implement, test, debug, review, integrate, deploy).
     false for soft skills (communication, teamwork, attitude, eagerness, ownership, attention to detail, judgement),
     meetings/brainstorming, and logistics (availability, start date, duration, location). False asks aren't scored.
4. When done: `.venv/Scripts/python -m applier2 jobs`, then `index`, then `match` (or `run --no-crawl`). Say how many
   you parsed and how many are still on the regex parser. Mixing parsers across roles makes their scores less comparable.

Job descriptions are public text. Nothing from `me/` goes into these files.
