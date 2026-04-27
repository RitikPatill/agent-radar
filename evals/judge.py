"""
LLM-as-judge scoring. Given (rubric criteria, agent output) → score 0-10.

We score on a per-criterion yes/no basis and sum, rather than asking the
judge for a "vibes" 1-10. Per-criterion is far less ambiguous and makes
the rubric the source of truth — if you want a different judgment,
edit the criteria in fixtures.py.

The judge runs on Sonnet 4.6 (configurable). It's a structured grading
task; Opus is overkill here.
"""
from __future__ import annotations

import claude_cli
from . import JUDGE_MODEL


JUDGE_PROMPT = """You are a strict but fair judge. Grade the agent OUTPUT
below against each rubric CRITERION as either MET or NOT MET. Be literal —
if the criterion says "names specific file paths" and the output uses
generic phrases like "create the necessary files", that's NOT MET.

CRITERIA:
{criteria}

OUTPUT TO GRADE:
---
{output}
---

For each criterion respond on its own line in the form:
  <number>. MET — <one sentence justification>
  <number>. NOT MET — <one sentence justification>

After the per-criterion lines, output a JSON summary on the LAST line:
  {{"score": <0-10>, "met": <count>, "total": <count>}}

Score = round((met / total) * 10).
"""


def score_output(criteria: list[str], output: str) -> dict:
    """
    Returns: {"score": float, "met": int, "total": int, "rationale": str}
    """
    crit_block = "\n".join(f"{i+1}. {c}" for i, c in enumerate(criteria))
    prompt = JUDGE_PROMPT.format(criteria=crit_block, output=output)

    raw = claude_cli.call_claude(
        prompt,
        component="judge",
        model=JUDGE_MODEL,
        allowed_tools=[],   # no tools — pure text reasoning
        timeout_s=300,
    )

    # Extract the trailing JSON summary.
    try:
        summary = claude_cli.extract_json(raw)
    except Exception:
        # If the judge failed to emit JSON, fall back to counting MET lines.
        met = sum(1 for line in raw.splitlines() if "MET" in line and "NOT MET" not in line)
        total = len(criteria)
        summary = {"score": round((met / total) * 10) if total else 0,
                   "met": met, "total": total}

    return {
        "score": float(summary.get("score", 0)),
        "met": int(summary.get("met", 0)),
        "total": int(summary.get("total", len(criteria))),
        "rationale": raw,
    }
