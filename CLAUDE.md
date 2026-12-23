# ha-private-addon-sync

## Pull requests

These are the same in every one of Adam's repos; change them in all of them or none.

- Work goes on a `claude/<short-topic>` branch made from `main`, in small commits with plain messages. Never push to `main`, force-push, delete a branch or merge; Adam reviews and merges.
- Every pull request aims at `main`, never at another branch (a PR merged into a branch that is already in `main` never reaches `main`). If it needs another PR merged first, say which.
- Open a PR as a draft, and mark it ready only once it is done and tested (on the real device where it can be). Adam merges only ready PRs. The description says what changed and why, how to test it, and anything risky (wiring, mains power, flashing a device, Home Assistant changes).
- Before changing a ready PR, put it back to draft (`gh pr ready --undo`) and say why in a PR comment; mark it ready again when done. Before pushing to a PR's branch, check it is still open (`gh pr view <n> --json state`); once it is merged, changes go in a new PR from `main`. Never edit a merged PR's description to cover unmerged work.
- Every pull request includes a changelog entry in this repo's `private_addon_sync/CHANGELOG.md`: newest first, in plain language, saying what changed and what to do after merging. If there is none yet, the PR starts one.
- Home Assistant and ESPHome changes are delivered as files in the PR for Adam to apply. Never write to Home Assistant directly (reading its state is fine); the HA connectors are read-only on purpose, so don't look for a way around that. Give any HA-side setup as steps for Adam. Install anything on Home Assistant only through the Apps store or HACS, with Adam's approval, never through the Supervisor API.

## Permissions

- This repo is public, so it doesn't ship a Claude Code `.claude/settings.json`. When a task needs `git push` or a pull request and pushing isn't already allowed in the session, ask the user at the start of that session whether to add the git-push rule: allow branch pushes, creating branches and pull requests; block force-pushes, pushes to `main` or `master`, deletes and merges. Don't push until they say yes.
