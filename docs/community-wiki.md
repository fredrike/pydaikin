# Community and maintenance Wiki pipeline

This repository includes a GitHub Actions workflow that generates a GitHub Wiki
page (`Community-and-Maintenance.md`) with:

1. Contributors for each configured Daikin platform, based on Git history of its source files, with
   contact links (GitHub profile or email).
2. Forum participants per platform and activity metadata for selected Home Assistant Community
   forum topics.

## Files

- `.github/workflows/update-community-wiki.yml` — scheduled and push-triggered workflow
- `scripts/generate_community_wiki.py` — standard-library generator
- `config/platforms.json` — platform names, source files and email-to-GitHub user mapping
- `config/forums.json` — monitored Discourse topics and their platform mapping
- `generated/forum-state.json` — last successful topic snapshot (committed so subsequent runs detect changes)
- `generated/.gitkeep` — keeps the generated directory in the repository

None of these files are part of the installed `pydaikin` package or wheel.

## Configure platform-to-file mapping

Edit `config/platforms.json` to list the actual platform implementation paths, for example:

```json
{
  "github_users": {
    "contributor@example.com": "github-username"
  },
  "platforms": [
    {
      "name": "Platform display name",
      "files": [
        "pydaikin/path/to/platform_module.py",
        "pydaikin/path/to/platform_helpers.py"
      ]
    }
  ]
}
```

- A platform can contain multiple files; a file can be listed under more than one platform.
- `git log --follow` follows file renames and excludes merge commits and bot accounts.
- `github_users` maps commit author emails to GitHub user IDs; the Wiki shows a GitHub profile link
  when mapped, or a `mailto:` link to the commit author email otherwise, so contributors can be
  contacted.
- Statistics reflect commit authorship, not PR authorship or review activity. Squash merges may
  therefore attribute work to the person who created the squash commit.
- Commit hashes are deduplicated across the configured files within each platform.

## Forum configuration

`config/forums.json` monitors seven Daikin topics on the Home Assistant Community forum:

- BRP069C4x wifi adapter and local api (945782)
- Daikin AC Integration BRP069C4x (270936)
- BRP084C44 Wifi Controller - what do we know about integration? (607121)
- 2026.9 version and daikin integration issue (1023772)
- Daikin airbase - testing new version of pydaikin (584104)
- Daikin app controller firmware update from 1.19.0 to 2.8.0, now it is broken! (606408)
- Support for Daikin AirBase units (102622)

Each topic lists the platform names from `config/platforms.json` it relates to, so the generated
page includes a "Forum contributors by platform" statistics table (forum user, post count and number
of topics) alongside the Git contributor tables.

`start_post` is the baseline used when no state exists yet (set to `0` so all existing posts count
as new on the first run). Subsequent runs compare the latest post number with the value stored in
`generated/forum-state.json`, which also stores participant counts so forum statistics survive a
failed refresh. If a topic cannot be reached, the last saved snapshot is retained and marked stale
in the Wiki.

## Enable and authorize the GitHub Wiki

1. Enable the Wiki for the pydaikin repository.
2. If the Wiki has never been initialized, create its first page once in GitHub.
3. Create a fine-grained personal access token or GitHub App credential that can write to the repository Wiki.
4. Add it as a repository Actions secret named `WIKI_TOKEN`.

The workflow uses the built-in `GITHUB_TOKEN` to commit `generated/forum-state.json` to the source
repository. `WIKI_TOKEN` is used only to push the generated Wiki page to the separate `.wiki.git`
repository.

The workflow assumes the default branch is named `master`.

## Run locally

From the repository root:

```bash
python scripts/generate_community_wiki.py
```

No third-party Python packages are required; the script uses the standard library and the local Git
executable. It writes `generated/community-and-maintenance.md` and `generated/forum-state.json`.
Review the generated Markdown before the first publication.

## Workflow behavior

- Runs on pushes to `master` that affect source, config, scripts or the workflow.
- Runs daily at 03:17 UTC to monitor forum activity.
- Can be started manually using GitHub Actions → Update community and maintenance Wiki → Run workflow.
- Publishes only when the Wiki Markdown changes.
- Serializes runs to avoid concurrent state/Wiki updates.

GitHub scheduled workflows can be delayed during periods of high load and should not be treated as
real-time alerts.

## Limitations

- The forum monitor reads public Discourse topic JSON; it does not scrape or archive full post bodies.
- It detects activity through the topic's latest post number and records the latest poster and activity time.
- It does not create GitHub Issues or send notifications.
- Contributor attribution is based on Git author metadata; PR-level attribution would require a
  GitHub API stage and a policy for squash merges and co-authors.
