"""HTTP API and sidebar panel."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

import aiohttp
from aiohttp import web

from .github import GitHub, GitHubError
from .resolve import Resolver
from .sync import Syncer

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
INGRESS_IP = "172.30.32.2"

OPTIONS = web.AppKey("options", dict)
SYNCER = web.AppKey("syncer", Syncer)
GH = web.AppKey("github", GitHub)
RESOLVER = web.AppKey("resolver", Resolver)


async def _configured(request: web.Request) -> dict:
    """The configured or found entry for the {owner}/{name} in the URL; 404 for anything else."""
    repo = f"{request.match_info['owner']}/{request.match_info['name']}"
    for entry in await request.app[RESOLVER].ready():
        if entry["repo"].lower() == repo.lower():
            return entry
    raise web.HTTPNotFound(text='{"error": "That repository is not configured."}', content_type="application/json")


def _pull_summary(pr: dict) -> dict:
    return {
        "number": pr["number"],
        "title": pr["title"],
        "author": (pr.get("user") or {}).get("login"),
        "draft": pr.get("draft", False),
        "head": pr["head"]["ref"],
        "base": pr["base"]["ref"],
        "updated_at": pr.get("updated_at"),
        "html_url": pr.get("html_url"),
    }


async def repo_status(app: web.Application, entry: dict) -> dict:
    repo = entry["repo"]
    record = app[SYNCER].state.get(repo, {})
    out = {
        "repo": repo,
        "branch": entry.get("branch") or None,
        "html_url": f"https://github.com/{repo}",
        "installed_sha": record.get("sha"),
        "synced_at": record.get("synced_at"),
        "addons": record.get("addons", []),
        "skipped": record.get("skipped", []),
        "sync_error": record.get("error"),
        "blocked": entry.get("blocked"),
        "discovered": bool(entry.get("discovered")),
        "remote_sha": None,
        "pulls": [],
        "github_error": None,
    }
    gh = app[GH]
    try:
        ref = entry.get("branch") or (await gh.repo(repo))["default_branch"]
        out["branch"] = ref
        remote_sha, pulls = await asyncio.gather(gh.head_sha(repo, ref), gh.pulls(repo))
        out["remote_sha"] = remote_sha
        out["pulls"] = [_pull_summary(p) for p in pulls]
    except GitHubError as err:
        out["github_error"] = err.message
    except aiohttp.ClientError as err:
        out["github_error"] = f"Could not reach GitHub: {err}"
    return out


async def get_state(request: web.Request) -> web.Response:
    app = request.app
    login, login_error = None, None
    if not app[OPTIONS].get("github_token"):
        login_error = "Set github_token in the add-on configuration."
    else:
        try:
            login = await app[GH].login()
        except (GitHubError, aiohttp.ClientError) as err:
            login_error = getattr(err, "message", None) or str(err)
    resolver = app[RESOLVER]
    entries = await resolver.refresh() if app[OPTIONS].get("github_token") else resolver.explicit
    repos = await asyncio.gather(*(repo_status(app, e) for e in entries))
    return web.json_response(
        {
            "login": login,
            "login_error": login_error,
            "discovery_errors": resolver.errors,
            "syncing": app[SYNCER].busy,
            "repos": repos,
        }
    )


async def get_pull(request: web.Request) -> web.Response:
    repo = (await _configured(request))["repo"]
    number = int(request.match_info["number"])
    gh = request.app[GH]
    pr, files = await asyncio.gather(gh.pull(repo, number), gh.pull_files(repo, number))
    login = None
    with contextlib.suppress(GitHubError):
        login = await gh.login()
    author = (pr.get("user") or {}).get("login")
    return web.json_response(
        {
            **_pull_summary(pr),
            "repo": repo,
            "body": pr.get("body") or "",
            "state": pr.get("state"),
            "merged": pr.get("merged", False),
            "mergeable": pr.get("mergeable"),
            "mergeable_state": pr.get("mergeable_state"),
            "additions": pr.get("additions", 0),
            "deletions": pr.get("deletions", 0),
            "changed_files": pr.get("changed_files", len(files)),
            "is_own": bool(login) and login == author,
            "files": [
                {
                    "filename": f["filename"],
                    "previous_filename": f.get("previous_filename"),
                    "status": f.get("status"),
                    "additions": f.get("additions", 0),
                    "deletions": f.get("deletions", 0),
                    "patch": f.get("patch"),
                    "blob_url": f.get("blob_url"),
                }
                for f in files
            ],
        }
    )


async def _body(request: web.Request) -> dict:
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text='{"error": "Expected JSON."}', content_type="application/json")
    return data if isinstance(data, dict) else {}


async def approve_pull(request: web.Request) -> web.Response:
    repo = (await _configured(request))["repo"]
    body = await _body(request)
    await request.app[GH].approve(repo, int(request.match_info["number"]), str(body.get("body") or ""))
    return web.json_response({"ok": True})


async def merge_pull(request: web.Request) -> web.Response:
    repo = (await _configured(request))["repo"]
    body = await _body(request)
    method = body.get("method", "merge")
    if method not in ("merge", "squash", "rebase"):
        raise web.HTTPBadRequest(text='{"error": "Unknown merge method."}', content_type="application/json")
    result = await request.app[GH].merge(repo, int(request.match_info["number"]), method)
    return web.json_response({"ok": True, "sha": result.get("sha")})


async def close_pull(request: web.Request) -> web.Response:
    repo = (await _configured(request))["repo"]
    await request.app[GH].close(repo, int(request.match_info["number"]))
    return web.json_response({"ok": True})


async def post_sync(request: web.Request) -> web.Response:
    body = await _body(request)
    wanted = body.get("repos")
    entries = await request.app[RESOLVER].refresh()
    if wanted is not None:
        if not isinstance(wanted, list):
            raise web.HTTPBadRequest(text='{"error": "repos must be a list."}', content_type="application/json")
        by_name = {e["repo"].lower(): e for e in entries}
        unknown = [r for r in wanted if str(r).lower() not in by_name]
        if unknown:
            return web.json_response({"error": f"Not configured: {', '.join(map(str, unknown))}"}, status=404)
        entries = [by_name[str(r).lower()] for r in wanted]
    results = await request.app[SYNCER].sync(entries)
    return web.json_response({"results": results})


async def index(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


def _guard(ingress_only: bool):
    @web.middleware
    async def middleware(request: web.Request, handler):
        if ingress_only and request.remote != INGRESS_IP:
            raise web.HTTPForbidden()
        try:
            return await handler(request)
        except GitHubError as err:
            return web.json_response({"error": err.message, "github_status": err.status}, status=502)
        except aiohttp.ClientError as err:
            return web.json_response({"error": f"Could not reach GitHub: {err}"}, status=502)

    return middleware


def create_app(
    options: dict,
    data_dir: Path,
    addons_dir: Path,
    *,
    api: str = "https://api.github.com",
    remote_base: str = "https://github.com",
    supervisor_token: str | None = None,
    supervisor_api: str = "http://supervisor",
    ingress_only: bool = False,
    background_sync: bool = True,
) -> web.Application:
    app = web.Application(middlewares=[_guard(ingress_only)])
    app[OPTIONS] = options
    token = options.get("github_token") or ""

    async def lifecycle(app: web.Application):
        session = aiohttp.ClientSession()

        async def reload_store() -> None:
            if not supervisor_token:
                log.info("Not running under the Supervisor; skipping store reload.")
                return
            log.info("Reloading the add-on store.")
            try:
                async with session.post(
                    f"{supervisor_api}/store/reload", headers={"Authorization": f"Bearer {supervisor_token}"}
                ) as resp:
                    if resp.status >= 400:
                        log.warning("Store reload failed (%s); use Check for updates in the store.", resp.status)
            except aiohttp.ClientError as err:
                log.warning("Store reload failed (%s); use Check for updates in the store.", err)

        async def store_sources() -> list[str]:
            """Addresses of every repository in the app store. They can hold tokens: never log them."""
            if not supervisor_token:
                return []
            async with session.get(
                f"{supervisor_api}/store",
                headers={"Authorization": f"Bearer {supervisor_token}"},
                raise_for_status=True,
            ) as resp:
                data = (await resp.json())["data"]
            return [r.get("source") or "" for r in data["repositories"]]

        app[GH] = GitHub(session, token, api)
        app[SYNCER] = Syncer(
            token, data_dir / "repos", addons_dir, data_dir / "state.json", remote_base, reload_store
        )
        app[RESOLVER] = Resolver(options, app[GH], app[SYNCER], store_sources)

        async def loop() -> None:
            interval = int(options.get("sync_interval_minutes", 60))
            while True:
                if token:
                    try:
                        await app[SYNCER].sync(await app[RESOLVER].refresh())
                    except Exception:  # noqa: BLE001 - keep the schedule going
                        log.exception("Sync failed; trying again next time.")
                if interval <= 0:
                    return
                await asyncio.sleep(interval * 60)

        task = asyncio.create_task(loop()) if background_sync else None
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await session.close()

    app.cleanup_ctx.append(lifecycle)
    app.router.add_get("/", index)
    app.router.add_get("/api/state", get_state)
    app.router.add_post("/api/sync", post_sync)
    pull = r"/api/repos/{owner}/{name}/pulls/{number:\d+}"
    app.router.add_get(pull, get_pull)
    app.router.add_post(pull + "/approve", approve_pull)
    app.router.add_post(pull + "/merge", merge_pull)
    app.router.add_post(pull + "/close", close_pull)
    app.router.add_static("/static", STATIC)
    return app
