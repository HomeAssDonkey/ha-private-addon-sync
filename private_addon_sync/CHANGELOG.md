# Changelog

## Unreleased

- **Claude's rules now come from one place.** The pull request rules that were repeated in `CLAUDE.md` now live in `HomeAssDonkey/claude-repo-template` and are copied into this repo's `.claude/` folder automatically; `CLAUDE.md` just points to `.claude/shared-rules.md`. New with it: a push guard (`.claude/hooks/guard-push`) that stops Claude from pushing to `main`, force-pushing or deleting branches, and short rules on making new repos from the template and on line endings. Nothing in the project itself changed.
  After merging: nothing. Later rule changes arrive on `main` as commits named "Sync shared Claude rules"; they need no review here.
- The pull request rules in `CLAUDE.md` are now the same in all of Adam's repos: every PR aims at `main`, stays a draft until it is done and tested, and goes back to draft (with a comment saying why) before it is changed. So: merge only PRs that aren't drafts. Nothing in the project itself changed.
  After merging: nothing to do.
- **The repository moved to the `HomeAssDonkey` GitHub organisation.** Links, clone addresses and add-on repository addresses in this repo now use `HomeAssDonkey/…` instead of `A7QG59F2/…`. The old addresses still redirect, so nothing breaks in the meantime.
  After merging: in Home Assistant, replace the old add-on repository address with `https://github.com/HomeAssDonkey/ha-private-addon-sync`, then reload the store.

## 0.3.0

- **`your-org/*` syncs every repo with an app in it**, private or public,
  including ones added later. New `exclude` setting for repos to leave out.
  After merging: update Private Add-on Sync, set `repositories` to one entry,
  `your-org/*`, and add anything you don't want to `exclude`. The token needs
  resource owner `your-org` and **All repositories**.
- **Repos the app store already has are skipped**, so an app added with a token
  in its address doesn't show up twice. This also applies to repos listed one by
  one, unless this add-on already synced them.
  After merging: nothing.
- Synced apps keep updating after their repo is renamed or moved to another
  owner. Before, they were skipped as "already installed from" the old name.
  After merging: nothing.

## 0.2.0

- New **Add-on Sync** sidebar panel: see each repo's open pull requests with
  their diffs, and approve, merge or close them.
  After merging: update Private Add-on Sync in Home Assistant. For Approve,
  Merge and Close, the token needs write access: a fine-grained token needs
  **Contents** and **Pull requests** set to *Read and write* (a classic `repo`
  token already works).
- **Pull selected** installs the latest code from ticked repos right away, and
  **Pull after merge** does it straight after merging.
  After merging: nothing.
- The add-on is rewritten in Python so it can serve the panel. Settings are
  unchanged.
  After merging: nothing.
- CLAUDE.md spells out the coworker workflow (branch + PR, Adam merges, Home
  Assistant changes arrive as files).
  After merging: nothing.
- No Claude Code `.claude/settings.json` in this public repo. CLAUDE.md now
  tells Claude to ask, in each session that needs to push, whether to add the
  git-push rule. Every PR now carries a changelog entry (see CLAUDE.md).
  After merging: nothing.

## 0.1.0

- First release: sync add-ons from private GitHub repos into Local add-ons.
