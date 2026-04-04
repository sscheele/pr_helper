"""
Typed event dataclasses parsed from raw GitHub webhook payloads.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class GitHubUser:
    login: str
    node_id: str = ""


@dataclass
class PREvent:
    pr_node_id: str          # GitHub PR node ID (e.g. PR_kwDO...)
    repo: str                # "org/repo"
    number: int
    title: str
    author: GitHubUser
    state: str               # "open" | "closed"
    draft: bool
    merged: bool
    requested_reviewers: list[GitHubUser]
    pr_url: str
    head_sha: str = ""
    created_at: str = ""     # ISO8601
    merged_at: str | None = None
    closed_at: str | None = None
    action: str = ""         # webhook action


@dataclass
class ReviewEvent:
    pr_node_id: str
    repo: str
    pr_number: int
    reviewer: GitHubUser
    state: str               # "approved" | "changes_requested" | "commented"
    submitted_at: str        # ISO8601


def parse_pr_event(payload: dict) -> PREvent:
    pr = payload["pull_request"]
    repo = payload["repository"]["full_name"]
    return PREvent(
        pr_node_id=pr["node_id"],
        repo=repo,
        number=pr["number"],
        title=pr["title"],
        author=GitHubUser(login=pr["user"]["login"], node_id=pr["user"]["node_id"]),
        state=pr["state"],
        draft=pr.get("draft", False),
        merged=pr.get("merged", False),
        requested_reviewers=[
            GitHubUser(login=r["login"], node_id=r["node_id"])
            for r in pr.get("requested_reviewers", [])
        ],
        pr_url=pr["html_url"],
        head_sha=pr.get("head", {}).get("sha", ""),
        created_at=pr.get("created_at", ""),
        merged_at=pr.get("merged_at"),
        closed_at=pr.get("closed_at"),
        action=payload.get("action", ""),
    )


def parse_review_event(payload: dict) -> ReviewEvent:
    pr = payload["pull_request"]
    review = payload["review"]
    repo = payload["repository"]["full_name"]
    return ReviewEvent(
        pr_node_id=pr["node_id"],
        repo=repo,
        pr_number=pr["number"],
        reviewer=GitHubUser(
            login=review["user"]["login"],
            node_id=review["user"]["node_id"],
        ),
        state=review["state"].lower(),
        submitted_at=review.get("submitted_at", ""),
    )
