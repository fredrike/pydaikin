#!/usr/bin/env python3
"""Generate the pydaikin community and maintenance Wiki page.

Configuration and monitoring state are stored in a hidden JSON HTML comment
inside the generated Wiki page itself, so refreshes never need to modify files
in the source repository.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
UNIT_SEPARATOR = "\x1f"
SCHEMA_VERSION = 1
DATA_COMMENT_START = "<!-- pydaikin-wiki-data"
DATA_COMMENT_END = "-->"
FORUM_API = "https://community.home-assistant.io"
GITHUB_API = "https://api.github.com"
USER_AGENT = "pydaikin-community-monitor/1.0"


def parse_wiki_data(text: str) -> dict[str, Any] | None:
    """Parse the hidden JSON data comment from an existing Wiki page."""
    start = text.find(DATA_COMMENT_START)
    if start == -1:
        return None
    body_start = text.find("\n", start)
    end = text.find(DATA_COMMENT_END, body_start)
    if body_start == -1 or end == -1:
        return None
    try:
        data = json.loads(text[body_start + 1 : end])
    except json.JSONDecodeError as exc:
        print(f"WARNING: could not parse Wiki data comment: {exc}", file=sys.stderr)
        return None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_VERSION:
        return None
    config = data.get("config")
    raw_state = data.get("state")
    if not isinstance(config, dict) or not isinstance(raw_state, dict):
        return None
    return {
        "schema": SCHEMA_VERSION,
        "config": config,
        "state": {
            "topics": raw_state.get("topics") or {},
            "issues": raw_state.get("issues") or {},
        },
    }


def render_hidden_data(data: dict[str, Any]) -> str:
    """Serialize configuration and state as a hidden JSON HTML comment."""
    body = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True)
    # Prevent JSON text from accidentally closing the HTML comment.
    body = body.replace("-->", "--\\u003e")
    return f"{DATA_COMMENT_START}\n{body}\n{DATA_COMMENT_END}\n"


def without_generated_line(text: str) -> str:
    """Return a page with the generated timestamp line removed."""
    return "\n".join(
        line for line in text.splitlines() if not line.startswith("_Generated: ")
    )


def fetch_json(url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    """Fetch a public JSON document over HTTPS."""
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def git_authors(file_path: str) -> list[dict[str, str]]:
    """Return non-merge commit author records for one tracked path."""
    result = subprocess.run(
        [
            "git",
            "log",
            "--follow",
            "--no-merges",
            "--format=%H%x1f%aN%x1f%aE%x1f%aI",
            "--",
            file_path,
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    records = []
    for line in result.stdout.splitlines():
        parts = line.split(UNIT_SEPARATOR)
        if len(parts) != 4:
            continue
        commit_hash, name, email, authored_at = parts
        records.append(
            {
                "hash": commit_hash.strip(),
                "name": name.strip() or email.strip() or "Unknown",
                "email": email.strip().lower(),
                "date": authored_at.strip(),
            }
        )
    return records


def collect_platforms(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect non-merge commit contributors for every configured platform."""
    github_users = {
        str(email).lower(): str(username).lstrip("@")
        for email, username in config.get("github_users", {}).items()
    }
    output = []

    for platform in config.get("platforms", []):
        name = platform["name"]
        paths = platform.get("files", [])
        contributors: dict[str, dict[str, Any]] = {}
        seen_commits: set[str] = set()

        for relative_path in paths:
            path = ROOT / relative_path
            if not path.exists():
                print(
                    f"WARNING: configured path does not exist: {relative_path}",
                    file=sys.stderr,
                )
            for record in git_authors(relative_path):
                if "[bot]" in record["email"]:
                    continue
                # A commit touching multiple files in this platform counts once.
                if record["hash"] in seen_commits:
                    continue
                seen_commits.add(record["hash"])
                key = record["email"] or record["name"].casefold()
                item = contributors.setdefault(
                    key,
                    {
                        "name": record["name"],
                        "email": record["email"],
                        "commits": 0,
                        "last_contribution": record["date"],
                    },
                )
                item["commits"] += 1
                if record["date"] > item["last_contribution"]:
                    item["last_contribution"] = record["date"]

        for item in contributors.values():
            item["github"] = github_users.get(item["email"])

        ordered = sorted(
            contributors.values(),
            key=lambda item: (-item["commits"], item["name"].casefold()),
        )
        output.append(
            {
                "name": name,
                "files": paths,
                "contributors": ordered,
                "last_contribution": max(
                    (item["last_contribution"] for item in ordered), default=None
                ),
            }
        )

    return output


def fetch_topic(topic_id: int) -> dict[str, Any]:
    """Fetch public Discourse topic metadata as JSON."""
    return fetch_json(f"{FORUM_API}/t/{topic_id}.json")


def topic_participants(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract participant usernames and post counts from a Discourse payload."""
    return [
        {
            "username": str(user["username"]),
            "posts": int(user.get("post_count", 0)),
        }
        for user in data.get("details", {}).get("participants", [])
        if user.get("username")
    ]


def topic_snapshot(
    config: dict[str, Any], previous: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    """Build a topic snapshot, falling back to the previous state on errors."""
    topic_id = int(config["topic_id"])
    old = previous.get("topics", {}).get(str(topic_id), {})
    previous_last = int(old.get("last_post_number", config.get("start_post", 1)))

    try:
        data = fetch_topic(topic_id)
        last_post_number = int(
            data.get("highest_post_number")
            or data.get("last_post_number")
            or data.get("current_post_number")
            or previous_last
        )
        posts_count = int(data.get("posts_count") or data.get("reply_count", 0))
        canonical_url = config["url"].rstrip("/")
        # Use the configured URL as the canonical base, avoiding dependence on
        # Discourse's slug formatting.
        latest_url = f"{canonical_url}/{last_post_number}"
        snapshot = {
            "topic_id": topic_id,
            "name": config["name"],
            "url": canonical_url,
            "category": config.get("category", ""),
            "platforms": config.get("platforms", []),
            "participants": topic_participants(data),
            "title": data.get("title") or config["name"],
            "posts_count": posts_count,
            "reply_count": int(data.get("reply_count") or max(posts_count - 1, 0)),
            "last_post_number": last_post_number,
            "last_posted_at": data.get("last_posted_at") or "",
            "last_poster_username": data.get("last_poster_username") or "",
            "latest_url": latest_url,
            "status": "ok",
            "new_posts": max(0, last_post_number - previous_last),
            "previous_last_post_number": previous_last,
        }
        return snapshot, True
    except (
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        KeyError,
        ValueError,
    ) as exc:
        print(
            f"WARNING: could not refresh forum topic {topic_id}: {exc}", file=sys.stderr
        )
        if old:
            snapshot = dict(old)
            snapshot["platforms"] = config.get("platforms", old.get("platforms", []))
            snapshot["status"] = f"stale: {exc}"
            snapshot["new_posts"] = 0
            snapshot["previous_last_post_number"] = previous_last
            return snapshot, False
        return (
            {
                "topic_id": topic_id,
                "name": config["name"],
                "url": config["url"],
                "category": config.get("category", ""),
                "platforms": config.get("platforms", []),
                "participants": [],
                "status": f"unavailable: {exc}",
                "new_posts": 0,
            },
            False,
        )


def collect_topics(
    forums_config: dict[str, Any], state: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
    """Fetch topic snapshots and build the updated monitoring state."""
    topics = []
    topic_state = dict(state.get("topics", {}))
    successful = 0

    for forum in forums_config.get("forums", []):
        snapshot, refreshed = topic_snapshot(forum, state)
        topics.append(snapshot)
        if refreshed:
            successful += 1
            topic_state[str(forum["topic_id"])] = {
                key: snapshot.get(key)
                for key in (
                    "topic_id",
                    "name",
                    "url",
                    "category",
                    "platforms",
                    "participants",
                    "title",
                    "posts_count",
                    "reply_count",
                    "last_post_number",
                    "last_posted_at",
                    "last_poster_username",
                    "latest_url",
                )
            }
    return topics, topic_state, successful


def issue_platforms(title: str, keywords: dict[str, list[str]]) -> list[str]:
    """Classify an issue title into configured platforms by keyword."""
    lowered = title.casefold()
    return [
        name
        for name, words in keywords.items()
        if any(str(word).casefold() in lowered for word in words)
    ]


def issue_snapshot(
    item: dict[str, Any], keywords: dict[str, list[str]]
) -> dict[str, Any]:
    """Build a compact snapshot of a GitHub issue search result."""
    number = int(item["number"])
    title = str(item.get("title") or f"#{number}")
    return {
        "number": number,
        "title": title,
        "url": str(item.get("html_url") or ""),
        "state": str(item.get("state") or "unknown"),
        "author": str((item.get("user") or {}).get("login") or ""),
        "comments": int(item.get("comments") or 0),
        "created_at": str(item.get("created_at") or ""),
        "updated_at": str(item.get("updated_at") or ""),
        "labels": [
            str(label.get("name"))
            for label in item.get("labels", [])
            if isinstance(label, dict) and label.get("name")
        ],
        "platforms": issue_platforms(title, keywords),
    }


def fetch_issue_pages(
    query: str, limit: int, headers: dict[str, str]
) -> list[dict[str, Any]]:
    """Fetch up to ``limit`` GitHub issue search results."""
    collected: dict[int, dict[str, Any]] = {}
    for page in range(1, 10):
        remaining = limit - len(collected)
        if remaining <= 0:
            break
        per_page = min(100, remaining)
        params = urllib.parse.urlencode(
            {
                "q": query,
                "per_page": per_page,
                "page": page,
                "sort": "updated",
                "order": "desc",
            }
        )
        data = fetch_json(f"{GITHUB_API}/search/issues?{params}", headers)
        items = data.get("items") or []
        for item in items:
            collected[int(item["number"])] = item
        if len(items) < per_page:
            break
    return list(collected.values())


def fetch_issues(
    issues_config: dict[str, Any], state: dict[str, Any], token: str | None
) -> tuple[list[dict[str, Any]], bool]:
    """Refresh Daikin-labeled issues from the GitHub search API."""
    query = (
        f"repo:{issues_config['repository']} "
        f"label:\"{issues_config['label']}\" is:issue"
    )
    limit = int(issues_config.get("max_issues", 250))
    keywords = issues_config.get("platform_keywords") or {}
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        items = fetch_issue_pages(query, limit, headers)
        issues = [issue_snapshot(item, keywords) for item in items]
        return sorted(issues, key=lambda item: item["updated_at"], reverse=True), True
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        json.JSONDecodeError,
        KeyError,
        ValueError,
    ) as exc:
        print(f"WARNING: could not refresh GitHub issues: {exc}", file=sys.stderr)
        saved = [
            issue_snapshot(item, keywords) for item in state.get("issues", {}).values()
        ]
        return sorted(saved, key=lambda item: item["updated_at"], reverse=True), False


def render_contributors(platforms: list[dict[str, Any]]) -> list[str]:
    """Render the Markdown contributor tables for all platforms."""
    lines = ["## Platform contributors", ""]
    if not platforms:
        lines += [
            "_No platforms are configured yet. Add platform names and source-file paths "
            "to the hidden Wiki data block._",
            "",
        ]
        return lines

    for platform in platforms:
        lines += [f"### {platform['name']}", ""]
        if platform["files"]:
            lines.append(
                "**Implementation files:** "
                + ", ".join(f"`{path}`" for path in platform["files"])
            )
        else:
            lines.append("_No implementation files configured._")
        lines.append("")
        contributors = platform["contributors"]
        if not contributors:
            lines += ["_No non-merge commits found for the configured files._", ""]
            continue
        lines += [
            "| Contributor | Contact | Commits | Last contribution |",
            "|---|---|---:|---|",
        ]
        for contributor in contributors:
            name = contributor["name"].replace("|", r"\|")
            if contributor.get("github"):
                username = contributor["github"]
                label = f"@{username}".replace("[", r"\[").replace("]", r"\]")
                contact = f"[{label}](https://github.com/{username})"
            elif contributor.get("email"):
                email = contributor["email"]
                contact = f"[{email}](mailto:{email})"
            else:
                contact = "—"
            lines.append(
                f"| {name} | {contact} | {contributor['commits']} | "
                f"{contributor['last_contribution'][:10]} |"
            )
        lines.append("")
    return lines


def collect_forum_contributors(
    platforms: list[dict[str, Any]], topics: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Aggregate forum participants per platform from monitored topics."""
    platform_names = [platform["name"] for platform in platforms]
    mapped: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in platform_names}

    for topic in topics:
        for platform_name in topic.get("platforms", []):
            if platform_name not in mapped:
                continue
            for participant in topic.get("participants", []):
                username = participant["username"]
                user = mapped[platform_name].setdefault(
                    username, {"username": username, "posts": 0, "topics": set()}
                )
                user["posts"] += int(participant.get("posts", 0))
                user["topics"].add(topic["topic_id"])

    output = []
    for name in platform_names:
        users = sorted(
            mapped[name].values(),
            key=lambda user: (-user["posts"], user["username"].casefold()),
        )
        if users:
            output.append(
                {
                    "name": name,
                    "users": [
                        {
                            "username": user["username"],
                            "posts": user["posts"],
                            "topics": len(user["topics"]),
                        }
                        for user in users
                    ],
                }
            )
    return output


def render_forum_contributors(platforms: list[dict[str, Any]]) -> list[str]:
    """Render per-platform forum participant statistics tables."""
    lines = ["## Forum contributors by platform", ""]
    if not platforms:
        lines += ["_No forum topics are mapped to platforms yet._", ""]
        return lines

    for platform in platforms:
        lines += [
            f"### {platform['name']}",
            "",
            "| Forum user | Posts | Topics |",
            "|---|---:|---:|",
        ]
        for user in platform["users"]:
            username = user["username"].replace("|", r"\|")
            lines.append(
                f"| [@{username}](https://community.home-assistant.io/u/{username}) "
                f"| {user['posts']} | {user['topics']} |"
            )
        lines.append("")
    return lines


def render_forums(topics: list[dict[str, Any]]) -> list[str]:
    """Render the Markdown activity summary for all forum topics."""
    lines = ["## Home Assistant Community discussions", ""]
    lines += [
        "Topics are monitored through the Home Assistant Community Discourse JSON API. "
        "The post number and activity details below are refreshed by GitHub Actions.",
        "",
    ]
    if not topics:
        lines += ["_No forum topics configured._", ""]
        return lines

    for topic in topics:
        lines += [f"### [{topic['name']}]({topic['url']})", ""]
        if topic.get("category"):
            lines.append(f"**Area:** {topic['category']}  ")
        if topic.get("status") != "ok":
            lines.append(f"**Monitoring status:** {topic.get('status', 'unknown')}  ")
        if topic.get("posts_count") is not None:
            lines.append(f"**Posts:** {topic['posts_count']}  ")
        if topic.get("reply_count") is not None:
            lines.append(f"**Replies:** {topic['reply_count']}  ")
        if topic.get("last_posted_at"):
            lines.append(f"**Last activity:** {topic['last_posted_at']}  ")
        if topic.get("last_poster_username"):
            lines.append(f"**Latest contributor:** @{topic['last_poster_username']}  ")
        if topic.get("latest_url"):
            lines.append(
                f"**Latest post:** [#{topic.get('last_post_number', '?')}]({topic['latest_url']})  "
            )
        new_posts = int(topic.get("new_posts", 0))
        if new_posts:
            lines.append(
                f"**New since previous run:** {new_posts} "
                f"(latest post #{topic.get('last_post_number')})  "
            )
        lines.append("")
    return lines


def render_issue_table(issues: list[dict[str, Any]]) -> list[str]:
    """Render a compact Markdown table for GitHub issues."""
    lines = [
        "| Issue | Platform | Reporter | Comments | Updated |",
        "|---|---|---|---:|---|",
    ]
    for issue in issues:
        title = str(issue["title"]).replace("|", r"\|")
        platform = ", ".join(issue.get("platforms") or []) or "General"
        author = issue.get("author") or ""
        reporter = f"[@{author}](https://github.com/{author})" if author else "—"
        lines.append(
            f"| [#{issue['number']}]({issue['url']}): {title} | {platform} "
            f"| {reporter} | {issue['comments']} | {str(issue['updated_at'])[:10]} |"
        )
    return lines


def collect_issue_reporters(
    issues: list[dict[str, Any]], platform_names: list[str]
) -> list[dict[str, Any]]:
    """Aggregate GitHub issue authors and comment counts per platform."""
    groups: dict[str, dict[str, dict[str, Any]]] = {
        name: {} for name in [*platform_names, "General"]
    }
    for issue in issues:
        author = issue.get("author") or ""
        if not author or "[bot]" in author.casefold():
            continue
        for name in issue.get("platforms") or ["General"]:
            user = groups.setdefault(name, {}).setdefault(
                author,
                {
                    "username": author,
                    "issues": 0,
                    "comments": 0,
                    "last_report": "",
                },
            )
            user["issues"] += 1
            user["comments"] += int(issue.get("comments") or 0)
            if str(issue.get("updated_at") or "") > user["last_report"]:
                user["last_report"] = str(issue.get("updated_at") or "")

    output = []
    for name, users in groups.items():
        if not users:
            continue
        ordered = sorted(
            users.values(),
            key=lambda item: (
                -item["issues"],
                -item["comments"],
                item["username"].casefold(),
            ),
        )
        output.append({"name": name, "users": ordered})
    return output


def render_issue_reporters(groups: list[dict[str, Any]]) -> list[str]:
    """Render per-platform GitHub issue reporter statistics tables."""
    lines = ["### Issue reporters by platform", ""]
    if not groups:
        lines += ["_No GitHub issues found._", ""]
        return lines

    for group in groups:
        lines += [
            f"#### {group['name']}",
            "",
            "| GitHub user | Issues | Comments | Last report |",
            "|---|---:|---:|---|",
        ]
        for user in group["users"]:
            username = user["username"]
            lines.append(
                f"| [@{username}](https://github.com/{username}) | {user['issues']} "
                f"| {user['comments']} | {user['last_report'][:10]} |"
            )
        lines.append("")
    return lines


def render_issues(
    issues: list[dict[str, Any]],
    issues_config: dict[str, Any],
    platform_names: list[str],
    refreshed: bool,
) -> list[str]:
    """Render the GitHub issues overview and reporter statistics."""
    open_issues = [issue for issue in issues if issue["state"] == "open"]
    closed_issues = [issue for issue in issues if issue["state"] != "open"]
    open_limit = int(issues_config.get("open_limit", 50))
    closed_limit = int(issues_config.get("recent_closed_limit", 15))
    lines = [
        "## Home Assistant Core Daikin issues",
        "",
        f"Tracked by label `{issues_config['label']}` in "
        f"`{issues_config['repository']}`: {len(issues)} issues "
        f"({len(open_issues)} open, {len(closed_issues)} closed).",
        "",
    ]
    if not refreshed:
        lines += ["**Monitoring status:** stale (showing last saved snapshot)", ""]
    lines += [f"### Open issues ({len(open_issues)})", ""]
    lines += (
        render_issue_table(open_issues[:open_limit])
        if open_issues
        else ["_No open issues._"]
    )
    lines += ["", f"### Recently updated closed issues (latest {closed_limit})", ""]
    lines += (
        render_issue_table(closed_issues[:closed_limit])
        if closed_issues
        else ["_No closed issues._"]
    )
    lines.append("")
    lines += render_issue_reporters(collect_issue_reporters(issues, platform_names))
    return lines


def render_page(
    data: dict[str, Any],
    platforms: list[dict[str, Any]],
    topics: list[dict[str, Any]],
    issues: list[dict[str, Any]],
    issues_refreshed: bool,
) -> str:
    """Render the complete Wiki Markdown document with embedded hidden data."""
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    config = data["config"]
    lines = [
        "# PyDaikin – Community and Maintenance",
        "",
        f"_Generated: {now}_",
        "",
        "This page is generated automatically from non-merge Git commits, the Home Assistant "
        "Community Discourse API and GitHub Issues. Configuration and monitoring state are "
        "stored in a hidden HTML comment at the top of this page.",
        "",
    ]
    lines.extend(render_contributors(platforms))
    lines.extend(
        render_forum_contributors(collect_forum_contributors(platforms, topics))
    )
    lines.extend(render_forums(topics))
    lines.extend(
        render_issues(
            issues,
            config["issues"],
            [platform["name"] for platform in config.get("platforms", [])],
            issues_refreshed,
        )
    )
    return render_hidden_data(data) + "\n" + "\n".join(lines).rstrip() + "\n"


def write_page(output_path: Path, content: str, previous_text: str) -> bool:
    """Write ``content`` unless only the generated timestamp changed."""
    unchanged = without_generated_line(content) == without_generated_line(previous_text)
    if unchanged:
        # Avoid churning the timestamp (and pushing to the Wiki) without data changes.
        content = previous_text
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return unchanged


def main() -> int:
    """Generate the Wiki page using the Wiki page itself for config and state."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--wiki", default="generated/community-and-maintenance.md")
    parser.add_argument("--output", default=None)
    parser.add_argument("--github-token", default=None)
    args = parser.parse_args()

    wiki_path = ROOT / args.wiki
    if not wiki_path.exists():
        print(f"ERROR: Wiki page not found: {wiki_path}", file=sys.stderr)
        return 1
    previous_text = wiki_path.read_text(encoding="utf-8")
    data = parse_wiki_data(previous_text)
    if data is None:
        print(
            "ERROR: Wiki page has no valid hidden pydaikin-wiki-data block.",
            file=sys.stderr,
        )
        return 1

    token = (
        args.github_token
        or os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
    )

    platforms = collect_platforms(data["config"])
    topics, topic_state, successful = collect_topics(data["config"], data["state"])
    issues, issues_refreshed = fetch_issues(
        data["config"]["issues"], data["state"], token
    )
    data["state"] = {
        "topics": topic_state,
        "issues": {str(issue["number"]): issue for issue in issues},
    }

    output_path = ROOT / (args.output or args.wiki)
    unchanged = write_page(
        output_path,
        render_page(data, platforms, topics, issues, issues_refreshed),
        previous_text,
    )

    print(f"Generated {output_path}")
    if unchanged:
        print("No changes detected; kept the existing generated timestamp")
    print(f"Refreshed {successful}/{len(topics)} forum topics")
    print(
        f"Tracked {len(issues)} GitHub issues"
        + ("" if issues_refreshed else " (stale)")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
