"""
Tests for PR state machine and responsible party management.
"""
import pytest
from datetime import datetime, timezone

from pr_helper.db import queries
from pr_helper.services.pr_lifecycle import transition, set_responsible_party


def _insert_pr(conn, pr_id="PR_test_001", state="open", **kwargs):
    queries.upsert_pr(
        conn,
        id=pr_id,
        repo="org/repo",
        number=42,
        title="Test PR",
        author_github="sam",
        state=state,
        published_at=datetime.now(timezone.utc).isoformat(),
        **kwargs,
    )


class TestTransition:
    def test_valid_transition(self, db):
        _insert_pr(db, state="open")
        old = transition(db, "PR_test_001", "merged")
        assert old == "open"
        pr = queries.get_pr(db, "PR_test_001")
        assert pr["state"] == "merged"

    def test_invalid_transition_is_ignored(self, db):
        _insert_pr(db, state="merged")
        old = transition(db, "PR_test_001", "open")
        assert old == "merged"  # Returns old state
        pr = queries.get_pr(db, "PR_test_001")
        assert pr["state"] == "merged"  # Unchanged

    def test_assignment_pending_to_open(self, db):
        _insert_pr(db, state="assignment_pending")
        old = transition(db, "PR_test_001", "open")
        assert old == "assignment_pending"
        pr = queries.get_pr(db, "PR_test_001")
        assert pr["state"] == "open"

    def test_pr_not_found_raises(self, db):
        with pytest.raises(ValueError, match="PR not found"):
            transition(db, "NONEXISTENT", "open")

    def test_extra_fields_set_on_transition(self, db):
        _insert_pr(db, state="open")
        transition(db, "PR_test_001", "merged", extra_fields={"closed_at": "2024-01-15T16:00:00+00:00"})
        pr = queries.get_pr(db, "PR_test_001")
        assert pr["closed_at"] == "2024-01-15T16:00:00+00:00"


class TestSetResponsibleParty:
    def test_sets_responsible_party(self, db):
        _insert_pr(db, state="open")
        set_responsible_party(db, "PR_test_001", "alice", "waiting_on_reviewer")
        pr = queries.get_pr(db, "PR_test_001")
        assert pr["responsible_party"] == "alice"
        assert pr["muted_until"] is None

    def test_closes_old_segment_opens_new(self, db):
        _insert_pr(db, state="open")
        queries.open_time_segment(db, "PR_test_001", "waiting_on_reviewer")

        set_responsible_party(db, "PR_test_001", "sam", "waiting_on_contributor")

        segs = queries.get_time_segments(db, "PR_test_001")
        # Old segment should be closed
        assert segs[0]["ended_at"] is not None
        # New segment should be open
        assert segs[1]["ended_at"] is None
        assert segs[1]["segment_type"] == "waiting_on_contributor"

    def test_clears_muted_until(self, db):
        _insert_pr(db, state="open", muted_until="2099-01-01T00:00:00+00:00")
        set_responsible_party(db, "PR_test_001", "alice", "waiting_on_reviewer")
        pr = queries.get_pr(db, "PR_test_001")
        assert pr["muted_until"] is None
