"""
GitHub REST API client.
Used for fetching data not available in webhook payloads.
"""
from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)


class GitHubClient:
    BASE = "https://api.github.com"

    def __init__(self, token: str) -> None:
        self._client = httpx.Client(
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=10.0,
        )

    def get_pull_request(self, repo: str, number: int) -> dict:
        """Fetch current PR data including requested_reviewers."""
        url = f"{self.BASE}/repos/{repo}/pulls/{number}"
        resp = self._client.get(url)
        resp.raise_for_status()
        return resp.json()

    def get_requested_reviewers(self, repo: str, number: int) -> list[str]:
        """Return list of currently requested reviewer GitHub logins."""
        pr = self.get_pull_request(repo, number)
        return [r["login"] for r in pr.get("requested_reviewers", [])]

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "GitHubClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
