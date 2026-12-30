# Private Add-on Sync

A Home Assistant add-on that installs add-ons from **private** GitHub
repositories using a personal access token, with a sidebar panel to review,
approve, merge or close their pull requests and pull updates on demand.

## Install

1. Settings → Add-ons → Add-on store → ⋮ → Repositories, add
   `https://github.com/HomeAssDonkey/ha-private-addon-sync`.
2. Install **Private Add-on Sync**, set `github_token` and `repositories`
   (`your-org/*` finds every repo with an app), then start it.
3. Your private add-ons appear under **Local add-ons**, and **Add-on Sync**
   appears in the sidebar.

See [private_addon_sync/DOCS.md](private_addon_sync/DOCS.md) for details.

## Develop

```bash
python -m venv .venv
.venv/Scripts/python -m pip install aiohttp pytest pytest-aiohttp pytest-asyncio
.venv/Scripts/python -m pytest
```

- `private_addon_sync/app/addonsync/sync.py`: git fetch and mirroring into `/addons`
- `resolve.py`: which repos to sync (`owner/*`, `exclude`, repos the store already has)
- `github.py`: GitHub REST calls
- `web.py`: API and panel server (ingress on port 8099)
- `static/`: the panel (no build step)
