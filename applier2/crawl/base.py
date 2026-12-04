"""Shared crawl context and link classification."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from urllib.parse import urlparse

from ..config import Config
from ..http import Http


@dataclass
class Ctx:
    cfg: Config
    http: Http
    ident: dict                                     # {"logins": set, "names": set, "emails": set}
    discovered: list[tuple[str, str]] = field(default_factory=list)   # (url, found_on)
    accounts: dict = field(default_factory=dict)    # platform -> url
    notes: list[str] = field(default_factory=list)  # things the person should know

    def log(self, msg: str) -> None:
        print(msg, file=sys.stderr, flush=True)

    def found(self, url: str, on: str) -> None:
        if url and url.startswith("http"):
            self.discovered.append((url.strip().rstrip("/.,)"), on))


# platform -> regex on the full URL; group 1 is the account key
PLATFORMS = [
    ("github", re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9-]{1,39})/?(?:[?#].*)?$")),
    ("linkedin", re.compile(r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/([^/?#]+)/?")),
    ("leetcode", re.compile(r"^https?://(?:www\.)?leetcode\.com/(?:u/)?([A-Za-z0-9_-]+)/?$")),
    ("codeforces", re.compile(r"^https?://(?:www\.)?codeforces\.com/profile/([^/?#]+)")),
    ("codechef", re.compile(r"^https?://(?:www\.)?codechef\.com/users/([^/?#]+)")),
    ("devto", re.compile(r"^https?://(?:www\.)?dev\.to/([A-Za-z0-9_]+)/?$")),
    ("devpost", re.compile(r"^https?://(?:www\.)?devpost\.com/([A-Za-z0-9_-]+)/?(?:\?.*)?$")),
    ("huggingface", re.compile(r"^https?://(?:www\.)?huggingface\.co/([A-Za-z0-9_-]+)/?$")),
    ("kaggle", re.compile(r"^https?://(?:www\.)?kaggle\.com/([A-Za-z0-9_-]+)/?$")),
    ("medium", re.compile(r"^https?://(?:www\.)?medium\.com/@([^/?#]+)/?$")),
    ("hashnode", re.compile(r"^https?://([a-z0-9-]+)\.hashnode\.dev/?$")),
    ("x", re.compile(r"^https?://(?:www\.)?(?:twitter|x)\.com/([A-Za-z0-9_]+)/?$")),
]

# Pages on these hosts are never "the person's own site", even if linked from it.
NOT_PERSONAL = re.compile(r"(github\.com|githubusercontent\.com|linkedin\.com|leetcode\.com|codeforces\.com|"
                          r"codechef\.com|kaggle\.com|huggingface\.co|twitter\.com|x\.com|youtube\.com|"
                          r"youtu\.be|instagram\.com|facebook\.com|google\.com|gstatic\.com|npmjs\.com|pypi\.org|"
                          r"medium\.com|stackoverflow\.com|discord\.(gg|com)|t\.me|wa\.me|vercel\.com|"
                          r"netlify\.com|shields\.io|apple\.com|microsoft\.com|amazon\.com|wikipedia\.org)$", re.I)

GITHUB_RESERVED = {"orgs", "topics", "features", "about", "pricing", "sponsors", "apps", "marketplace", "login",
                   "join", "settings", "explore", "collections", "trending", "readme", "site", "security",
                   "enterprise", "team", "customer-stories", "events", "issues", "pulls", "notifications"}


def classify(url: str) -> tuple[str, str]:
    """('github', 'login') | ('web', url) | ('skip', url)."""
    url = url.strip()
    if re.match(r"^github:", url):
        return "github", url.split(":", 1)[1]
    if not url.startswith("http"):
        url = "https://" + url
    for name, rx in PLATFORMS:
        m = rx.match(url)
        if m:
            key = m.group(1)
            if name == "github" and key.lower() in GITHUB_RESERVED:
                return "skip", url
            return name, key
    host = urlparse(url).netloc.lower().split(":")[0]
    if not host or NOT_PERSONAL.search(host):
        return "skip", url
    return "web", url
