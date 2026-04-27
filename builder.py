"""
Milestone builder — the conductor of the multi-agent flow.

Per milestone, in order:
  1. ARCHITECT       — reads workspace, returns a plan (read-only).
  2. CODER           — implements the plan (full tools).
  3. REVIEWER        — reads the diff, returns pass/fix (optional, skip on M1).
  4. CODER FIX       — addresses flagged issues (only if reviewer says fix).
  5. README CURATOR  — keeps README in step with what just shipped. On the
                       final milestone, runs in "polish" mode to rewrite the
                       README as a portfolio piece.

Each step is one Claude call. The orchestrator's rate-limit accounting in
claude_cli covers the total. If we hit the cap mid-milestone we throw
RateLimited and the orchestrator retries on the next tick — but the work
the architect/coder already did sits on disk, so we never lose progress.

Self-improvement is handled separately by agents/meta_reviewer.py, which
runs once per day on Opus and is triggered by `python orchestrator.py meta`.
"""
from __future__ import annotations

from pathlib import Path

import state
from agents import architect, coder, reviewer, readme_curator
from config import ENABLE_REVIEWER, MAX_FIX_ROUNDS


def _format_milestones(milestones) -> str:
    return "\n".join(
        f"  M{m['seq']}: {m['title']} — {(m['description'] or '')[:120]} [{m['status']}]"
        for m in milestones
    )


def _extract_commit_message(text: str, fallback: str) -> str:
    """Pull `COMMIT: ...` off the last line. Fall back to milestone title."""
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.upper().startswith("COMMIT:"):
            msg = line.split(":", 1)[1].strip()
            if msg:
                return msg[:72]
    return fallback[:72]


def build_milestone(project_id: int, milestone_id: int) -> str:
    """
    Run the full agent chain for one milestone. Returns the commit message
    the publisher should use.
    """
    project = state.get_project(project_id)
    if not project:
        raise ValueError(f"no project {project_id}")
    workspace = Path(project["workspace_path"])
    workspace.mkdir(parents=True, exist_ok=True)

    milestones = state.project_milestones(project_id)
    target = next(m for m in milestones if m["id"] == milestone_id)
    is_final = target["seq"] == max(m["seq"] for m in milestones)
    is_scaffold = target["seq"] == 1

    state.log("INFO", "builder",
              f"M{target['seq']} '{target['title']}' — agent chain start")

    # 1. ARCHITECT
    plan_text = architect.plan(
        spec=project["spec"],
        milestone=target,
        all_milestones_str=_format_milestones(milestones),
        workspace=workspace,
    )
    state.log("INFO", "builder", f"M{target['seq']}: architect plan ready ({len(plan_text)} chars)")

    # 2. CODER
    coder_output = coder.implement(
        spec=project["spec"],
        milestone=target,
        plan_text=plan_text,
        workspace=workspace,
    )
    commit_msg = _extract_commit_message(coder_output, target["title"])
    state.log("INFO", "builder", f"M{target['seq']}: coder done — '{commit_msg}'")

    # 3. REVIEWER (skip on scaffold milestone — nothing to review)
    if ENABLE_REVIEWER and not is_scaffold:
        for round_n in range(1, MAX_FIX_ROUNDS + 1):
            verdict = reviewer.review(
                spec=project["spec"],
                milestone=target,
                workspace=workspace,
            )
            if verdict.get("verdict") == "pass":
                state.log("INFO", "builder", f"M{target['seq']}: reviewer PASS")
                break
            issues = verdict.get("issues") or []
            if not issues:
                state.log("INFO", "builder", f"M{target['seq']}: reviewer fix but no issues — shipping")
                break
            state.log("INFO", "builder",
                      f"M{target['seq']}: reviewer FIX round {round_n}: {len(issues)} issues")
            fix_output = coder.fix(issues="\n".join(f"- {i}" for i in issues), workspace=workspace)
            # Update commit message to reflect the fix.
            commit_msg = _extract_commit_message(fix_output, commit_msg)

    # 4. README CURATOR (every milestone; final milestone runs polish mode)
    curator_output = readme_curator.curate(
        project=project,
        milestone=target,
        is_final=is_final,
        workspace=workspace,
    )
    # Prefer the curator's commit message — it ran last and reflects the
    # final state of the workspace. Fall back to the prior message if the
    # curator forgot the COMMIT: marker.
    curator_msg = _extract_commit_message(curator_output, "")
    if curator_msg:
        commit_msg = curator_msg
    state.log("INFO", "builder",
              f"M{target['seq']}: readme_curator done ({'polish' if is_final else 'incremental'})")

    state.log("INFO", "builder", f"M{target['seq']} complete — commit: '{commit_msg}'")
    return commit_msg
