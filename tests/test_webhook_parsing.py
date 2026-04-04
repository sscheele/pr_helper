"""
Tests for GitHub webhook payload parsing.
"""
import pytest
from pr_helper.github.events import parse_pr_event, parse_review_event


# Minimal PR opened payload
PR_OPENED_PAYLOAD = {
    "action": "opened",
    "pull_request": {
        "node_id": "PR_kwDOABcDEF123",
        "number": 42,
        "title": "Add torque observer",
        "state": "open",
        "draft": False,
        "merged": False,
        "html_url": "https://github.com/org/repo/pull/42",
        "created_at": "2024-01-15T09:14:00Z",
        "merged_at": None,
        "closed_at": None,
        "user": {"login": "sam", "node_id": "U_abc"},
        "requested_reviewers": [
            {"login": "alice", "node_id": "U_def"}
        ],
        "head": {"sha": "abc123"},
    },
    "repository": {"full_name": "org/repo"},
}

PR_MULTI_REVIEWER_PAYLOAD = {
    **PR_OPENED_PAYLOAD,
    "pull_request": {
        **PR_OPENED_PAYLOAD["pull_request"],
        "requested_reviewers": [
            {"login": "alice", "node_id": "U_def"},
            {"login": "bob", "node_id": "U_ghi"},
        ],
    },
}

REVIEW_SUBMITTED_PAYLOAD = {
    "action": "submitted",
    "review": {
        "user": {"login": "alice", "node_id": "U_def"},
        "state": "changes_requested",
        "submitted_at": "2024-01-16T10:00:00Z",
    },
    "pull_request": {
        "node_id": "PR_kwDOABcDEF123",
        "number": 42,
    },
    "repository": {"full_name": "org/repo"},
}


class TestParsePREvent:
    def test_basic_fields(self):
        event = parse_pr_event(PR_OPENED_PAYLOAD)
        assert event.pr_node_id == "PR_kwDOABcDEF123"
        assert event.repo == "org/repo"
        assert event.number == 42
        assert event.title == "Add torque observer"
        assert event.author.login == "sam"
        assert event.draft is False
        assert event.merged is False
        assert event.action == "opened"

    def test_single_reviewer(self):
        event = parse_pr_event(PR_OPENED_PAYLOAD)
        assert len(event.requested_reviewers) == 1
        assert event.requested_reviewers[0].login == "alice"

    def test_multiple_reviewers(self):
        event = parse_pr_event(PR_MULTI_REVIEWER_PAYLOAD)
        assert len(event.requested_reviewers) == 2
        logins = {r.login for r in event.requested_reviewers}
        assert logins == {"alice", "bob"}

    def test_no_reviewers(self):
        payload = {
            **PR_OPENED_PAYLOAD,
            "pull_request": {
                **PR_OPENED_PAYLOAD["pull_request"],
                "requested_reviewers": [],
            },
        }
        event = parse_pr_event(payload)
        assert event.requested_reviewers == []

    def test_draft_pr(self):
        payload = {
            **PR_OPENED_PAYLOAD,
            "pull_request": {**PR_OPENED_PAYLOAD["pull_request"], "draft": True},
        }
        event = parse_pr_event(payload)
        assert event.draft is True


class TestParseReviewEvent:
    def test_changes_requested(self):
        event = parse_review_event(REVIEW_SUBMITTED_PAYLOAD)
        assert event.pr_node_id == "PR_kwDOABcDEF123"
        assert event.reviewer.login == "alice"
        assert event.state == "changes_requested"

    def test_approved(self):
        payload = {
            **REVIEW_SUBMITTED_PAYLOAD,
            "review": {**REVIEW_SUBMITTED_PAYLOAD["review"], "state": "APPROVED"},
        }
        event = parse_review_event(payload)
        assert event.state == "approved"  # lowercased
