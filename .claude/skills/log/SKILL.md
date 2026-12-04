---
name: log
description: Turn the person's work-journal entries (from the Journal page or `journal --add`) into evidence, asking follow-ups where an entry is vague. Use when asked to "log my work", "process my journal", "add what I did today", or after they write journal entries.
---

# Journal entries → evidence (this machine's person only)

The Journal page (`python -m applier2 serve`, then http://127.0.0.1:8765/journal) saves the person's own words
to `me/journal/inbox.jsonl`. This skill turns new entries into evidence items in `me/evidence/journal.jsonl`
(kind `journal`). Nothing here leaves the machine; nothing from `me/` goes anywhere else.

If they tell you about their work directly in chat, first save it as an entry in their words:
`.venv/Scripts/python -m applier2 journal --add "<their text>" --link <url>`, then continue.

1. List what's waiting: `.venv/Scripts/python -m applier2 journal --list` (one JSON line per entry: id, text,
   links, skills and repos the taxonomy spotted).
2. For each entry, decide what it really says. Ask the person (one short batch of questions for all entries,
   not one per message) only where it matters for a hiring match:
   - What did they build, fix or learn, and what was their own part (vs the team's)?
   - Which tech, if they only said "the backend" or "the model"?
   - A link (PR, commit, repo, demo) if there's none. It's optional, but linked items count more.
   - Numbers only if they give them. Never estimate impact, scale, users or percentages.
   Use their answers; if they don't know or don't want to say, leave it out.
3. Write the items to a temp file in the session scratchpad and save them:
   `.venv/Scripts/python -m applier2 journal --save <entry id> <file>`. Format:
   `{"items": [{"title": "...", "text": "...", "url": "...", "date": "YYYY-MM-DD"}]}`.
   - One item per distinct piece of work (a feature, a fix, a thing learned). Usually 1-3 per entry.
   - `title`: short, like a resume line's subject ("Webhook retry with backoff in Leadflow"). <= 120 chars.
   - `text`: what they did, with what, and their part, in plain past tense, close to their words. <= 700 chars.
     Name the technologies as they said them; skills are tagged afterwards from `data/skills.toml`, so don't add tags.
   - `url`: only a link from that entry or one of their own crawled repos (the command rejects anything else).
   - `date` defaults to the entry's date.
   Entries that aren't evidence (a to-do, a feeling, someone else's work) → `journal --skip <id> --note "<why>"`.
4. Then `.venv/Scripts/python -m applier2 profile`, `index`, and `match` (or `run --no-crawl`). Say which skills
   moved and whether any role's score changed noticeably.

Rules: evidence or nothing. Journal items are self-reported, so they're scored below code and work history, and
journal items alone can't push a skill past "working". A skill from the journal goes on a resume only if it's on
the base resume, in `defendable_skills`, or the person confirms it.
