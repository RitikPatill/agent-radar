"""
Evals — the part that makes the meta-reviewer's claim of "self-improvement"
verifiable instead of vibes-based.

When the meta-reviewer wants to edit a worker agent's prompt, the change is
NOT applied directly. Instead:

  1. Save the proposed prompt to a candidate file.
  2. Run `python -m evals.ab_test --agent <name> --candidate-file <path>`.
  3. The script runs both the baseline prompt and the candidate prompt
     against a fixed set of fixtures, scores each output via an LLM-as-judge
     against rubric criteria, and emits JSON with mean scores + verdict.
  4. The meta-reviewer reads the verdict and only applies the edit if the
     candidate beats the baseline by `EVAL_EPSILON` or more.

This is the standard "LLM-as-judge with held-out test cases + A/B" pattern
used in production AI-eval pipelines (HumanEval, MT-Bench, etc.). Adapted
to a small, hand-curated fixture set for our specific worker agents.

Currently fixtured: architect, readme_curator. The framework supports the
other agents — fixtures for coder/reviewer are TODO (they need a synthetic
workspace setup, which is more involved than read-only fixtures).
"""

EVAL_EPSILON = 0.5  # Candidate must beat baseline by this margin (out of 10).
JUDGE_MODEL = "claude-sonnet-4-6"  # Judge can be Sonnet — rubric grading is structured.
