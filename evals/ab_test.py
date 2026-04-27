"""
A/B test harness.

Usage from the meta-reviewer (via its Bash tool):

    python -m evals.ab_test --agent architect \
        --candidate-file /tmp/candidate_architect_prompt.txt

Output (JSON on stdout):

    {
      "agent": "architect",
      "fixtures_run": 3,
      "baseline_score": 7.0,
      "candidate_score": 8.3,
      "epsilon": 0.5,
      "winner": "candidate",
      "details": [...]
    }

The meta-reviewer reads `winner` and only edits the agent file if it's
"candidate". On "tie" or "baseline", the proposal is logged in the daily
review but not applied.

Cost per run: ~ N_fixtures × 2 (baseline + candidate) × 2 (agent + judge)
              = 4N Claude calls. With 3 fixtures that's 12 calls.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import claude_cli  # noqa: F401 — ensures CLAUDECODE env scrub initialized
import state
from . import EVAL_EPSILON
from .fixtures import fixtures_for
from .judge import score_output
from .runner import run_agent_on_fixture


def _read_baseline_prompt(agent_name: str) -> str:
    """Pull the current PROMPT constant from the agent module's source code."""
    agent_path = Path(__file__).resolve().parent.parent / "agents" / f"{agent_name}.py"
    text = agent_path.read_text(encoding="utf-8")
    # Architect uses `PROMPT = ...`, readme_curator has multiple. We default
    # to the main one; specific selection can be added per agent if needed.
    if agent_name == "architect":
        marker = "PROMPT = \"\"\""
    elif agent_name == "readme_curator":
        # We A/B test the incremental prompt by default; polish prompt is
        # rarely the friction point.
        marker = "INCREMENTAL_PROMPT = \"\"\""
    else:
        raise ValueError(f"no baseline-extraction rule for {agent_name}")
    start = text.index(marker) + len(marker)
    end = text.index("\"\"\"", start)
    return text[start:end]


def ab_test(agent_name: str, candidate_prompt: str) -> dict:
    fixtures = fixtures_for(agent_name)
    if not fixtures:
        return {"agent": agent_name, "error": "no fixtures defined"}

    baseline_prompt = _read_baseline_prompt(agent_name)

    baseline_scores: list[float] = []
    candidate_scores: list[float] = []
    details: list[dict] = []

    for fx in fixtures:
        # Run baseline.
        try:
            baseline_out = run_agent_on_fixture(agent_name, baseline_prompt, fx)
            baseline_grade = score_output(fx["rubric_criteria"], baseline_out)
        except Exception as e:
            state.log("WARN", "evals", f"baseline failed on {fx['id']}: {e}")
            continue

        # Run candidate.
        try:
            candidate_out = run_agent_on_fixture(agent_name, candidate_prompt, fx)
            candidate_grade = score_output(fx["rubric_criteria"], candidate_out)
        except Exception as e:
            state.log("WARN", "evals", f"candidate failed on {fx['id']}: {e}")
            continue

        baseline_scores.append(baseline_grade["score"])
        candidate_scores.append(candidate_grade["score"])
        details.append({
            "fixture": fx["id"],
            "baseline": {"score": baseline_grade["score"], "met": baseline_grade["met"], "total": baseline_grade["total"]},
            "candidate": {"score": candidate_grade["score"], "met": candidate_grade["met"], "total": candidate_grade["total"]},
        })

    if not baseline_scores:
        return {"agent": agent_name, "error": "all fixtures failed"}

    bs = sum(baseline_scores) / len(baseline_scores)
    cs = sum(candidate_scores) / len(candidate_scores)

    if cs >= bs + EVAL_EPSILON:
        winner = "candidate"
    elif bs >= cs + EVAL_EPSILON:
        winner = "baseline"
    else:
        winner = "tie"

    return {
        "agent": agent_name,
        "fixtures_run": len(baseline_scores),
        "baseline_score": round(bs, 2),
        "candidate_score": round(cs, 2),
        "epsilon": EVAL_EPSILON,
        "winner": winner,
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", required=True, choices=["architect", "readme_curator"])
    parser.add_argument("--candidate-file", required=True,
                        help="Path to a UTF-8 text file containing the candidate prompt")
    args = parser.parse_args()

    state.init_db()
    candidate_prompt = Path(args.candidate_file).read_text(encoding="utf-8")
    result = ab_test(args.agent, candidate_prompt)
    print(json.dumps(result, indent=2))
    # Exit 0 always — meta-reviewer parses the JSON, doesn't rely on rc.
    sys.exit(0)


if __name__ == "__main__":
    main()
