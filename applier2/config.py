"""Paths and settings. config.toml is shared (no personal data); me/ holds everything personal."""

from __future__ import annotations

import os
import subprocess
import tomllib
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ME = ROOT / "me"


@dataclass
class Config:
    raw: dict = field(default_factory=dict)

    # ---- sections -------------------------------------------------------------------------
    def section(self, name: str) -> dict:
        return self.raw.get(name, {})

    @property
    def crawl(self) -> dict:
        return self.section("crawl")

    @property
    def embed(self) -> dict:
        return self.section("embed")

    @property
    def store(self) -> dict:
        return self.section("store")

    @property
    def match(self) -> dict:
        return self.section("match")

    # ---- applier (the original repo: jobs, JDs, companies, base resume) -------------------
    @cached_property
    def applier_root(self) -> Path:
        p = Path(self.section("applier").get("root", "../applier/applier"))
        return (ROOT / p).resolve() if not p.is_absolute() else p

    @property
    def member_id(self) -> str:
        return self.section("me").get("member_id", "")

    @cached_property
    def applier_profile(self) -> dict:
        p = self.applier_root / self.section("applier").get("profile", "me/profile.toml")
        return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    @cached_property
    def team(self) -> dict:
        p = self.applier_root / "team.toml"
        return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    @property
    def member(self) -> dict:
        for m in self.team.get("members", []):
            if m.get("id") == self.member_id:
                return m
        return {}

    @property
    def base_resume(self) -> Path:
        return self.applier_root / self.section("applier").get("resume_tex", "me/resume.tex")

    # ---- personal inputs ---------------------------------------------------------------------
    @cached_property
    def seeds(self) -> dict:
        p = ME / "seeds.toml"
        return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    @cached_property
    def secrets(self) -> dict:
        p = ME / "secrets.toml"
        return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    @cached_property
    def github_token(self) -> str:
        tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or self.secrets.get("github_token", "")
        if tok:
            return tok
        try:
            r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
            return r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    @property
    def defendable_skills(self) -> list[str]:
        return self.applier_profile.get("resume", {}).get("defendable_skills", [])

    @property
    def never_claim(self) -> list[str]:
        return self.applier_profile.get("resume", {}).get("never_claim", [])


def load() -> Config:
    p = ROOT / "config.toml"
    return Config(tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {})


# Where things live under me/ (git-ignored).
class P:
    evidence = ME / "evidence"
    raw = ME / "raw"
    cache = ME / "cache"
    sources = ME / "sources"
    profile = ME / "profile"
    index = ME / "index"
    matches = ME / "matches"
    packs = ME / "matches" / "packs"
    briefs = ME / "briefs"
    resumes = ME / "resumes"
    repos = ME / "cache" / "repos"
    models = ROOT / "models"
    jd_cache = ROOT / "data" / "cache" / "jd"


def ensure_dirs() -> None:
    for d in (P.evidence, P.raw, P.cache, P.sources, P.profile, P.index, P.matches, P.packs,
              P.briefs, P.resumes, P.repos, P.models, P.jd_cache):
        d.mkdir(parents=True, exist_ok=True)
