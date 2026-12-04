"""LLM parsing of a job description into structured requirements, cached next to the JD.

data/cache/jd/<job>.req.json = {"schema", "jd_sha", "parser", "requirements": [{"text", "section", "verifiable"}]}
It is used only while jd_sha matches the cached description (and schema is current), so a changed posting is parsed again.
"verifiable" is false for asks no evidence can show (soft skills, attitude, logistics); match.py leaves those out of coverage.
Two ways to fill it (config.toml [llm]):
  - Anthropic API: automatic during `jobs` when a credential resolves (ANTHROPIC_API_KEY or `ant auth login`)
  - the /parse-jds Claude Code skill: `jds --todo` lists what's missing, `jds --save ID FILE` stores one
Without either, jobs.py keeps its regex parser. Skills are always tagged from data/skills.toml afterwards,
so the LLM never invents skill names. Job descriptions are public text: nothing personal is sent.
"""

from __future__ import annotations

import json
import sys

from .config import P, Config
from .util import safe_name, sha1

SECTIONS = ("must", "resp", "nice")
SCHEMA_VERSION = 2

SCHEMA = {
    "type": "object",
    "properties": {
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "section": {"type": "string", "enum": list(SECTIONS)},
                               "verifiable": {"type": "boolean"}},
                "required": ["text", "section", "verifiable"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["requirements"],
    "additionalProperties": False,
}

PROMPT = """You turn a job posting into the list of things a candidate will be judged against.

Return every distinct requirement, each with a section:
- must: required qualifications, skills, experience, education ("what we look for", "requirements", "you have")
- resp: what the person will do in the role ("responsibilities", "what you'll do", "about the role")
- nice: preferred, bonus, or "good to have" qualifications

Rules:
- One item per distinct ask. Split a bullet only when it asks for unrelated things; keep closely related asks together.
- Keep the posting's own wording, lightly trimmed, and make each item understandable on its own (no "it", "this").
  At most about 200 characters per item.
- A bare list of technologies (a "tech stack" or "what you'll work with" list) becomes ONE item:
  "Tech stack: A, B, C", in the section it appears in (resp if it describes what you'll work with).
- Leave out: the company description and mission, benefits, pay, perks, location and logistics, the hiring
  process, application form fields, equal-opportunity and legal text.
- Never add anything the posting doesn't say. If it lists no clear requirements, return what it does ask for.

verifiable: could things a candidate can show (code, repositories, merged pull requests, work history, education,
competition results) demonstrate this ask?
- true: skills, languages, tools, experience, years, degrees, building or shipping things, engineering duties
  (design, implement, test, debug, review code, integrate APIs, deploy), problem solving with data structures.
- false: personality and soft skills (communication, teamwork, collaboration with teams, attitude, eagerness to learn,
  passion, ownership, attention to detail, good judgement, work style), meetings and brainstorming, and logistics
  (availability, start date, duration, location, schedule, notice period)."""


def _path(job_id: str):
    return P.jd_cache / f"{safe_name(job_id)}.req.json"


def jd_sha(text: str) -> str:
    return sha1(text.strip())


def load(job_id: str, text: str) -> list[dict] | None:
    """Cached LLM requirements for this exact description, or None."""
    p = _path(job_id)
    if not text or not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("schema") != SCHEMA_VERSION or d.get("jd_sha") != jd_sha(text):
        return None
    return d.get("requirements") or None


def validate(data) -> list[dict]:
    reqs = data.get("requirements") if isinstance(data, dict) else data
    if not isinstance(reqs, list):
        raise ValueError("expected {'requirements': [...]} or a list")
    out, seen = [], set()
    for r in reqs:
        t = " ".join(str(r.get("text", "")).split())
        s = r.get("section")
        if s not in SECTIONS:
            raise ValueError(f"bad section {s!r} for {t[:60]!r}: use one of {SECTIONS}")
        if len(t) < 8 or t.lower() in seen:
            continue
        seen.add(t.lower())
        out.append({"text": t[:400], "section": s, "verifiable": bool(r.get("verifiable", True))})
    if not out:
        raise ValueError("no requirements")
    return out[:40]


def save(job_id: str, text: str, data, parser: str) -> list[dict]:
    reqs = validate(data)
    P.jd_cache.mkdir(parents=True, exist_ok=True)
    _path(job_id).write_text(json.dumps({"schema": SCHEMA_VERSION, "job_id": job_id, "jd_sha": jd_sha(text), "parser": parser,
                                         "requirements": reqs}, ensure_ascii=False, indent=1), encoding="utf-8")
    return reqs


class ApiParser:
    """Parses with the Anthropic API; switches itself off for the run on the first credential error."""

    def __init__(self, cfg: Config):
        c = cfg.section("llm")
        self.on = bool(c.get("parse_jds", True))
        self.model = c.get("model", "claude-haiku-5-5")
        self.effort = c.get("effort", "low")
        self.client = None
        self.note = ""

    def _client(self):
        if self.client is None:
            import anthropic
            self.client = anthropic.Anthropic()
        return self.client

    def parse(self, job_id: str, title: str, text: str) -> list[dict] | None:
        if not self.on:
            return None
        try:
            import anthropic
        except ImportError:
            self.on, self.note = False, "anthropic SDK not installed (pip install anthropic)"
            return None
        try:
            resp = self._client().messages.create(
                model=self.model, max_tokens=8000, system=PROMPT,
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[{"role": "user", "content": f"Role: {title}\n\nPosting:\n{text}"}],
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            self.on, self.note = False, f"Anthropic API credential rejected ({e.__class__.__name__})"
            return None
        except anthropic.APIConnectionError:
            self.on, self.note = False, "Anthropic API unreachable"
            return None
        except anthropic.APIStatusError as e:
            print(f"  {job_id}: API error {e.status_code}; using the regex parser", file=sys.stderr)
            return None
        except TypeError as e:  # the SDK found no credential at all
            self.on, self.note = False, f"no Anthropic credential ({e}); set ANTHROPIC_API_KEY or run `ant auth login`"
            return None
        if resp.stop_reason != "end_turn":
            print(f"  {job_id}: stopped with {resp.stop_reason}; using the regex parser", file=sys.stderr)
            return None
        body = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            return save(job_id, text, json.loads(body), f"api:{self.model}")
        except ValueError as e:
            print(f"  {job_id}: unusable parse ({e}); using the regex parser", file=sys.stderr)
            return None
