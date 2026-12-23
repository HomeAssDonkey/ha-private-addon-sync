# ha-private-addon-sync

## Pull requests

@.claude/shared-rules.md

The shared rules above are synced from `HomeAssDonkey/claude-repo-template`; change them there. If they didn't load: never push to `main`, never merge; Adam merges.

This repo's changelog is `private_addon_sync/CHANGELOG.md`.

## Permissions

- This repo is public, so its Claude Code `.claude/settings.json` holds only the push-guard hook, no push-permission rules. When a task needs `git push` or a pull request and pushing isn't already allowed in the session, ask the user at the start of that session whether to add the git-push rule: allow branch pushes, creating branches and pull requests; block force-pushes, pushes to `main` or `master`, deletes and merges. Don't push until they say yes.
