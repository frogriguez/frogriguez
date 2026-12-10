#!/usr/bin/env python3
"""
render_readme.py

Reads stats.json and rewrites the tagged sections in README.md:
  <!-- STATS_START --> … <!-- STATS_END -->
  <!-- LANG_CHART_START --> … <!-- LANG_CHART_END -->
  <!-- PUBLIC_REPOS_START --> … <!-- PUBLIC_REPOS_END -->
"""

import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

STATS_FILE  = Path("stats.json")
README_FILE = Path("README.md")
STACK_FILE  = Path("stack.json")

MIN_LANG_PCT    = 1.0   # languages below this share are grouped into "Other"
REPOS_PER_OWNER = 4     # public repos shown per owner; the rest are linked
REPO_SORT       = "pushed"  # "pushed" (most recent) or "stars"


def load_stats() -> dict:
    if not STATS_FILE.exists():
        print("stats.json not found — skipping README render", file=sys.stderr)
        sys.exit(0)
    with open(STATS_FILE) as f:
        return json.load(f)


def fmt_num(n: int | None) -> str:
    if n is None:
        return "—"
    return f"{n:,}"


def replace_section(text: str, tag: str, content: str) -> str:
    pattern = rf"(<!-- {tag}_START -->).*?(<!-- {tag}_END -->)"
    replacement = rf"\1\n{content}\n\2"
    result, count = re.subn(pattern, replacement, text, flags=re.DOTALL)
    if count == 0:
        print(f"  Warning: marker {tag}_START/END not found in README", file=sys.stderr)
    return result


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_stats_table(stats: dict) -> str:
    priv  = stats.get("private_orgs", {}).get("ALL", stats.get("private_orgs", {}))
    pub   = stats.get("public", {})
    langs = stats.get("languages_public_ranked", [])

    pub_top_lang  = langs[0]["lang"] if langs else "—"
    priv_loc      = priv.get("loc_by_lang", {})
    priv_top_lang = next(iter(priv_loc), "—") if priv_loc else "—"

    updated = stats.get("updated_at", "unknown")[:10]

    pub_commits = sum(r.get("my_commits", 0) for r in pub.get("repos", []))
    has_pub_commits = any("my_commits" in r for r in pub.get("repos", []))
    added, deleted = priv.get("lines_added"), priv.get("lines_deleted")

    lines = [
        f"*Last updated: {updated} · Rolling 12-month window*",
        "",
        "| | Public repos | Private org repos |",
        "|---|---|---|",
        f"| **Repos / repos touched** | {fmt_num(pub.get('repo_count'))} | {fmt_num(priv.get('repos_touched'))} |",
        f"| **Commits** | {fmt_num(pub_commits) if has_pub_commits else '—'} | {fmt_num(priv.get('total_commits'))} |",
        f"| **Top language** | {pub_top_lang} | {priv_top_lang} |",
    ]
    if added is not None:
        lines += [
            "",
            f"🧮 **Fun stat:** {fmt_num(added)} lines added and {fmt_num(deleted)} deleted "
            f"across private org repos this year.",
        ]
    return "\n".join(lines)


def build_lang_chart(stats: dict) -> str:
    priv     = stats.get("private_orgs", {}).get("ALL", stats.get("private_orgs", {}))
    priv_loc = priv.get("loc_by_lang", {})
    if not priv_loc:
        return "*No language data yet.*"

    total = sum(priv_loc.values()) or 1
    bar_width = 30
    rows, other = [], 0
    for lang, nbytes in priv_loc.items():
        if nbytes / total * 100 >= MIN_LANG_PCT and len(rows) < 10:
            rows.append((lang, nbytes))
        else:
            other += nbytes
    if other:
        rows.append(("Other", other))

    lines = ["| Language | Share | |", "|---|---|---|"]
    for lang, nbytes in rows:
        pct   = nbytes / total * 100
        filled = round(pct / 100 * bar_width)
        bar   = "█" * filled + "░" * (bar_width - filled)
        lines.append(f"| {lang} | {pct:.1f}% | `{bar}` |")
    return "\n".join(lines)


def _render_repo_block(repo: dict) -> str:
    name   = repo["name"]
    url    = repo["url"]
    desc   = repo.get("description") or "*No description.*"
    lang   = repo.get("primary_lang", "Unknown")
    stars  = repo.get("stars", 0)
    forks  = repo.get("forks", 0)
    pushed = (repo.get("pushed_at") or "")[:10]
    topics = repo.get("topics", [])
    topic_str = " ".join(f"`{t}`" for t in topics) if topics else ""

    lines = [f"### [{name}]({url})", desc]
    if topic_str:
        lines.append(topic_str)
    lines.append(
        f"**{lang}** &nbsp;·&nbsp; ★ {stars} &nbsp;·&nbsp; "
        f"⑂ {forks} &nbsp;·&nbsp; last push {pushed}"
    )
    lines.append("")
    return "\n".join(lines)


def build_public_repos(stats: dict) -> str:
    repos = stats.get("public", {}).get("repos", [])
    if not repos:
        return "*No public repositories found.*"

    now = datetime.now(timezone.utc)
    cutoff = f"{now.year - 3}-{now.month:02d}-{now.day:02d}"

    active = [
        r for r in repos
        if not r.get("archived")
        and r["name"] != ".github"                                   # org profile repos
        and r["name"].lower() != r["full_name"].split("/")[0].lower()  # user profile repo
        and (r.get("pushed_at") or "")[:10] >= cutoff
    ]
    if not active:
        return "*No recently active public repositories.*"

    by_owner: dict[str, list] = defaultdict(list)
    for repo in active:
        by_owner[repo.get("owner", "personal")].append(repo)

    sections = []
    for owner in ["personal"] + sorted(k for k in by_owner if k != "personal"):
        if owner not in by_owner:
            continue
        label = "Personal" if owner == "personal" else owner
        if REPO_SORT == "stars":
            key = lambda r: (r.get("stars", 0), r.get("pushed_at") or "")
        else:
            key = lambda r: r.get("pushed_at") or ""
        repos_sorted = sorted(by_owner[owner], key=key, reverse=True)
        shown, rest = repos_sorted[:REPOS_PER_OWNER], repos_sorted[REPOS_PER_OWNER:]
        body = "\n---\n\n".join(_render_repo_block(r) for r in shown)
        if rest:
            login = shown[0]["full_name"].split("/")[0]
            more_url = (f"https://github.com/{login}?tab=repositories" if owner == "personal"
                        else f"https://github.com/orgs/{login}/repositories")
            body += f"\n[+ {len(rest)} more in {label} →]({more_url})\n"
        sections.append(f"#### {label}\n\n" + body)

    return "\n\n".join(sections)


def _badge(name: str, spec: dict) -> str:
    label = quote(name.replace("-", "--").replace("_", "__"))
    url = f"https://img.shields.io/badge/{label}-{spec.get('color', '555555')}?style=flat"
    if spec.get("logo"):
        url += f"&logo={spec['logo']}&logoColor={spec.get('logoColor', 'white')}"
    return f"![{name}]({url})"


def build_stack(stats: dict) -> str:
    """Pinned badges first, then anything detected from languages or topics."""
    if not STACK_FILE.exists():
        return "*stack.json not found.*"
    cfg     = json.loads(STACK_FILE.read_text())
    badges  = cfg.get("badges", {})
    aliases = cfg.get("aliases", {})
    hidden  = {h.lower() for h in cfg.get("hidden", [])}
    min_pct = cfg.get("min_pct", 1.0)
    by_lower = {k.lower(): k for k in badges}

    def canon(name: str) -> str:
        name = aliases.get(name, name)
        return by_lower.get(name.lower(), name)

    # Language bytes from private org work + public repos combined
    lang_bytes: dict[str, int] = defaultdict(int)
    priv = stats.get("private_orgs", {}).get("ALL", {})
    for lang, n in priv.get("loc_by_lang", {}).items():
        lang_bytes[canon(lang)] += n
    for row in stats.get("languages_public_ranked", []):
        lang_bytes[canon(row["lang"])] += row["bytes"]
    total = sum(lang_bytes.values()) or 1

    detected: list[str] = [
        lang for lang, n in sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)
        if n / total * 100 >= min_pct
    ]
    # Topics only count when they name something in the badge list
    topics = set(priv.get("topics", {}))
    for repo in stats.get("public", {}).get("repos", []):
        topics.update(repo.get("topics", []))
    for t in sorted(topics):
        name = canon(aliases.get(t, t))
        if name in badges:
            detected.append(name)

    seen, out = set(), []
    for name in [*cfg.get("pinned", []), *detected]:
        name = canon(name)
        if name in seen or name.lower() in hidden:
            continue
        seen.add(name)
        out.append(_badge(name, badges.get(name, {})))
    return "\n".join(out)


def build_org_breakdown(stats: dict) -> str:
    org_data = stats.get("private_orgs", {})
    # Guard against old flat format (pre-refactor stats.json)
    if not org_data or "ALL" not in org_data:
        return "*Organization breakdown not yet available — will populate on next stats collection.*"

    lines = [
        "| Organization | Repos touched | Commits |",
        "|---|---|---|",
    ]
    rows = [("**ALL**", org_data["ALL"])] + [(o, d) for o, d in org_data.items() if o != "ALL"]
    for name, data in rows:
        lines.append(
            f"| {name} | {fmt_num(data.get('repos_touched'))} | {fmt_num(data.get('total_commits'))} |"
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    stats  = load_stats()
    readme = README_FILE.read_text()

    readme = replace_section(readme, "STACK",         build_stack(stats))
    readme = replace_section(readme, "STATS",         build_stats_table(stats))
    readme = replace_section(readme, "LANG_CHART",    build_lang_chart(stats))
    readme = replace_section(readme, "ORG_BREAKDOWN", build_org_breakdown(stats))
    readme = replace_section(readme, "PUBLIC_REPOS",  build_public_repos(stats))

    README_FILE.write_text(readme)
    print("README.md updated")


if __name__ == "__main__":
    main()
