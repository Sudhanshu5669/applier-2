"""GitHub: profile, every repo (cloned and read), open-source PRs, orgs, pinned repos.

API calls are few (profile, repo list, orgs, social accounts, one PR search, plus one call per
external repo and per merged PR) and cached with ETags; repo content comes from git clones.
With a token (GITHUB_TOKEN, `gh auth login`, or me/secrets.toml) it also reads pinned repos
and the contribution calendar through GraphQL.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from .. import taxonomy
from ..config import P
from ..evidence import Evidence
from ..util import strip_markdown, truncate
from . import gitlocal
from .base import Ctx

API = "https://api.github.com"
URL_RX = re.compile(r"https?://[^\s)\]>\"'`]+")


class RateLimited(Exception):
    pass


class GH:
    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.token = ctx.cfg.github_token
        self.headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            self.headers["Authorization"] = f"Bearer {self.token}"
        self.calls = 0

    def get(self, path: str, params: dict | None = None, ttl: float = 6 * 3600):
        r = self.ctx.http.get(API + path, params=params, headers=self.headers, ttl=ttl, interval=0.25)
        if not r.from_cache:
            self.calls += 1
        if r.status in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
            raise RateLimited(f"GitHub API rate limit hit after {self.calls} calls"
                              + ("" if self.token else " (no token: 60/hour; set GITHUB_TOKEN or run `gh auth login`)"))
        if r.status == 404:
            return None
        if not r.ok:
            self.ctx.log(f"  github {path}: HTTP {r.status}")
            return None
        return r.json()

    def pages(self, path: str, params: dict | None = None, limit: int = 10) -> list:
        out, page = [], 1
        while page <= limit:
            got = self.get(path, {**(params or {}), "per_page": 100, "page": page})
            if not got:
                break
            out.extend(got)
            if len(got) < 100:
                break
            page += 1
        return out

    def graphql(self, query: str, variables: dict) -> dict | None:
        if not self.token:
            return None
        r = self.ctx.http.get(API + "/graphql", headers=self.headers, method="POST",
                              body={"query": query, "variables": variables}, ttl=6 * 3600, interval=0.25)
        if not r.ok:
            self.ctx.log(f"  github graphql: HTTP {r.status}")
            return None
        data = r.json() or {}
        return data.get("data")


GQL = """
query($login: String!) {
  user(login: $login) {
    pinnedItems(first: 6, types: REPOSITORY) { nodes { ... on Repository { nameWithOwner } } }
    contributionsCollection {
      totalCommitContributions totalPullRequestContributions totalPullRequestReviewContributions
      totalIssueContributions contributionCalendar { totalContributions }
      commitContributionsByRepository(maxRepositories: 50) {
        repository { nameWithOwner stargazerCount isFork owner { login } }
        contributions { totalCount }
      }
    }
    repositoriesContributedTo(first: 50, contributionTypes: [COMMIT, PULL_REQUEST], includeUserRepositories: false) {
      nodes { nameWithOwner stargazerCount description primaryLanguage { name } }
    }
  }
}
"""


def _repo_weight(stars: int, forks: int, loc: int, mine: int, share: float) -> float:
    return round(1.0 + 0.6 * math.log1p(stars) + 0.3 * math.log1p(forks) + min(loc / 8000, 1.5)
                 + 0.4 * math.log1p(mine) + 0.5 * share, 3)


def crawl(login: str, ctx: Ctx) -> list[Evidence]:
    gh = GH(ctx)
    ev: list[Evidence] = []
    ctx.ident["logins"].add(login.lower())
    try:
        user = gh.get(f"/users/{login}")
    except RateLimited as e:
        ctx.notes.append(str(e))
        return ev
    if not user:
        ctx.notes.append(f"GitHub user {login} not found")
        return ev
    login = user["login"]
    ctx.accounts["github"] = user["html_url"]
    if user.get("name"):
        ctx.ident["names"].add(user["name"].lower())
    for u in (user.get("blog"),):
        if u:
            ctx.found(u if u.startswith("http") else "https://" + u, "github profile")
    if user.get("twitter_username"):
        ctx.found(f"https://x.com/{user['twitter_username']}", "github profile")

    try:
        for acc in gh.get(f"/users/{login}/social_accounts") or []:
            ctx.found(acc.get("url", ""), "github social accounts")
        orgs = [o["login"] for o in gh.get(f"/users/{login}/orgs") or []]
        repos = gh.pages(f"/users/{login}/repos", {"type": "owner", "sort": "pushed"})
    except RateLimited as e:
        ctx.notes.append(str(e))
        return ev

    pinned, contrib = [], {}
    g = gh.graphql(GQL, {"login": login})
    if g and g.get("user"):
        u = g["user"]
        pinned = [n["nameWithOwner"].lower() for n in u["pinnedItems"]["nodes"] if n]
        contrib = u["contributionsCollection"]
        for n in u["repositoriesContributedTo"]["nodes"]:
            ctx.log(f"  contributed to {n['nameWithOwner']} ({n['stargazerCount']}*)")

    prof_text = (f"GitHub @{login}" + (f" ({user['name']})" if user.get("name") else "")
                 + (f". Bio: {user['bio']}" if user.get("bio") else "")
                 + (f". Company: {user['company']}" if user.get("company") else "")
                 + (f". Location: {user['location']}" if user.get("location") else "")
                 + f". {user.get('public_repos', 0)} public repos, {user.get('followers', 0)} followers"
                 + f", on GitHub since {user.get('created_at', '')[:4]}."
                 + (f" Member of: {', '.join(orgs)}." if orgs else "")
                 + (f" Last year: {contrib.get('totalCommitContributions', 0)} commits, "
                    f"{contrib.get('totalPullRequestContributions', 0)} PRs, "
                    f"{contrib.get('contributionCalendar', {}).get('totalContributions', 0)} contributions." if contrib else ""))
    ev.append(Evidence(id=f"github:profile:{login}", source="github", kind="profile", title=f"GitHub @{login}",
                       text=prof_text, url=user["html_url"], date=user.get("updated_at", "")[:10],
                       meta={"followers": user.get("followers", 0), "public_repos": user.get("public_repos", 0),
                             "orgs": orgs, "pinned": pinned, "contributions": contrib}))

    # ---- repos: clone, read, attribute -----------------------------------------------------
    analyzed = []
    for repo in repos:
        name = repo["full_name"]
        dest = P.repos / name.replace("/", "__")
        big = repo.get("size", 0) > 300_000
        is_profile_readme = repo["name"].lower() == login.lower()
        ok = gitlocal.clone(repo["clone_url"], dest, checkout=not big)
        if not ok:
            ctx.log(f"  could not clone {name}")
            continue
        info = gitlocal.analyze(dest, checked_out=not big)
        analyzed.append((repo, info, is_profile_readme))
        ctx.log(f"  {name}: {sum(info['loc'].values())} loc, {len(info['commits'])} commits")

    # Learn commit identities: in your own non-fork repos, a single dominant author is you.
    for repo, info, _ in analyzed:
        if repo["fork"]:
            continue
        if not any(gitlocal.is_me(c["name"], c["email"], ctx.ident) for c in info["commits"]):
            authors = Counter((c["name"], c["email"].lower()) for c in info["commits"]
                              if not gitlocal.BOT.search(c["name"] + c["email"]))
            if authors:
                (nm, em), n = authors.most_common(1)[0]
                if n / max(1, sum(authors.values())) >= 0.8:
                    ctx.ident["emails"].add(em)

    for repo, info, is_profile_readme in analyzed:
        name = repo["full_name"]
        auth = gitlocal.summarize_authorship(info["commits"], ctx.ident)
        if repo["fork"] and auth["mine"] == 0:
            continue  # a fork you never committed to says nothing about you
        rid = f"github:repo:{name.lower()}"
        readme_txt = strip_markdown(info["readme"]) if info["readme"] else ""
        if is_profile_readme:
            for u in URL_RX.findall(info["readme"]):
                ctx.found(u, "github profile README")
            if readme_txt:
                ev.append(Evidence(id=f"github:profile-readme:{login}", source="github", kind="profile",
                                   title="GitHub profile README", text=truncate(readme_txt, 4000),
                                   url=repo["html_url"], date=repo.get("pushed_at", "")[:10]))
            continue
        loc_total = sum(info["loc"].values())
        lang_share = {k: round(v / loc_total, 3) for k, v in info["loc"].items()} if loc_total else {}
        skills_code = set(info["skills_code"])
        skills_text = set(taxonomy.find_in_text(" ".join([repo.get("description") or "", " ".join(repo.get("topics", [])),
                                                          readme_txt[:6000]])))
        stars, forks = repo.get("stargazers_count", 0), repo.get("forks_count", 0)
        weight = _repo_weight(stars, forks, loc_total, auth["mine"], auth["share"])
        pin = name.lower() in pinned
        langs = ", ".join(f"{k} {int(v * 100)}%" for k, v in list(lang_share.items())[:5])
        summary = (f"{repo['name']}: {repo.get('description') or 'no description'}."
                   + (f" Topics: {', '.join(repo.get('topics', []))}." if repo.get("topics") else "")
                   + (f" Stack: {', '.join(sorted(skills_code))}." if skills_code else "")
                   + (f" Languages: {langs}." if langs else "")
                   + (f" {loc_total} lines of code in {info['files']} files." if loc_total else "")
                   + f" {auth['mine']} of {auth['total']} commits by the person"
                   + (f" ({auth['first']} to {auth['last']})." if auth["first"] else ".")
                   + (f" {auth['other_authors']} other contributors." if auth["other_authors"] else "")
                   + (f" {stars} stars, {forks} forks." if stars or forks else "")
                   + (" Has tests." if info["has_tests"] else "") + (" Has CI." if info["has_ci"] else "")
                   + (f" Live at {repo['homepage']}." if repo.get("homepage") else "")
                   + (" Fork with the person's own commits." if repo["fork"] else "")
                   + (" Pinned on the profile." if pin else ""))
        meta = {"repo": name, "stars": stars, "forks": forks, "fork": repo["fork"], "archived": repo.get("archived"),
                "loc": loc_total, "files": info["files"], "lang_share": lang_share, "deps": info["deps"],
                "skills_code": sorted(skills_code), "skills_text": sorted(skills_text - skills_code),
                "commits_mine": auth["mine"], "commits_total": auth["total"], "share": auth["share"],
                "first_commit": auth["first"], "last_commit": auth["last"], "other_authors": auth["other_authors"],
                "pushed_at": repo.get("pushed_at", "")[:10], "created_at": repo.get("created_at", "")[:10],
                "homepage": repo.get("homepage") or "", "topics": repo.get("topics", []),
                "has_tests": info["has_tests"], "has_ci": info["has_ci"], "pinned": pin, "weight": weight}
        date = auth["last"] or repo.get("pushed_at", "")[:10]
        ev.append(Evidence(id=rid, source="github", kind="repo", title=repo["name"], text=summary,
                           url=repo["html_url"], date=date, skills=sorted(skills_code | skills_text), meta=meta))
        if readme_txt and len(readme_txt) > 120:
            ev.append(Evidence(id=f"{rid}:readme", source="github", kind="readme", title=f"{repo['name']} README",
                               text=truncate(readme_txt, 8000), url=repo["html_url"], date=date, parent=rid,
                               skills=sorted(skills_text)))
        if auth["subjects"]:
            ev.append(Evidence(id=f"{rid}:commits", source="github", kind="commit_log",
                               title=f"{repo['name']}: the person's commits",
                               text="; ".join(auth["subjects"]), url=repo["html_url"] + "/commits",
                               date=date, parent=rid, skills=sorted(taxonomy.find_in_text(" ".join(auth["subjects"])))))

    # ---- open-source pull requests to other people's repos -----------------------------------
    try:
        res = gh.get("/search/issues", {"q": f"type:pr author:{login} -user:{login}", "per_page": 100,
                                        "sort": "updated"}, ttl=12 * 3600) or {}
    except RateLimited as e:
        ctx.notes.append(str(e))
        res = {}
    repo_cache: dict[str, dict] = {}
    merged_seen = 0
    for it in res.get("items", []):
        full = it["repository_url"].split("/repos/", 1)[1]
        if full.split("/")[0].lower() == login.lower():
            continue
        try:
            if full not in repo_cache:
                repo_cache[full] = gh.get(f"/repos/{full}", ttl=7 * 86400) or {}
            rinfo = repo_cache[full]
            merged = bool((it.get("pull_request") or {}).get("merged_at"))
            state = "merged" if merged else it["state"]
            files, adds, dels = [], 0, 0
            if merged and merged_seen < 25:
                merged_seen += 1
                for f in gh.get(f"/repos/{full}/pulls/{it['number']}/files", {"per_page": 100}, ttl=30 * 86400) or []:
                    files.append(f["filename"])
                    adds += f.get("additions", 0)
                    dels += f.get("deletions", 0)
        except RateLimited as e:
            ctx.notes.append(str(e))
            break
        langs = Counter(taxonomy.language_for_ext("." + f.rsplit(".", 1)[-1]) for f in files if "." in f)
        langs.pop(None, None)
        body = strip_markdown(it.get("body") or "")
        stars = rinfo.get("stargazers_count", 0)
        text = (f"Pull request to {full} ({stars} stars; {rinfo.get('description') or ''}): \"{it['title']}\". "
                f"State: {state}." + (f" Changed {len(files)} files, +{adds}/-{dels} lines." if files else "")
                + (f" Languages: {', '.join(langs)}." if langs else "") + (f" {truncate(body, 1200)}" if body else ""))
        skills = set(langs) | set(taxonomy.find_in_text(it["title"] + " " + body))
        if rinfo.get("language"):
            skills.add(taxonomy.canonical(rinfo["language"]) or rinfo["language"])
        ev.append(Evidence(id=f"github:pr:{full.lower()}#{it['number']}", source="github", kind="oss_pr",
                           title=f"{full}: {it['title']}", text=text, url=it["html_url"],
                           date=(it.get("pull_request") or {}).get("merged_at", "")[:10] if merged else it["updated_at"][:10],
                           skills=sorted(s for s in skills if s), meta={"repo": full, "stars": stars, "state": state,
                                                                       "files": len(files), "additions": adds,
                                                                       "deletions": dels}))
    ctx.log(f"github: {len(ev)} evidence items, {gh.calls} API calls")
    return ev
