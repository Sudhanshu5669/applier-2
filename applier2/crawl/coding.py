"""Competitive programming: LeetCode (public GraphQL) and Codeforces (public API)."""

from __future__ import annotations

from ..evidence import Evidence
from .base import Ctx

LC_QUERY = """
query($u: String!) {
  matchedUser(username: $u) {
    username
    profile { ranking reputation }
    submitStatsGlobal { acSubmissionNum { difficulty count } }
    languageProblemCount { languageName problemsSolved }
    tagProblemCounts { advanced { tagName problemsSolved } intermediate { tagName problemsSolved } }
  }
  userContestRanking(username: $u) { rating globalRanking attendedContestsCount topPercentage badge { name } }
}
"""


def leetcode(user: str, ctx: Ctx) -> list[Evidence]:
    url = f"https://leetcode.com/u/{user}/"
    ctx.accounts["leetcode"] = url
    r = ctx.http.get("https://leetcode.com/graphql", method="POST", body={"query": LC_QUERY, "variables": {"u": user}},
                     headers={"Content-Type": "application/json", "Referer": "https://leetcode.com"}, ttl=86400)
    data = (r.json() or {}).get("data") if r.ok else None
    if not data or not data.get("matchedUser"):
        ctx.notes.append(f"LeetCode: could not read {user} (HTTP {r.status})")
        return []
    mu, cr = data["matchedUser"], data.get("userContestRanking") or {}
    solved = {x["difficulty"]: x["count"] for x in mu["submitStatsGlobal"]["acSubmissionNum"]}
    langs = sorted(mu.get("languageProblemCount") or [], key=lambda x: -x["problemsSolved"])[:4]
    tags = sorted((mu.get("tagProblemCounts") or {}).get("advanced", []) + (mu.get("tagProblemCounts") or {}).get("intermediate", []),
                  key=lambda x: -x["problemsSolved"])[:8]
    text = (f"LeetCode {user}: {solved.get('All', 0)} problems solved (Easy {solved.get('Easy', 0)}, "
            f"Medium {solved.get('Medium', 0)}, Hard {solved.get('Hard', 0)})."
            + (f" Contest rating {round(cr['rating'])}, top {cr['topPercentage']}%, {cr['attendedContestsCount']} contests"
               + (f", badge {cr['badge']['name']}" if cr.get("badge") else "") + "." if cr.get("rating") else "")
            + (f" Languages: {', '.join(f'{l['languageName']} ({l['problemsSolved']})' for l in langs)}." if langs else "")
            + (f" Strongest topics: {', '.join(f'{t['tagName']} ({t['problemsSolved']})' for t in tags)}." if tags else ""))
    return [Evidence(id=f"leetcode:cp:{user}", source="leetcode", kind="cp_stats", title=f"LeetCode {user}", text=text,
                     url=url, skills=["Data Structures & Algorithms"],
                     meta={"solved": solved, "contest": cr, "languages": langs, "tags": tags})]


def codeforces(handle: str, ctx: Ctx) -> list[Evidence]:
    url = f"https://codeforces.com/profile/{handle}"
    ctx.accounts["codeforces"] = url
    r = ctx.http.get("https://codeforces.com/api/user.info", params={"handles": handle}, ttl=86400, interval=2.1)
    info = ((r.json() or {}).get("result") or [None])[0] if r.ok else None
    if not info:
        ctx.notes.append(f"Codeforces: could not read {handle}")
        return []
    rr = ctx.http.get("https://codeforces.com/api/user.rating", params={"handle": handle}, ttl=86400, interval=2.1)
    contests = (rr.json() or {}).get("result", []) if rr.ok else []
    text = (f"Codeforces {handle}: rating {info.get('rating', 'unrated')} ({info.get('rank', 'unrated')}), "
            f"max {info.get('maxRating', '-')} ({info.get('maxRank', '-')}), {len(contests)} rated contests.")
    return [Evidence(id=f"codeforces:cp:{handle}", source="codeforces", kind="cp_stats", title=f"Codeforces {handle}",
                     text=text, url=url, skills=["Data Structures & Algorithms"],
                     meta={"rating": info.get("rating"), "max_rating": info.get("maxRating"), "contests": len(contests)})]
