"""Minimal GitHub REST client for the pull request panel."""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import quote

import aiohttp


class GitHubError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class GitHub:
    def __init__(self, session: aiohttp.ClientSession, token: str, api: str = "https://api.github.com") -> None:
        self.session = session
        self.token = token
        self.api = api.rstrip("/")
        self._login: str | None = None

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with self.session.request(method, self.api + path, headers=headers, **kwargs) as resp:
            text = await resp.text()
            data = json.loads(text) if text else None
            if resp.status >= 400:
                message = data.get("message") if isinstance(data, dict) else None
                raise GitHubError(resp.status, message or resp.reason or "GitHub request failed")
            return data

    async def login(self) -> str:
        if self._login is None:
            self._login = (await self._request("GET", "/user"))["login"]
        return self._login

    async def repo(self, repo: str) -> dict:
        return await self._request("GET", f"/repos/{repo}")

    async def _pages(self, path: str, **params: str) -> list[dict]:
        items: list[dict] = []
        page = 1
        while True:
            batch = await self._request("GET", path, params={**params, "per_page": "100", "page": str(page)})
            items += batch
            if len(batch) < 100:
                return items
            page += 1

    async def owner_repos(self, owner: str) -> list[dict]:
        """Every repo of an organization or user that the token can see."""
        try:
            repos = await self._pages(f"/orgs/{owner}/repos", type="all")
        except GitHubError as err:
            if err.status != 404:
                raise
            if (await self.login()).lower() == owner.lower():
                repos = await self._pages("/user/repos", affiliation="owner")
            else:
                repos = await self._pages(f"/users/{owner}/repos")
        return [r for r in repos if r["full_name"].split("/", 1)[0].lower() == owner.lower()]

    async def file_paths(self, repo: str, ref: str) -> list[str]:
        try:
            tree = await self._request("GET", f"/repos/{repo}/git/trees/{ref}", params={"recursive": "1"})
        except GitHubError as err:
            if err.status == 409:  # the repo is empty
                return []
            raise
        return [f["path"] for f in tree["tree"] if f["type"] == "blob"]

    async def file_text(self, repo: str, path: str, ref: str) -> str:
        data = await self._request("GET", f"/repos/{repo}/contents/{quote(path)}", params={"ref": ref})
        return base64.b64decode(data.get("content") or "").decode(errors="replace")

    async def head_sha(self, repo: str, ref: str) -> str:
        return (await self._request("GET", f"/repos/{repo}/commits/{ref}"))["sha"]

    async def pulls(self, repo: str) -> list[dict]:
        return await self._request("GET", f"/repos/{repo}/pulls", params={"state": "open", "per_page": "50"})

    async def pull(self, repo: str, number: int) -> dict:
        return await self._request("GET", f"/repos/{repo}/pulls/{number}")

    async def pull_files(self, repo: str, number: int) -> list[dict]:
        files: list[dict] = []
        for page in range(1, 31):  # GitHub caps this list at 3000 files
            batch = await self._request(
                "GET", f"/repos/{repo}/pulls/{number}/files", params={"per_page": "100", "page": str(page)}
            )
            files += batch
            if len(batch) < 100:
                break
        return files

    async def approve(self, repo: str, number: int, body: str = "") -> dict:
        payload = {"event": "APPROVE"}
        if body:
            payload["body"] = body
        return await self._request("POST", f"/repos/{repo}/pulls/{number}/reviews", json=payload)

    async def merge(self, repo: str, number: int, method: str = "merge") -> dict:
        return await self._request("PUT", f"/repos/{repo}/pulls/{number}/merge", json={"merge_method": method})

    async def close(self, repo: str, number: int) -> dict:
        return await self._request("PATCH", f"/repos/{repo}/pulls/{number}", json={"state": "closed"})
