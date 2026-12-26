import base64

import pytest
from aiohttp import web

from addonsync.resolve import IN_STORE, STORE_UNKNOWN, repo_from_url
from addonsync.sync import MARKER, looks_like_app
from addonsync.web import create_app

APP = 'name: Demo\nversion: "1.0.0"\nslug: demo\ndescription: A demo\n'
SECRET = "github_pat_OTHER"


@pytest.mark.parametrize("url,repo", [
    (f"https://x-access-token:{SECRET}@github.com/Org/app", "Org/app"),
    (f"https://{SECRET}@github.com/Org/app.git#release", "Org/app"),
    ("https://github.com/Org/my.app/", "Org/my.app"),
    ("git@github.com:Org/app.git", "Org/app"),
    ("https://github.com/Org/app#feat/x", "Org/app"),
    ("https://notgithub.com/Org/app", None),
    ("https://gitlab.com/Org/app", None),
    ("local", None),
])
def test_repo_from_url(url, repo):
    assert repo_from_url(url) == repo


def test_looks_like_app():
    assert looks_like_app(APP)
    assert looks_like_app('{\n  "name": "a",\n  "version": "1",\n  "slug": "a",\n  "description": "d"\n}')
    assert not looks_like_app("esphome:\n  name: x\n")


class World:
    """Fake GitHub and Supervisor on top of real bare git repos."""

    def __init__(self, remotes):
        self.remotes, self.repos, self.moved = remotes, {}, {}
        self.sources, self.store_ok, self.list_ok, self.calls = ["core", "local"], True, True, []

    def add(self, full_name, files, **info):
        remote = self.remotes(full_name)
        remote.commit(files)
        self.repos[full_name] = {"files": files, "remote": remote, "info": {
            "full_name": full_name, "name": full_name.split("/")[1], "default_branch": "main",
            "pushed_at": "1", "private": True, **info}}
        return remote

    async def handle(self, request):
        path = request.path
        self.calls.append(path)
        missing = web.json_response({"message": "Not Found"}, status=404)
        if path == "/store":
            if not self.store_ok:
                return web.json_response({"result": "error"}, status=500)
            return web.json_response({"result": "ok", "data": {"repositories": [{"source": s} for s in self.sources]}})
        if path == "/store/reload":
            return web.json_response({"result": "ok"})
        if path == "/user":
            return web.json_response({"login": "me"})
        if path == "/orgs/Org/repos":
            if not self.list_ok:
                return web.json_response({"message": "boom"}, status=500)
            infos = [r["info"] for n, r in self.repos.items() if n.startswith("Org/")]
            page = int(request.query["page"])
            return web.json_response(infos[(page - 1) * 100:page * 100])
        if path.startswith("/repos/"):
            _, _, owner, name, *rest = path.split("/")
            full = f"{owner}/{name}"
            full = next((n for n in [*self.moved, *self.repos] if n.lower() == full.lower()), full)
            if full in self.moved:
                raise web.HTTPMovedPermanently("/".join([f"/repos/{self.moved[full]}", *rest]))
            if full not in self.repos:
                return missing
            repo = self.repos[full]
            if not rest:
                return web.json_response(repo["info"])
            if rest[:2] == ["git", "trees"]:
                if not repo["files"].keys() - {"_"}:
                    return web.json_response({"message": "Git Repository is empty."}, status=409)
                return web.json_response({"tree": [{"path": p, "type": "blob"} for p in repo["files"]]})
            if rest[0] == "contents":
                text = repo["files"]["/".join(rest[1:])]
                return web.json_response({"content": base64.encodebytes(text.encode()).decode()})
            if rest[0] == "commits":
                return web.json_response({"sha": "f" * 40})
            if rest == ["pulls"]:
                return web.json_response([])
        return missing


@pytest.fixture
async def world(remotes, aiohttp_server, aiohttp_client, tmp_path):
    w = World(remotes)
    fake = web.Application()
    fake.router.add_route("*", "/{tail:.*}", w.handle)
    base = str((await aiohttp_server(fake)).make_url("")).rstrip("/")
    w.addons = tmp_path / "addons"

    async def client(repositories=("Org/*",), exclude=()):
        return await aiohttp_client(create_app(
            {"github_token": "tok", "repositories": [{"repo": r} if isinstance(r, str) else r for r in repositories],
             "exclude": list(exclude)},
            tmp_path / "data", w.addons, api=base, remote_base=remotes.base,
            supervisor_token="sup", supervisor_api=base, background_sync=False,
        ))

    w.client = client
    return w


async def sync(client):
    resp = await client.post("/api/sync", json={})
    assert resp.status == 200
    return (await resp.json())["results"]


async def state(client):
    return await (await client.get("/api/state")).json()


def synced(w):
    return sorted(p.name for p in w.addons.iterdir()) if w.addons.exists() else []


async def test_wildcard_finds_only_repos_with_apps(world):
    world.add("Org/one", {"one/config.yaml": APP})
    world.add("Org/pub", {"config.yaml": APP}, private=False)
    world.add("Org/notes", {"README.md": "x"})
    world.add("Org/esp", {"dev/config.yaml": "esphome:\n  name: x\n"})
    world.add("Org/deep", {"a/b/config.yaml": APP})
    world.add("Org/old", {"old/config.yaml": APP}, archived=True)
    world.add("Org/forked", {"forked/config.yaml": APP}, fork=True)
    world.add("Org/parked", {"parked/config.yaml": APP})
    world.add("Org/parked2", {"parked2/config.yaml": APP})
    client = await world.client(exclude=["Parked", "org/parked2"])
    assert set(await sync(client)) == {"Org/one", "Org/pub"}
    assert synced(world) == ["one", "pub"]


async def test_wildcard_copies_only_real_app_folders(world):
    world.add("Org/mix", {"app/config.yaml": APP, "dev/config.yaml": "esphome:\n"})
    await sync(await world.client())
    assert synced(world) == ["app"]


async def test_new_repo_is_picked_up_later(world):
    client = await world.client()
    assert await sync(client) == {}
    world.add("Org/one", {"one/config.yaml": APP})
    assert set(await sync(client)) == {"Org/one"}


async def test_unchanged_repos_are_not_read_again(world):
    world.add("Org/one", {"one/config.yaml": APP})
    client = await world.client()
    await sync(client)
    await sync(client)
    assert world.calls.count("/repos/Org/one/git/trees/main") == 1


@pytest.mark.parametrize("repositories", [("Org/*",), ("Org/one",)])
async def test_repo_in_store_with_another_token_is_skipped(world, repositories, caplog):
    world.add("Org/one", {"one/config.yaml": APP})
    world.sources.append(f"https://x-access-token:{SECRET}@github.com/org/ONE#release")
    client = await world.client(repositories)
    assert (await sync(client))["Org/one"]["skipped"] == [IN_STORE]
    assert synced(world) == []
    data = await state(client)
    assert data["repos"][0]["blocked"] == IN_STORE
    assert SECRET not in str(data) and SECRET not in caplog.text


@pytest.mark.parametrize("redirects", [True, False])
async def test_store_address_from_before_a_move_counts(world, redirects):
    world.add("Org/one", {"one/config.yaml": APP})
    if redirects:
        world.moved["Me/one"] = "Org/one"
    world.sources.append(f"https://{SECRET}@github.com/Me/one")
    assert (await sync(await world.client()))["Org/one"]["skipped"] == [IN_STORE]


async def test_same_name_from_a_different_known_owner_is_not_skipped(world):
    world.add("Org/one", {"one/config.yaml": APP})
    world.add("Other/one", {"x/config.yaml": APP})
    world.sources.append("https://github.com/Other/one")
    assert (await sync(await world.client()))["Org/one"]["addons"] == ["one"]


async def test_unreadable_store_installs_nothing_new_but_updates(world):
    remote = world.add("Org/one", {"one/config.yaml": APP})
    client = await world.client()
    await sync(client)
    world.add("Org/two", {"two/config.yaml": APP})
    remote.commit({"one/config.yaml": APP + "x: 1\n"})
    world.store_ok = False
    results = await sync(client)
    assert results["Org/two"]["skipped"] == [STORE_UNKNOWN]
    assert results["Org/one"]["changed"] is True
    world.store_ok = True
    assert (await sync(client))["Org/two"]["addons"] == ["two"]


async def test_already_synced_repo_keeps_updating_when_added_to_store(world):
    world.add("Org/one", {"one/config.yaml": APP})
    client = await world.client()
    await sync(client)
    world.sources.append("https://github.com/Org/one")
    assert (await sync(client))["Org/one"]["addons"] == ["one"]


@pytest.mark.parametrize("redirects", [True, False])
async def test_synced_folder_follows_a_moved_repo(world, redirects):
    world.add("Org/one", {"one/config.yaml": APP})
    if redirects:
        world.moved["Me/one"] = "Org/one"
    folder = world.addons / "one"
    folder.mkdir(parents=True)
    (folder / MARKER).write_text("Me/one\n")
    result = (await sync(await world.client()))["Org/one"]
    assert result["skipped"] == [] and result["addons"] == ["one"]
    assert (folder / MARKER).read_text() == "Org/one\n"


async def test_explicit_entry_wins_over_wildcard(world):
    world.add("Org/one", {"one/config.yaml": APP})
    world.moved["Me/one"] = "Org/one"
    client = await world.client(["Org/*", {"repo": "Me/one", "branch": "main"}])
    assert [r["repo"] for r in (await state(client))["repos"]] == ["Me/one"]


async def test_listing_failure_keeps_known_repos_and_is_shown(world):
    world.add("Org/one", {"one/config.yaml": APP})
    client = await world.client()
    await sync(client)
    world.list_ok = False
    data = await state(client)
    assert [r["repo"] for r in data["repos"]] == ["Org/one"]
    assert data["discovery_errors"] == ["Could not list Org/*: boom"]


async def test_empty_repo_and_paging(world):
    world.add("Org/empty", {"_": ""})
    for i in range(100):
        world.repos[f"Org/r{i}"] = {"files": {"README.md": ""}, "info": {
            "full_name": f"Org/r{i}", "name": f"r{i}", "default_branch": "main", "pushed_at": "1"}}
    world.add("Org/zlast", {"zlast/config.yaml": APP})
    assert set(await sync(await world.client())) == {"Org/zlast"}


async def test_repo_outside_the_list_stays_unreachable(world):
    world.add("Org/notes", {"README.md": "x"})
    client = await world.client()
    assert (await client.get("/api/repos/Org/notes/pulls/1")).status == 404
