"""Unit tests for the pure-function helpers in publisher.py.

Skipping network-touching code — that's covered by the live end-to-end run
on real GitHub. These tests pin the message normalization and branch
naming rules so prompt edits to the agents (which produce raw COMMIT
strings) can't silently break the conventional-commits invariant.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Make the package importable when pytest runs from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import publisher  # noqa: E402


# --- normalize_commit_message --------------------------------------------- #

class TestNormalizeCommitMessage:
    def test_already_conventional_passes_through(self):
        assert publisher.normalize_commit_message(
            "feat(api): add endpoint", "add endpoint",
        ) == "feat(api): add endpoint"

    def test_already_conventional_no_scope(self):
        assert publisher.normalize_commit_message(
            "fix: handle null", "handle null",
        ) == "fix: handle null"

    def test_strips_M2_prefix(self):
        # The agents sometimes prefix with "M2: ..." — that should be removed
        # before we infer a type and re-prefix.
        assert publisher.normalize_commit_message(
            "M2: add health endpoint", "add /health endpoint with test",
        ).startswith("feat:")

    def test_strips_COMMIT_marker(self):
        # Sometimes the agent's COMMIT: line leaks through unstripped.
        out = publisher.normalize_commit_message(
            "COMMIT: implement parser", "build parser",
        )
        assert out.startswith("feat:") and "implement parser" in out

    def test_scaffold_milestone_becomes_chore(self):
        out = publisher.normalize_commit_message(
            "set up project", "scaffold + readme",
        )
        assert out.startswith("chore:")

    def test_polish_milestone_becomes_docs(self):
        out = publisher.normalize_commit_message(
            "rewrite readme", "polish readme for portfolio",
        )
        assert out.startswith("docs:")

    def test_caps_at_72_chars(self):
        long_msg = "implement an absurdly long-winded feature description that goes on and on"
        out = publisher.normalize_commit_message(long_msg, "long feature")
        assert len(out) <= 72


# --- branch_name_for_milestone -------------------------------------------- #

class TestBranchNameForMilestone:
    def test_feat_milestone(self):
        b = publisher.branch_name_for_milestone(
            "feat(api): add health", 2, "add /health endpoint",
        )
        assert b.startswith("feat/m2-")
        assert "health" in b

    def test_fix_milestone(self):
        b = publisher.branch_name_for_milestone(
            "fix: handle empty list", 3, "fix flaky test",
        )
        assert b.startswith("fix/m3-")

    def test_docs_milestone(self):
        b = publisher.branch_name_for_milestone(
            "docs: polish readme", 6, "polish readme for portfolio",
        )
        assert b.startswith("docs/m6-")

    def test_branch_is_filesystem_safe(self):
        b = publisher.branch_name_for_milestone(
            "feat(kg): add stuff", 2, "kg-core: extraction & sqlite!",
        )
        # Only valid git branch characters: a-z 0-9 - /
        import re
        assert re.match(r"^[a-z0-9\-/]+$", b)

    def test_branch_caps_length(self):
        b = publisher.branch_name_for_milestone(
            "feat: do something",
            2,
            "an extremely long milestone title that should get truncated for sanity",
        )
        # The slug portion is capped at 32 chars; type/m{seq}/ adds ~10
        assert len(b) <= 50


# --- generate_pr_body ----------------------------------------------------- #

class TestGeneratePrBody:
    def _project(self) -> dict:
        return {"title": "MemGraph: Knowledge Graph", "description": "x"}

    def _milestone(self, title="add /health", description="Add the /health endpoint with a pytest test."):
        return {"seq": 2, "title": title, "description": description}

    def test_body_is_short(self):
        # Variation across templates — sample 30 to ensure none is too long.
        for _ in range(30):
            body = publisher.generate_pr_body(self._milestone(), self._project())
            # Should be under ~400 chars regardless of template choice
            assert len(body) < 400

    def test_no_emoji(self):
        # AI-generated PR bodies often slip in emoji. We never want that.
        for _ in range(30):
            body = publisher.generate_pr_body(self._milestone(), self._project())
            # Rough emoji detection — anything outside ASCII printable range.
            assert all(ord(c) < 128 or c.isspace() for c in body), f"non-ascii in: {body!r}"

    def test_no_bullet_lists(self):
        # PR bodies must not be templated bullet lists — those scream AI.
        for _ in range(30):
            body = publisher.generate_pr_body(self._milestone(), self._project())
            assert "\n- " not in body
            assert not body.lstrip().startswith("- ")
