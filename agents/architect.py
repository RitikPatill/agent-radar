"""
Architect agent. Reads the workspace and the project spec, returns a written
plan describing exactly which files to create/edit for the current milestone
and what each change should contain.

Read-only by design — we want planning to be a separate, auditable step
from execution. The coder agent then takes this plan as input, so the
"intent" of each milestone is captured in plain English before code is
written. This makes failed milestones easier to debug after the fact.
"""
from __future__ import annotations

from pathlib import Path

import claude_cli

PROMPT = """You are the ARCHITECT for one milestone of a portfolio project.
You have READ-ONLY tools — do not edit anything. Your output is a plan that
the coder agent will execute next.

PROJECT SPEC:
{spec}

ALL MILESTONES (so you understand the trajectory; plan only the current one):
{all_milestones}

CURRENT MILESTONE: M{seq} — {title}
{description}

YOUR JOB:
1. Read whatever files already exist in the workspace to understand state.
2. Output a plan with these sections, in plain markdown:

# Plan for M{seq}: {title}

## Goal
One paragraph: what done looks like.

## Files to create or edit
For each file, give the path and a short description of what goes in it
and why.

## Dependencies to add
Lines to add to requirements.txt or package.json, with versions pinned.

## Tests
What to test and where (file path). Skip if this milestone is purely
scaffolding or docs.

## Notes for the coder
Any gotchas, anti-patterns to avoid, or design constraints.

CONSTRAINTS:
- This milestone is one git commit's worth of work. If your plan is huge,
  cut scope to fit.
- Only include files relevant to this milestone. Do not pre-plan future
  milestones.
- Be specific about file paths and function signatures. The coder shouldn't
  have to guess.
"""


def plan(
    *,
    spec: str,
    milestone: dict,
    all_milestones_str: str,
    workspace: Path,
) -> str:
    prompt = PROMPT.format(
        spec=spec,
        all_milestones=all_milestones_str,
        seq=milestone["seq"],
        title=milestone["title"],
        description=milestone["description"],
    )
    return claude_cli.call_claude(
        prompt,
        cwd=workspace,
        component="architect",
        allowed_tools=["Read", "Glob", "Grep"],
    )
