"""The base resume (applier's me/resume.tex): experience bullets, projects, skills, achievements.

Each bullet becomes its own evidence item, so a brief can say exactly which bullet answers
which requirement, and /tailor can reorder bullets by relevance.
"""

from __future__ import annotations

import re
from pathlib import Path

from .. import taxonomy
from ..evidence import Evidence
from ..util import slug


def _args(s: str, i: int, n: int) -> tuple[list[str], int]:
    """Read n {balanced} arguments starting at s[i]."""
    out = []
    while len(out) < n and i < len(s):
        while i < len(s) and s[i] in " \t\r\n":
            i += 1
        if i >= len(s) or s[i] != "{":
            break
        depth, j = 0, i
        while j < len(s):
            if s[j] == "{" and s[j - 1] != "\\":
                depth += 1
            elif s[j] == "}" and s[j - 1] != "\\":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(s[i + 1:j])
        i = j + 1
    return out, i


def detex(s: str) -> str:
    s = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\(textbf|emph|textit|underline|small|large|texttt)\{([^{}]*)\}", r"\2", s)
    s = re.sub(r"\\(textbf|emph|textit|underline)\{([^{}]*)\}", r"\2", s)
    s = s.replace("$\\sim$", "~").replace("\\%", "%").replace("\\&", "&").replace("\\$", "$").replace("\\#", "#")
    s = s.replace("\\_", "_").replace("---", "—").replace("--", "–").replace("~", " ").replace("\\\\", " ")
    s = re.sub(r"\\[a-zA-Z]+\*?", "", s)
    s = s.replace("{", "").replace("}", "").replace("$", "")
    return re.sub(r"\s+", " ", s).strip()


def parse(tex: str) -> list[dict]:
    """Ordered entries: {section, kind, head:[...], bullets:[...], group}."""
    body = tex.split("\\begin{document}", 1)[-1]
    entries: list[dict] = []
    section, cur, group = "", None, ""
    token = re.compile(r"\\(section|resumeSubheading|resumeProjectHeading|resumeItem|resumeGroupLabel)\b")
    i = 0
    while True:
        m = token.search(body, i)
        if not m:
            break
        cmd = m.group(1)
        if cmd == "section":
            (args, i) = _args(body, m.end(), 1)
            section, cur, group = detex(args[0]) if args else "", None, ""
        elif cmd == "resumeSubheading":
            args, i = _args(body, m.end(), 4)
            cur = {"section": section, "kind": "subheading", "head": [detex(a) for a in args], "bullets": []}
            entries.append(cur)
            group = ""
        elif cmd == "resumeProjectHeading":
            args, i = _args(body, m.end(), 2)
            cur = {"section": section, "kind": "project", "head": [detex(a) for a in args], "bullets": []}
            entries.append(cur)
            group = ""
        elif cmd == "resumeGroupLabel":
            args, i = _args(body, m.end(), 1)
            group = detex(args[0]) if args else ""
        else:  # resumeItem
            args, i = _args(body, m.end(), 1)
            text = detex(args[0]) if args else ""
            if cur is None or cur["section"] != section:
                cur = {"section": section, "kind": "list", "head": [], "bullets": []}
                entries.append(cur)
            cur["bullets"].append({"text": text, "group": group, "raw": args[0] if args else ""})
    return entries


def crawl(tex_path: Path) -> list[Evidence]:
    if not tex_path.exists():
        return []
    tex = tex_path.read_text(encoding="utf-8")
    ev: list[Evidence] = []
    for e in parse(tex):
        sec = e["section"].lower()
        if "skill" in sec:
            for b in e["bullets"]:
                ev.append(Evidence(id=f"resume:skills:{slug(b['text'][:30])}", source="resume", kind="skill_claim",
                                   title="Resume skills", text=b["text"],
                                   skills=sorted(taxonomy.find_in_text(b["text"])), meta={"raw": b["raw"]}))
            continue
        if "education" in sec and e["head"]:
            h = e["head"]
            ev.append(Evidence(id=f"resume:education:{slug(h[0])}", source="resume", kind="education", title=h[0],
                               text=" | ".join(h), date=h[1] if len(h) > 1 else ""))
            continue
        if e["kind"] == "subheading" and ("experience" in sec or "work" in sec):
            org, dates, role = (e["head"] + ["", "", ""])[:3]
            parent = f"resume:experience:{slug(org + '-' + role)}"
            ev.append(Evidence(id=parent, source="resume", kind="experience", title=f"{role}, {org}",
                               text=f"{role} at {org} ({dates}). " + " ".join(b["text"] for b in e["bullets"]),
                               date=dates, skills=sorted(taxonomy.find_in_text(" ".join(b["text"] for b in e["bullets"]))),
                               meta={"org": org, "role": role, "dates": dates}))
            for n, b in enumerate(e["bullets"]):
                ev.append(Evidence(id=f"{parent}:b{n}", source="resume", kind="experience",
                                   title=f"{org} – {b['group'] or role}", text=b["text"], parent=parent, date=dates,
                                   skills=sorted(taxonomy.find_in_text(b["text"])),
                                   meta={"bullet": True, "group": b["group"], "raw": b["raw"], "org": org}))
            continue
        if e["kind"] == "project" or "project" in sec:
            head = e["head"][0] if e["head"] else "Project"
            name, _, stack = head.partition("|")
            name = name.strip()
            parent = f"resume:project:{slug(name)}"
            alltext = stack + " " + " ".join(b["text"] for b in e["bullets"])
            ev.append(Evidence(id=parent, source="resume", kind="project", title=name,
                               text=f"{name} ({stack.strip()}). " + " ".join(b["text"] for b in e["bullets"]),
                               skills=sorted(taxonomy.find_in_text(alltext)), meta={"stack": stack.strip(), "name": name}))
            for n, b in enumerate(e["bullets"]):
                ev.append(Evidence(id=f"{parent}:b{n}", source="resume", kind="project", title=f"{name}", text=b["text"],
                                   parent=parent, skills=sorted(taxonomy.find_in_text(b["text"])),
                                   meta={"bullet": True, "raw": b["raw"], "name": name}))
            continue
        # achievements, awards, anything else
        for n, b in enumerate(e["bullets"] or [{"text": " | ".join(e["head"]), "raw": ""}]):
            title = e["head"][0] if e["head"] else e["section"]
            text = (" | ".join(e["head"]) + ". " if e["head"] and e["bullets"] else "") + b["text"]
            ev.append(Evidence(id=f"resume:achievement:{slug(title)}:{n}", source="resume", kind="achievement",
                               title=title, text=text, date=e["head"][1] if len(e["head"]) > 1 else "",
                               skills=sorted(taxonomy.find_in_text(text))))
    return ev
