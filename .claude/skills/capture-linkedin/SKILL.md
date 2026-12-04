---
name: capture-linkedin
description: Read the person's own LinkedIn profile in their signed-in Chrome and save it to me/sources/linkedin.json for the crawler. Use when they ask to add/refresh LinkedIn, or onboarding says LinkedIn has no data.
---

# Capture your own LinkedIn profile

LinkedIn forbids crawlers, so this reads only the person's **own** profile, in their own browser, once.
Never open other people's profiles here, never send messages or invitations, never click Edit.

1. Load the Chrome tools (`claude-in-chrome` skill), open a new tab, go to their profile URL
   (`me/seeds.toml` or applier's `me/profile.toml` → `linkedin`).
2. Read the page text (`get_page_text`). For each section with a "Show all" link (Experience, Education,
   Skills, Projects, Honors & awards, Licenses & certifications), open its details page
   (`<profile>/details/experience/`, `/details/skills/`, `/details/projects/`, `/details/honors/`,
   `/details/certifications/`, `/details/education/`) and read it fully.
3. Optional, if they want: their last ~20 posts from `<profile>/recent-activity/all/` (text, date, link).
4. Write `me/sources/linkedin.json` exactly in this shape (omit what doesn't exist; copy text verbatim):

```json
{
  "url": "https://www.linkedin.com/in/<them>/",
  "captured": "YYYY-MM-DD",
  "headline": "", "about": "",
  "experience": [{"title": "", "company": "", "location": "", "start": "Mon YYYY", "end": "Mon YYYY or empty", "description": ""}],
  "education": [{"school": "", "degree": "", "start": "", "end": "", "notes": ""}],
  "skills": ["..."],
  "projects": [{"title": "", "description": "", "url": "", "start": "", "end": ""}],
  "honors": [{"title": "", "description": "", "date": ""}],
  "certifications": [{"name": "", "authority": "", "date": ""}],
  "posts": [{"text": "", "date": "", "url": ""}]
}
```

5. Close the tab. Run `.venv/Scripts/python -m applier2 crawl --only linkedin`, then `profile` and `index`.
6. Tell them what changed in `me/profile/profile.md` (new skills, experience, projects).
