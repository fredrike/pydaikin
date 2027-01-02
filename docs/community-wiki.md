# Community and maintenance Wiki pipeline

This repository includes a GitHub Actions workflow that generates a GitHub Wiki
page (`Community-and-Maintenance.md`) with:

1. Contributors for each configured Daikin platform, based on Git history of its source files, with
   contact links (GitHub profile or email).
2. Forum participants per platform and activity metadata for Daikin topics on the Home Assistant
   Community forum.
3. Daikin-labeled issues in `home-assistant/core`, with issue reporters and comment counts per
   platform.

## Files

- `.github/workflows/update-community-wiki.yml` — scheduled and push-triggered workflow
- `scripts/generate_community_wiki.py` — standard-library generator
- `generated/community-and-maintenance.md` — local review copy (gitignored; contains the same
  hidden data block)

None of these files are part of the installed `pydaikin` package or wheel.

## Hidden Wiki data is the source of truth

The generated Wiki page starts with a hidden HTML comment containing JSON:

```markdown
<!-- pydaikin-wiki-data
{
  "schema": 1,
  "config": { ... },
  "state": { "topics": { ... }, "issues": { ... } }
}
-->

# PyDaikin – Community and Maintenance
...
```

An HTML comment is used rather than YAML front-matter because GitHub renders YAML front-matter on
Wiki pages as a visible table, while HTML comments are hidden when the page is rendered and remain
intact in the raw Wiki Markdown. The comment is public in the page source, so never put secrets in
it.

`config` defines platforms, commit email to GitHub user mappings, monitored forum topics and GitHub
issue settings; `state` holds the last successful snapshots (latest post numbers, forum participants
and issue details).

The workflow reads the existing Wiki page, refreshes the API data, and pushes the updated page back
to the Wiki. **Nothing is committed to the source repository** — adding topics or changing platform
mappings is done by editing the hidden JSON block on the Wiki page itself. If a topic or the GitHub
API cannot be reached, the last saved snapshot is retained and marked stale in the Wiki. If *no*
forum topic can be refreshed (for example during a Cloudflare challenge), the generator emits a
warning, skips publishing, and leaves the existing Wiki page untouched.

### Configuration keys

- `github_users`: maps commit author email addresses to GitHub user IDs. The Wiki shows a GitHub
  profile link when mapped, or a `mailto:` link to the commit author email otherwise, so
  contributors can be contacted.
- `platforms`: platform display names and their implementation files. A platform can contain
  multiple files; a file can be listed under more than one platform.
- `forums`: topic `name`, `topic_id`, canonical `url`, `start_post`, `category` and related
  `platforms` (referencing names from `platforms`). `start_post` is the baseline used when no state
  exists yet (`0` counts all existing posts as new on the first run); subsequent runs use the
  `last_post_number` stored in `state.topics`.
- `issues`: `repository`, `label`, `max_issues`, `open_limit`, `recent_closed_limit` and
  `platform_keywords` used to classify issue titles into platforms.

Statistics reflect commit authorship, not PR authorship or review activity. Squash merges may
therefore attribute work to the person who created the squash commit. `git log --follow` follows
file renames and excludes merge commits and bot accounts; commit hashes are deduplicated across
the configured files within each platform.

## Monitored sources

The bootstrap configuration monitors 30 Daikin-related Home Assistant Community topics, including
all topics where @fredrike participated, and the `integration: daikin` label in
`home-assistant/core` (via the GitHub Issues search API). The generated page includes:

- Git contributor tables per platform with contact links.
- "Forum contributors by platform": forum user, post count and number of topics.
- "Home Assistant Community discussions": activity metadata for each monitored topic.
- "Home Assistant Core Daikin issues": open issues, recently updated closed issues and
  "Issue reporters by platform" (GitHub user, issues, comments, last report).

## Enable and authorize the GitHub Wiki

1. Enable the Wiki for the pydaikin repository.
2. The bootstrap `Community-and-Maintenance.md` page (including configuration and monitoring
   state) has been pushed to the Wiki; the workflow requires this page to exist.
3. Create a classic personal access token with the `public_repo` scope that can push to the
   repository Wiki (fine-grained tokens are not reliable for `.wiki.git` pushes).
4. Add it as a repository Actions secret named `WIKI_TOKEN`.

The built-in `GITHUB_TOKEN` is used for authenticated GitHub Issues search requests. `WIKI_TOKEN`
is used to clone and push the separate `.wiki.git` repository.

The workflow assumes the default branch is named `master`.

## Run locally

From the repository root:

```bash
python scripts/generate_community_wiki.py
```

No third-party Python packages are required; the script uses the standard library and the local Git
executable. It reads `generated/community-and-maintenance.md` (or the `--wiki` path, so state carries
over between runs) and overwrites it with the refreshed page. To review a published Wiki page
locally, copy `Community-and-Maintenance.md` from the Wiki clone to
`generated/community-and-maintenance.md` before running the script.

## Workflow behavior

- Runs on pushes to `master` that affect source, scripts or the workflow.
- Runs daily at 03:17 UTC to monitor forum and issue activity.
- Can be started manually using GitHub Actions → Update community and maintenance Wiki → Run workflow.
- Publishes only when the Wiki Markdown changes; the generated timestamp is preserved when API
  data is unchanged, so routine runs do not create empty commits.
- Spaces forum requests and retries transient `403`/`429`/`5xx` errors with backoff, alternating
  between `/t/{id}.json` and `/t/{id}/1.json`.
- Skips publishing on a total forum outage (exit code 2) while warning in the Actions log; partial
  failures keep the last saved snapshot with a per-topic stale marker.
- Serializes runs to avoid concurrent Wiki updates.

GitHub scheduled workflows can be delayed during periods of high load and should not be treated as
real-time alerts.

## Limitations

- The forum monitor reads public Discourse topic JSON; it does not scrape or archive full post bodies.
- It detects activity through the topic's latest post number and records the latest poster and activity time.
- GitHub issue statistics are derived from search results (issue authors and comment counts), not
  from individual comment participants.
- It does not create GitHub Issues or send notifications.
- Contributor attribution is based on Git author metadata; PR-level attribution would require a
  GitHub API stage and a policy for squash merges and co-authors.
