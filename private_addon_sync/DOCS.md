# Private Add-on Sync

Home Assistant's add-on store can't add private GitHub repositories. This
add-on fetches them with a GitHub token and copies each add-on folder into
`/addons`, where it shows up under **Local add-ons**. When a repo changes, it
reloads the store so the new version appears as an update.

It also adds an **Add-on Sync** panel to the sidebar where you can:

- see each repo, which add-ons it installed, and whether GitHub has newer commits
- open a pull request, read its diff, and approve, merge or close it
- tick repos and **Pull selected** to install their latest code right away

## Token

The token needs read access to pull add-ons, and write access to approve,
merge or close pull requests from the panel.

- **Fine-grained token (recommended):** GitHub → Settings → Developer settings →
  Fine-grained tokens. Limit it to the repos you list here (for
  `your-org/*`: resource owner `your-org`, **All repositories**), with
  **Contents: Read and write** and **Pull requests: Read and write**
  (read-only for both if you only want to view and pull).
- **Classic token:** the `repo` scope. It can reach every private repo you have.

GitHub never lets you approve a pull request you opened yourself, so the
Approve button is disabled on your own pull requests. You can still merge them.

## Configuration

```yaml
github_token: github_pat_xxx
repositories:
  - repo: your-name/your-private-addons
  - repo: your-name/another-repo
    branch: dev
sync_interval_minutes: 60
```

Or everything in an organization, except what you exclude:

```yaml
github_token: github_pat_xxx
repositories:
  - repo: your-org/*
exclude:
  - parked-project
sync_interval_minutes: 60
```

- `repositories`: `owner/name`, plus an optional `branch` (default branch if
  omitted). Every folder with a `config.yaml` (or `.yml`/`.json`) at the repo
  root or one level down is installed. A root-level add-on is named after the
  repo. Only these repos are reachable from the panel.
- `your-org/*` as a `repo`: finds every repo of that organization or user that
  holds an app, private or public, including ones you add later. It uses each
  repo's default branch and leaves out archived repos and forks. To use another
  branch for one repo, list that repo on its own line as well.
- `exclude`: repos that `*` should leave out, as `name` or `owner/name`. It
  doesn't affect repos listed on their own line.
- `sync_interval_minutes`: how often to pull automatically. `0` pulls once at
  start; after that use **Pull selected** in the panel.

## Repos the app store already has

A repo that you already added to the app store (⋮ → Repositories), with a token
in its address or without one, is **skipped**, so you don't get a second copy of
its apps. The panel shows it as **Not synced**, and you can still handle its pull
requests there. An address from before the repo was renamed or moved counts too.

- Whether the app is installed doesn't matter, only whether the repo is in the store.
- Apps this add-on already synced keep updating, even if you add their repo to
  the store later.
- If the store can't be read, nothing new is installed until it can.
- To switch a repo to this add-on, back up its app and uninstall it, then remove
  the repo from the store. The synced copy is a separate app and starts with its
  own settings.

## Notes

- Excluding or removing a repo stops its updates but leaves its synced folder in
  `/addons`.

- Add-ons install to `/addons/<folder name>`. A folder that already exists and
  wasn't created by this add-on (for example one you copied by hand) is left
  alone and shown as skipped; delete it once and the next pull takes over.
- **Pull after merge** pulls the repo right after merging, when the pull
  request targets the branch this add-on installs from.
- Uninstalling this add-on leaves the synced add-ons in place.
- Local add-ons build on your Home Assistant host, so the first install and
  each update take a little longer than prebuilt images.
