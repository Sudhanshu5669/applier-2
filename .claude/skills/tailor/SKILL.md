---
name: tailor
description: Make a one-page resume tailored to one job from the evidence pack - reorder by relevance, use the posting's terms, swap in a more relevant GitHub project. Use when asked to tailor/make a resume for a job, or after /insights.
---

# Tailor a resume to one job (this machine's person only)

Base resume: applier's `me/resume.tex` (`config.toml` → `[applier]`). Output: `me/resumes/<company>-<role>.tex`
and `.pdf` here in Applier-2. Make resumes only for the person in applier's `me/profile.toml`.

1. Find the pack: `me/matches/packs/<job>.json` (run `python -m applier2 match --job <id>` if missing).
   Read its `resume` plan, `skills`, `lead_projects`, and the description at `jd_path`.
   If they aren't eligible (batch, years), say so and stop.
2. In applier, run `python scripts/build_resume.py --check`. If it fails, the base PDF was replaced by
   hand: stop and tell them to sync it there first (applier's `/tailor-resume` explains how).
3. Copy the base `.tex` to `me/resumes/<company-slug>-<role-slug>.tex` and edit:
   - **Skills line:** lead with `resume.lead_with_skills`. Add a skill from `skills_to_add` only if it is in
     `defendable_skills` (applier `me/profile.toml`) or they confirm it now. Never add `never_claim` items.
   - **Bullets:** reorder within each role/project by `resume.bullet_order`. You may reword a bullet into the
     posting's terms for the same work; never change numbers, scope, or who did what.
   - **Projects:** if `projects_not_on_resume` has one that fits clearly better than a current project, offer
     the swap. Write its bullets only from evidence (README, commit log, repo summary: stack, LOC, stars,
     dates), and mark them `% NEW from <repo url> - verify` in the .tex. Ask them to confirm each new bullet.
   - No summary/objective unless the posting asks. One page.
4. Build: `.venv/Scripts/python -m applier2 build-resume me/resumes/<file>.tex`. Fix and rebuild if it fails or
   spills past one page. Read the PDF to check it looks right.
5. Show a short diff: what moved up, what was reworded (old → new), what was swapped in, which new lines
   need their confirmation.
6. If they want it in applier's Sheet, say: copy the PDF and run applier's `/tailor-resume` flow for the
   `Resume:` cell (Applier-2 never writes to the Sheet or the applier repo).
