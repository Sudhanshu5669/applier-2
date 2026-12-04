"""Skill detection from text, package manifests, file paths and extensions (data/skills.toml)."""

from __future__ import annotations

import fnmatch
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from .config import ROOT

_B = r"(?<![A-Za-z0-9_+#])"
_A = r"(?![A-Za-z0-9_+#])"
ECOSYSTEMS = ("npm", "pypi", "go", "cargo", "maven", "gem", "pub")


@dataclass
class Skill:
    name: str
    cat: str
    patterns: list[re.Pattern]
    deps: dict[str, list[str]] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    ext: list[str] = field(default_factory=list)


def _compile(alias: str) -> re.Pattern:
    if alias.startswith("re:"):
        return re.compile(alias[3:])
    if alias.startswith("="):
        return re.compile(_B + "(?:" + alias[1:] + ")" + _A)
    return re.compile(_B + "(?:" + alias + ")" + _A, re.I)


@lru_cache(maxsize=1)
def skills() -> dict[str, Skill]:
    data = tomllib.loads((ROOT / "data" / "skills.toml").read_text(encoding="utf-8"))["skills"]
    out = {}
    for name, d in data.items():
        out[name] = Skill(
            name=name,
            cat=d.get("cat", "tool"),
            patterns=[_compile(a) for a in d.get("aliases", [])],
            deps={eco: [x.lower() for x in d.get(eco, [])] for eco in ECOSYSTEMS if d.get(eco)},
            files=[f.lower() for f in d.get("files", [])],
            ext=[e.lower() for e in d.get("ext", [])],
        )
    return out


@lru_cache(maxsize=1)
def _ext_map() -> dict[str, str]:
    return {e: s.name for s in skills().values() for e in s.ext}


def language_for_ext(ext: str) -> str | None:
    return _ext_map().get(ext.lower())


def find_in_text(text: str) -> Counter:
    """Skill -> number of mentions in free text."""
    c: Counter = Counter()
    if not text:
        return c
    for s in skills().values():
        n = sum(len(p.findall(text)) for p in s.patterns)
        if n:
            c[s.name] += n
    return c


def _dep_match(name: str, pats: list[str]) -> bool:
    name = name.lower()
    for p in pats:
        if p.endswith("*"):
            if name.startswith(p[:-1]):
                return True
        elif name == p:
            return True
    return False


def find_in_deps(eco: str, names: list[str]) -> set[str]:
    out = set()
    for s in skills().values():
        pats = s.deps.get(eco)
        if pats and any(_dep_match(n, pats) for n in names):
            out.add(s.name)
    return out


def find_in_paths(paths: list[str]) -> set[str]:
    low = [p.lower().replace("\\", "/") for p in paths]
    out = set()
    for s in skills().values():
        if s.files and any(fnmatch.fnmatch(p, pat) for p in low for pat in s.files):
            out.add(s.name)
    return out


def canonical(name: str) -> str | None:
    """Map a free-form skill name (e.g. from a resume skills line) to a taxonomy skill."""
    if name in skills():
        return name
    hits = find_in_text(name)
    return hits.most_common(1)[0][0] if hits else None
