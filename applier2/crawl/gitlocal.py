"""Clone a repo (partial clone: full history, blobs only for HEAD) and read what's in it.

Cloning public repos costs no GitHub API quota, and gives real numbers: lines of code per
language, every dependency manifest, the README, and who wrote which commits.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from collections import Counter
from pathlib import Path

from .. import taxonomy

SKIP_DIRS = {"node_modules", "vendor", "dist", "build", ".next", "out", "target", ".venv", "venv", "env",
             "__pycache__", "coverage", "third_party", "third-party", "bower_components", ".git", ".idea",
             ".vscode", "site-packages", "public/vendor", ".expo", "Pods", ".dart_tool", ".gradle", "generated", "addons", "Library", "Packages"}
SKIP_FILE = re.compile(r"(\.min\.(js|css)$|\.map$|(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|"
                       r"Cargo\.lock|go\.sum|bun\.lockb?)$|\.(pb|generated)\.)", re.I)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|(_test\.go|\.test\.[jt]sx?|\.spec\.[jt]sx?|(^|/)test_[^/]+\.py)$", re.I)
BOT = re.compile(r"\[bot\]|dependabot|github-actions|renovate|vercel|netlify", re.I)
TRIVIAL = re.compile(r"^(initial commit|first commit|init|update readme(\.md)?|create readme(\.md)?|"
                     r"add files via upload|update \S+|\.|wip|minor( changes| fixes)?|commit|changes|fix)$", re.I)

ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo"}


def _git(args: list[str], cwd: Path | None = None, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, env=ENV)


def clone(url: str, dest: Path, checkout: bool = True) -> bool:
    """Clone or refresh. Returns False if the repo can't be fetched."""
    try:
        if (dest / ".git").exists():
            r = _git(["fetch", "--quiet", "--filter=blob:none", "origin"], cwd=dest)
            if r.returncode != 0:
                return True  # offline: keep the old copy
            head = _git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=dest).stdout.strip()
            if not head:
                _git(["remote", "set-head", "origin", "--auto"], cwd=dest)
                head = _git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=dest).stdout.strip()
            if checkout and head:
                _git(["reset", "--quiet", "--hard", head], cwd=dest)
            return True
        dest.parent.mkdir(parents=True, exist_ok=True)
        args = ["clone", "--quiet", "--filter=blob:none"] + ([] if checkout else ["--no-checkout"]) + [url, str(dest)]
        r = _git(args, timeout=900)
        return r.returncode == 0
    except subprocess.TimeoutExpired:
        return (dest / ".git").exists()


def _skip(path: str) -> bool:
    parts = path.split("/")
    return any(p in SKIP_DIRS for p in parts[:-1]) or bool(SKIP_FILE.search(path))


def is_me(name: str, email: str, ident: dict) -> bool:
    name_l, email_l = name.lower().strip(), email.lower().strip()
    if email_l in ident["emails"] or name_l in ident["names"]:
        return True
    for login in ident["logins"]:
        if email_l in (f"{login}@users.noreply.github.com",) or email_l.endswith(f"+{login}@users.noreply.github.com"):
            return True
        if name_l == login:
            return True
    return False


def commits(dest: Path) -> list[dict]:
    r = _git(["log", "--no-merges", "--format=%an%x1f%ae%x1f%aI%x1f%s", "HEAD"], cwd=dest)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            out.append({"name": parts[0], "email": parts[1], "date": parts[2][:10], "subject": parts[3]})
    return out


def _deps(path: Path, rel: str) -> tuple[str, list[str]] | None:
    name = rel.rsplit("/", 1)[-1].lower()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        if name == "package.json":
            d = json.loads(text)
            return "npm", list({**d.get("dependencies", {}), **d.get("devDependencies", {}),
                                **d.get("peerDependencies", {})}.keys())
        if re.match(r"requirements.*\.txt$", name):
            return "pypi", [re.split(r"[<>=!~;\[ ]", l.strip(), 1)[0] for l in text.splitlines()
                            if l.strip() and not l.strip().startswith(("#", "-"))]
        if name == "pyproject.toml":
            d = tomllib.loads(text)
            deps = [re.split(r"[<>=!~;\[ ]", x, 1)[0] for x in d.get("project", {}).get("dependencies", [])]
            for grp in d.get("project", {}).get("optional-dependencies", {}).values():
                deps += [re.split(r"[<>=!~;\[ ]", x, 1)[0] for x in grp]
            deps += list(d.get("tool", {}).get("poetry", {}).get("dependencies", {}).keys())
            return "pypi", deps
        if name == "pipfile":
            return "pypi", re.findall(r"^([A-Za-z0-9_.-]+)\s*=", text, re.M)
        if name == "go.mod":
            return "go", re.findall(r"^\s*(?:require\s+)?([a-z0-9.-]+\.[a-z]+/[^\s]+)\s+v", text, re.M)
        if name == "cargo.toml":
            d = tomllib.loads(text)
            return "cargo", list(d.get("dependencies", {}).keys()) + list(d.get("dev-dependencies", {}).keys())
        if name == "pom.xml":
            return "maven", re.findall(r"<(?:groupId|artifactId)>([^<]+)</", text)
        if name in ("build.gradle", "build.gradle.kts"):
            return "maven", [g for pair in re.findall(r"['\"]([\w.-]+):([\w.-]+)(?::[^'\"]*)?['\"]", text) for g in pair]
        if name == "gemfile":
            return "gem", re.findall(r"^\s*gem\s+['\"]([^'\"]+)", text, re.M)
        if name == "pubspec.yaml":
            return "pub", re.findall(r"^\s{2}([a-z_]+):", text, re.M)
    except (ValueError, tomllib.TOMLDecodeError):
        return None
    return None


MANIFEST = re.compile(r"(^|/)(package\.json|requirements[^/]*\.txt|pyproject\.toml|pipfile|go\.mod|cargo\.toml|"
                      r"pom\.xml|build\.gradle(\.kts)?|gemfile|pubspec\.yaml)$", re.I)


def analyze(dest: Path, checked_out: bool = True) -> dict:
    """Everything we can read from a local clone."""
    info: dict = {"files": 0, "loc": {}, "deps": {}, "readme": "", "skills_code": [], "has_tests": False,
                  "has_ci": False, "commits": commits(dest)}
    if not checked_out:
        return info
    paths = [p for p in _git(["ls-files"], cwd=dest).stdout.splitlines() if p and not _skip(p)]
    info["files"] = len(paths)
    loc: Counter = Counter()
    deps: dict[str, set] = {}
    for rel in paths:
        full = dest / rel
        ext = os.path.splitext(rel)[1].lower()
        lang = taxonomy.language_for_ext(ext)
        if lang:
            try:
                if full.stat().st_size < 1_000_000:
                    with full.open("r", encoding="utf-8", errors="replace") as f:
                        loc[lang] += sum(1 for line in f if line.strip())
            except OSError:
                pass
        if MANIFEST.search(rel):
            got = _deps(full, rel)
            if got:
                deps.setdefault(got[0], set()).update(x for x in got[1] if x)
    info["loc"] = dict(loc.most_common())
    info["deps"] = {k: sorted(v) for k, v in deps.items()}
    info["has_tests"] = any(TEST_PATH.search(p) for p in paths)
    info["has_ci"] = any(p.startswith(".github/workflows/") or p == ".gitlab-ci.yml" for p in paths)

    skills = set(taxonomy.find_in_paths(paths))
    for eco, names in info["deps"].items():
        skills |= taxonomy.find_in_deps(eco, names)
    total = sum(loc.values()) or 1
    for lang, n in loc.items():
        if n >= 300 or n / total >= 0.05:
            skills.add(lang)
    info["skills_code"] = sorted(skills)

    readme = next((p for p in paths if re.fullmatch(r"readme(\.(md|rst|txt|markdown))?", p, re.I)), None)
    if readme:
        try:
            info["readme"] = (dest / readme).read_text(encoding="utf-8", errors="replace")[:20000]
        except OSError:
            pass
    return info


def summarize_authorship(all_commits: list[dict], ident: dict) -> dict:
    mine = [c for c in all_commits if is_me(c["name"], c["email"], ident)]
    others = Counter(c["email"].lower() for c in all_commits if not is_me(c["name"], c["email"], ident)
                     and not BOT.search(c["name"] + c["email"]))
    subjects = []
    seen = set()
    for c in mine:
        s = c["subject"].strip()
        if len(s) < 8 or TRIVIAL.match(s) or s.lower() in seen:
            continue
        seen.add(s.lower())
        subjects.append(s)
    return {
        "total": len(all_commits),
        "mine": len(mine),
        "share": round(len(mine) / len(all_commits), 3) if all_commits else 0.0,
        "first": min((c["date"] for c in mine), default=""),
        "last": max((c["date"] for c in mine), default=""),
        "other_authors": len(others),
        "subjects": subjects[:60],
    }
