"""Work out which repos to sync: explicit entries, `owner/*` wildcards, and what to leave alone."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable

import aiohttp

from .github import GitHub, GitHubError
from .sync import CONFIG_NAMES, Syncer, looks_like_app

log = logging.getLogger(__name__)

IN_STORE = "already added to the app store under its own address"
STORE_UNKNOWN = "could not check whether the app store already has it; will try again"
_GITHUB_URL = re.compile(r"(?://|@)(?:www\.)?github\.com(?::\d+)?[/:]([^/\s#]+)/([^/\s#]+?)(?:\.git)?/?(?:#.*)?$", re.I)


def repo_from_url(url: str) -> str | None:
    """owner/name from a GitHub address, dropping any token or #branch. None for anything else."""
    match = _GITHUB_URL.search(url or "")
    return f"{match[1]}/{match[2]}" if match else None


def _message(err: Exception) -> str:
    return getattr(err, "message", None) or str(err) or type(err).__name__


class Resolver:
    def __init__(
        self,
        options: dict,
        gh: GitHub,
        syncer: Syncer,
        store_sources: Callable[[], Awaitable[list[str]]],
    ) -> None:
        configured = options.get("repositories") or []
        self.explicit = [e for e in configured if not e["repo"].endswith("/*")]
        self.owners = list({e["repo"][:-2].lower(): e["repo"][:-2] for e in configured if e["repo"].endswith("/*")}.values())
        self.exclude = {str(x).lower() for x in options.get("exclude") or []}
        self.gh = gh
        self.syncer = syncer
        self.store_sources = store_sources
        self.entries: list[dict] = []
        self.errors: list[str] = []
        self._lock = asyncio.Lock()
        self._ready = False
        self._names: dict[str, str | None] = {}  # name as written -> current full name
        self._has_app: dict[str, tuple[tuple, bool]] = {}
        self._found: dict[str, list[str]] = {}  # last good result per owner

    async def ready(self) -> list[dict]:
        return self.entries if self._ready else await self.refresh()

    async def refresh(self) -> list[dict]:
        async with self._lock:
            errors: list[str] = []
            explicit_names = [await self._current_name(e["repo"]) or e["repo"] for e in self.explicit]
            entries = [dict(e, _name=n) for e, n in zip(self.explicit, explicit_names)]
            seen = {n.lower() for n in explicit_names}
            for owner in self.owners:
                for name in await self._discover(owner, errors):
                    if name.lower() not in seen:
                        seen.add(name.lower())
                        entries.append({"repo": name, "discovered": True, "_name": name})

            managed = self.syncer.managed()
            # A synced folder keeps updating after its repo is renamed or moved to another owner.
            aliases = {}
            for old in managed:
                new = await self._current_name(old)
                if new is None and self._names.get(old, "") is None:
                    # GitHub doesn't show the old address: take the one repo here with the same name.
                    same = [n for n in seen if n.split("/", 1)[1] == old.split("/", 1)[-1]]
                    new = same[0] if len(same) == 1 else None
                if new and new.lower() != old:
                    aliases[old] = new.lower()
            self.syncer.aliases = aliases
            managed |= set(aliases.values())

            store = await self._store_repos() if entries else (set(), set())
            for entry in entries:
                name = entry.pop("_name").lower()
                if name in managed or entry["repo"].lower() in managed:
                    continue
                if store is None:
                    entry["blocked"] = STORE_UNKNOWN
                elif name in store[0] or name.split("/", 1)[1] in store[1]:
                    entry["blocked"] = IN_STORE
            self.entries, self.errors, self._ready = entries, errors, True
            return entries

    async def _current_name(self, repo: str) -> str | None:
        """GitHub's current full name for repo (it follows renames and moves); None if unknown."""
        key = repo.lower()
        if key not in self._names:
            try:
                self._names[key] = (await self.gh.repo(repo))["full_name"]
            except GitHubError as err:
                if err.status != 404:
                    return None
                self._names[key] = None
            except (aiohttp.ClientError, asyncio.TimeoutError, KeyError):
                return None
        return self._names[key]

    async def _store_repos(self) -> tuple[set[str], set[str]] | None:
        """(full names in the store, bare names of those GitHub wouldn't identify), or None on failure."""
        try:
            sources = await self.store_sources()
        except Exception as err:  # noqa: BLE001 - any failure means "don't install anything new"
            # Only the type: the message could hold an address with a token in it.
            log.warning("Could not read the app store's repositories (%s).", type(err).__name__)
            return None
        names, unknown = set(), set()
        for repo in filter(None, map(repo_from_url, sources)):
            names.add(repo.lower())
            current = await self._current_name(repo)
            if current:
                names.add(current.lower())
            else:
                # Probably a private repo's old address; go by its name rather than risk a duplicate.
                unknown.add(repo.split("/", 1)[1].lower())
        return names, unknown

    async def _discover(self, owner: str, errors: list[str]) -> list[str]:
        try:
            repos = await self.gh.owner_repos(owner)
        except (GitHubError, aiohttp.ClientError, asyncio.TimeoutError) as err:
            errors.append(f"Could not list {owner}/*: {_message(err)}")
            log.error(errors[-1])
            return self._found.get(owner, [])
        previous = {n.lower() for n in self._found.get(owner, [])}
        found = []
        for repo in repos:
            name = repo["full_name"]
            if repo.get("archived") or repo.get("disabled") or repo.get("fork"):
                continue
            if name.lower() in self.exclude or repo["name"].lower() in self.exclude:
                continue
            try:
                if await self._contains_app(repo):
                    found.append(name)
            except (GitHubError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                errors.append(f"Could not look inside {name}: {_message(err)}")
                log.error(errors[-1])
                if name.lower() in previous:
                    found.append(name)
        found.sort(key=str.lower)
        if found != self._found.get(owner):
            private = sum(bool(r.get("private")) for r in repos)
            log.info("%s/*: %d repos visible (%d private); with apps: %s",
                     owner, len(repos), private, ", ".join(found) or "none")
        self._found[owner] = found
        return found

    async def _contains_app(self, repo: dict) -> bool:
        name, branch = repo["full_name"], repo.get("default_branch") or "HEAD"
        key = (repo.get("pushed_at"), branch)
        cached = self._has_app.get(name)
        if cached and cached[0] == key:
            return cached[1]
        result = False
        for path in await self.gh.file_paths(name, branch):
            if path.count("/") <= 1 and path.rsplit("/", 1)[-1] in CONFIG_NAMES:
                if looks_like_app(await self.gh.file_text(name, path, branch)):
                    result = True
                    break
        self._has_app[name] = (key, result)
        return result
