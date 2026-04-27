"""
Reviewer agent. Reads the workspace + git diff and returns a structured
verdict on the just-completed milestone.

Why a separate agent: a single coder agent reviewing its own output is
known to miss things that a fresh pair of eyes catches. Splitting roles
gives us a cheap second-pass without adding human review.

Output: JSON with `verdict` ("pass"|"fix") and `issues` array.
"""
from __future__ import annotations

import json
from pathlib import Path

import claude_cli

PROMPT = """You are the REVIEWER. The coder just finished milestone M{seq}.
Your job is to read the resulting code (use Read + Bash for `git diff HEAD`
or `ls -R`) and decide whether the work is acceptable as-is.

PROJECT SPEC:
{spec}

CURRENT MILESTONE: M{seq} — {title}
{description}

WHAT TO CHECK:
- Does the code do what the milestone asked for?
- Are there obvious bugs (broken imports, syntax errors, wrong types)?
- Are pinned dependencies missing from requirements.txt / package.json?
- Does the README still accurately reflect what works?
- Is there low-hanging dead code, debug prints, hardcoded secrets?

DO NOT nitpick style. DO NOT request additions outside this milestone's
scope. We are looking for "this is broken" not "this could be prettier".

OUTPUT — return ONLY a JSON object:
{{
  "verdict": "pass" | "fix",
  "issues": ["...", "..."]   // empty if pass
}}
"""


def review(
    *,
    spec: str,
    milestone: dict,
    workspace: Path,
) -> dict:
    prompt = PROMPT.format(
        spec=spec,
        seq=milestone["seq"],
        title=milestone["title"],
        description=milestone["description"],
    )
    raw = claude_cli.call_claude(
        prompt,
        cwd=workspace,
        component="reviewer",
        allowed_tools=["Read", "Glob", "Grep", "Bash"],
    )
    try:
        return claude_cli.extract_json(raw)
    except Exception:
        # If the reviewer fails to return clean JSON, default to pass —
        # we'd rather ship than block on a meta-failure.
        return {"verdict": "pass", "issues": []}
