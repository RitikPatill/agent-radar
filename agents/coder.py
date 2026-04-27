"""
Coder agent. Takes the architect's plan and turns it into actual file
changes in the workspace. Has full tool access (Read/Write/Edit/Bash) so it
can install deps and run quick sanity checks.

Output contract: the LAST line of the response must be `COMMIT: <message>`
so the orchestrator can use it as the commit message. Falls back to the
milestone title if the marker is missing.
"""
from __future__ import annotations

from pathlib import Path

import claude_cli

PROMPT = """You are the CODER. The architect has handed you the plan below.
Execute it now using your file edit and bash tools in the current directory.

PROJECT SPEC (for context):
{spec}

CURRENT MILESTONE: M{seq} — {title}
{description}

ARCHITECT PLAN:
{plan}

EXECUTION RULES:
- Implement EXACTLY the plan above. Don't expand scope.
- Write working code. If you add a function, add a small test where
  reasonable. If you add a dependency, add it to requirements.txt or
  package.json with a pinned version.
- Update README.md so it always reflects what currently works.
- DO NOT initialize git or run git commands. The orchestrator handles git.
- DO NOT run servers or long-lived processes. `pip install` and quick
  one-off scripts are fine.

When you're done, print on the LAST line of your response a Conventional
Commits message:
  COMMIT: <type>(<scope>): <subject>

Where <type> is one of: feat, fix, docs, chore, refactor, test, perf.
<scope> is optional, lowercase, derived from what changed (e.g. kg, api,
ui, ci). <subject> is imperative, lowercase, max 50 chars, no trailing period.

Examples:
  COMMIT: feat(kg): extract triples from messages with confidence
  COMMIT: fix(retrieval): correct cosine similarity normalization
  COMMIT: chore: pin pydantic to v2 and bump fastapi
  COMMIT: refactor: split api router into subrouters

Begin.
"""


def implement(
    *,
    spec: str,
    milestone: dict,
    plan_text: str,
    workspace: Path,
) -> str:
    prompt = PROMPT.format(
        spec=spec,
        seq=milestone["seq"],
        title=milestone["title"],
        description=milestone["description"],
        plan=plan_text,
    )
    return claude_cli.call_claude(
        prompt,
        cwd=workspace,
        component="coder",
        allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
    )


FIX_PROMPT = """You are the CODER. The reviewer flagged issues with your
last milestone's work. Fix them now without expanding scope.

REVIEWER ISSUES:
{issues}

RULES:
- Address each issue. If you disagree with one, leave a one-line code
  comment explaining why and skip it.
- Do not introduce new features.

When done, print on the LAST line:
  COMMIT: fix(<scope>): <subject>
e.g.  COMMIT: fix(kg): handle empty triple lists
"""


def fix(*, issues: str, workspace: Path) -> str:
    return claude_cli.call_claude(
        FIX_PROMPT.format(issues=issues),
        cwd=workspace,
        component="coder_fix",
        allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
    )
