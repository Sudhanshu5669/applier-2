"""Evidence: one fact-bearing item about the person, from one source.

Every crawler emits Evidence. Profile building, chunking and retrieval all read it, so a
claim in a brief or a tailored resume can always be traced to a URL or a resume line.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .config import P
from .util import read_jsonl, write_jsonl

# kinds, roughly from strongest to weakest signal
KINDS = (
    "experience",    # a job / internship bullet (resume, LinkedIn)
    "project",       # a project the person built (resume, devpost, LinkedIn)
    "repo",          # a GitHub repo summary: what, stack, size, authorship
    "readme",        # README text of an authored repo
    "commit_log",    # the person's own commit subjects in a repo
    "oss_pr",        # a pull request to someone else's repo
    "achievement",   # hackathon wins, ranks, awards
    "cp_stats",      # competitive programming stats
    "education",
    "skill_claim",   # a skill listed by the person (resume / LinkedIn skills)
    "article",       # a blog post / write-up
    "page",          # any other page about the person
    "profile",       # bio / headline / about
    "journal",       # the person's own account of work they did (work journal, self-reported)
)


@dataclass
class Evidence:
    id: str
    source: str
    kind: str
    title: str
    text: str
    url: str = ""
    date: str = ""                 # ISO date of the latest activity
    parent: str = ""               # id of the item this belongs to (repo for a README, role for a bullet)
    skills: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def save(source: str, items: list[Evidence]) -> None:
    write_jsonl(P.evidence / f"{source}.jsonl", (e.to_dict() for e in items))


def load_all() -> list[dict]:
    out: list[dict] = []
    if not P.evidence.exists():
        return out
    for f in sorted(P.evidence.glob("*.jsonl")):
        out.extend(read_jsonl(f))
    return out
