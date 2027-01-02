#!/usr/bin/env python3
"""Generate a pydaikin contributor and Home Assistant forum Wiki page."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
from typing import Any
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
UNIT_SEPARATOR = "\x1f"


def load_json(path: Path) -> dict[str, Any]:
    """Load a JSON document from ``path``."""
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, value: dict[str, Any]) -> None:
    """Write ``value`` as indented JSON to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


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
    url = f"https://community.home-assistant.io/t/{topic_id}.json"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "pydaikin-community-monitor/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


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


def render_contributors(platforms: list[dict[str, Any]]) -> list[str]:
    """Render the Markdown contributor tables for all platforms."""
    lines = ["## Platform contributors", ""]
    if not platforms:
        lines += [
            "_No platforms are configured yet. Add platform names and source-file paths to "
            "`config/platforms.json`._",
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


def collect_topics(
    forums_config: dict[str, Any], state: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
    """Fetch topic snapshots and build the updated monitoring state."""
    topics = []
    new_state = {"topics": dict(state.get("topics", {}))}
    successful = 0

    for forum in forums_config.get("forums", []):
        snapshot, refreshed = topic_snapshot(forum, state)
        topics.append(snapshot)
        if refreshed:
            successful += 1
            new_state["topics"][str(forum["topic_id"])] = {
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
    return topics, new_state, successful


def render_page(platforms: list[dict[str, Any]], topics: list[dict[str, Any]]) -> str:
    """Render the complete Wiki Markdown document."""
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    lines = [
        "# PyDaikin – Community and Maintenance",
        "",
        f"_Generated: {now}_",
        "",
        "This page is generated automatically. Contributor statistics are based on "
        "non-merge Git commits affecting the configured platform files. Forum activity "
        "is read from the Home Assistant Community Discourse API.",
        "",
    ]
    lines.extend(render_contributors(platforms))
    lines.extend(
        render_forum_contributors(collect_forum_contributors(platforms, topics))
    )
    lines.extend(render_forums(topics))
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    """Generate the community Wiki page and update the forum state file."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--platforms", default="config/platforms.json")
    parser.add_argument("--forums", default="config/forums.json")
    parser.add_argument("--state", default="generated/forum-state.json")
    parser.add_argument("--output", default="generated/community-and-maintenance.md")
    args = parser.parse_args()

    platforms_config = load_json(ROOT / args.platforms)
    forums_config = load_json(ROOT / args.forums)
    state_path = ROOT / args.state
    state = load_json(state_path) if state_path.exists() else {"topics": {}}

    platforms = collect_platforms(platforms_config)
    topics, new_state, successful = collect_topics(forums_config, state)
    output_path = ROOT / args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_page(platforms, topics), encoding="utf-8")
    write_json(state_path, new_state)

    print(f"Generated {output_path.relative_to(ROOT)}")
    print(f"Refreshed {successful}/{len(topics)} forum topics")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
