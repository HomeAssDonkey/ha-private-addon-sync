"""Fetch private repos with git and mirror their add-on folders into /addons."""

from __future__ import annotations

import asyncio
import base64
import filecmp
import json
import logging
import os
import re
import shutil
import stat
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

log = logging.getLogger(__name__)

MARKER = ".private_addon_sync"
CONFIG_NAMES = ("config.yaml", "config.yml", "config.json")


class GitError(Exception):
    pass


def looks_like_app(text: str) -> bool:
    """True if a config file's text has the keys every Home Assistant app needs."""
    return all(
        re.search(rf'^{key}\s*:|"{key}"\s*:', text, re.M)
        for key in ("name", "version", "slug", "description")
    )


def _force_remove(func, path, _exc):
    # git marks pack files read-only, which blocks rmtree on Windows.
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, onexc=_force_remove)
    else:
        path.unlink()


def mirror(src: Path, dest: Path, top: bool = True) -> bool:
    """Make dest a copy of src (skipping .git, keeping the marker). True if anything changed."""
    changed = False
    dest.mkdir(parents=True, exist_ok=True)
    wanted = {p.name: p for p in src.iterdir() if p.name != ".git"}
    for existing in list(dest.iterdir()):
        if top and existing.name == MARKER:
            continue
        source = wanted.get(existing.name)
        if source is None or source.is_dir() != existing.is_dir():
            _remove(existing)
            changed = True
    for name, source in wanted.items():
        target = dest / name
        if source.is_dir():
            changed |= mirror(source, target, top=False)
        elif not target.exists() or not filecmp.cmp(source, target, shallow=False):
            shutil.copy2(source, target)
            changed = True
    return changed


class Syncer:
    def __init__(
        self,
        token: str,
        cache_dir: Path,
        addons_dir: Path,
        state_file: Path,
        remote_base: str = "https://github.com",
        reload_store: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.token = token
        self.cache_dir = cache_dir
        self.addons_dir = addons_dir
        self.state_file = state_file
        self.remote_base = remote_base.rstrip("/")
        self.reload_store = reload_store
        self._lock = asyncio.Lock()
        self.aliases: dict[str, str] = {}  # old repo name -> current one, both lowercase
        self.state: dict[str, dict] = {}
        if state_file.is_file():
            try:
                self.state = json.loads(state_file.read_text())
            except ValueError:
                log.warning("Ignoring unreadable %s", state_file)

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    def _env(self) -> dict[str, str]:
        # The token travels as an HTTP header via env-scoped git config, so it is
        # never written to .git/config, a remote URL, or the process list.
        auth = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        env = dict(os.environ)
        env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"http.{self.remote_base}/.extraHeader",
            GIT_CONFIG_VALUE_0=f"Authorization: Basic {auth}",
            GIT_TERMINAL_PROMPT="0",
        )
        return env

    async def _git(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self._env(),
        )
        out, err = await proc.communicate()
        if proc.returncode:
            message = err.decode(errors="replace").strip()
            raise GitError(message or f"git {args[0]} failed")
        return out.decode().strip()

    def repo_dir(self, repo: str) -> Path:
        return self.cache_dir / repo.replace("/", "__")

    async def fetch(self, repo: str, branch: str) -> str:
        """Clone or update the cached copy of repo; returns the checked-out commit."""
        path = self.repo_dir(repo)
        if (path / ".git").is_dir():
            await self._git("-C", str(path), "fetch", "--quiet", "--depth", "1", "origin", branch or "HEAD")
            await self._git("-C", str(path), "reset", "--quiet", "--hard", "FETCH_HEAD")
        else:
            if path.exists():
                _remove(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            args = ["clone", "--quiet", "--depth", "1"]
            if branch:
                args += ["--branch", branch]
            await self._git(*args, f"{self.remote_base}/{repo}.git", str(path))
        return await self._git("-C", str(path), "rev-parse", "HEAD")

    def managed(self) -> set[str]:
        """Repos (lowercase) that already have a synced folder in /addons."""
        if not self.addons_dir.is_dir():
            return set()
        return {m.read_text().strip().lower() for m in self.addons_dir.glob(f"*/{MARKER}")}

    def _same_repo(self, owner: str, repo: str) -> bool:
        owner, repo = owner.lower(), repo.lower()
        return self.aliases.get(owner, owner) == self.aliases.get(repo, repo)

    def find_addons(self, repo: str, strict: bool = False) -> list[tuple[str, Path]]:
        """Add-on folders in the cached repo: the root, or any top-level directory.

        strict leaves out folders whose config file isn't a Home Assistant app's.
        """
        root = self.repo_dir(repo)
        candidates = [root, *sorted(p for p in root.iterdir() if p.is_dir() and p.name != ".git")]
        found = []
        for folder in candidates:
            configs = [folder / name for name in CONFIG_NAMES if (folder / name).is_file()]
            if strict:
                configs = [c for c in configs if looks_like_app(c.read_text(errors="replace"))]
            if configs:
                found.append((repo.split("/", 1)[1] if folder == root else folder.name, folder))
        return found

    def install(self, repo: str, strict: bool = False) -> tuple[bool, list[str], list[str]]:
        """Mirror repo's add-ons into /addons. Returns (changed, installed, skipped)."""
        changed, installed, skipped = False, [], []
        for name, src in self.find_addons(repo, strict):
            dest = self.addons_dir / name
            marker = dest / MARKER
            if dest.exists():
                if not marker.is_file():
                    log.warning(
                        "%s already exists and was not created by this add-on; skipping %s:%s. "
                        "Remove it once to let this add-on manage it.",
                        dest, repo, name,
                    )
                    skipped.append(f"{name}: a folder with this name already exists in /addons")
                    continue
                owner = marker.read_text().strip()
                if not self._same_repo(owner, repo):
                    log.warning("%s is managed from %s; skipping duplicate %s:%s", dest, owner, repo, name)
                    skipped.append(f"{name}: already installed from {owner}")
                    continue
            if mirror(src, dest):
                log.info("Updated %s from %s", name, repo)
                changed = True
            marker.write_text(repo + "\n")
            installed.append(name)
        return changed, installed, skipped

    async def sync(self, repos: list[dict]) -> dict[str, dict]:
        """Fetch and install each {repo, branch}, except blocked ones. Reloads the store if anything changed."""
        async with self._lock:
            results: dict[str, dict] = {}
            any_changed = False
            for entry in repos:
                repo, branch = entry["repo"], entry.get("branch") or ""
                if entry.get("blocked"):
                    results[repo] = {"ok": True, "changed": False, "addons": [], "skipped": [entry["blocked"]]}
                    continue
                record = self.state.setdefault(repo, {})
                try:
                    sha = await self.fetch(repo, branch)
                    changed, installed, skipped = await asyncio.to_thread(
                        self.install, repo, bool(entry.get("discovered"))
                    )
                except (GitError, OSError) as err:
                    log.error("Could not sync %s: %s", repo, err)
                    record["error"] = str(err)
                    results[repo] = {"ok": False, "error": str(err)}
                    continue
                any_changed |= changed
                record.update(sha=sha, synced_at=time.time(), addons=installed, skipped=skipped, error=None)
                results[repo] = {"ok": True, "changed": changed, "addons": installed, "skipped": skipped}
            self._save()
            if any_changed and self.reload_store:
                await self.reload_store()
            return results

    def _save(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.state, indent=2))
