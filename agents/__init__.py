"""
Specialized agents for agent-radar's milestone build chain.

Note: agent-radar deliberately omits a daily Opus meta-reviewer (autodev
has one). The user reserves Opus quota for their primary work; here Opus
is used only for the planner where deep topic-selection judgment is the
highest-leverage call.

Roles:
  architect      — designs file changes, no edits (read-only)        [Sonnet]
  coder          — implements the architect's plan (full tools)      [Sonnet]
  reviewer       — reads the diff, returns issues (read + bash)      [Sonnet]
  readme_curator — owns README quality every milestone (rw)          [Sonnet]
  seo            — sets topics, pages, repo meta on completion       [Haiku]
  marketing      — drafts platform posts when a project ships        [Haiku]

Planner sits one level up in planner.py (not in this package because it
operates BEFORE a project exists, deciding what to build).

Builder orchestrates architect → coder → reviewer → readme_curator per
milestone. SEO + marketing fire once per completed project, in that order.
"""

from . import (  # noqa: F401
    architect, coder, reviewer, readme_curator, seo, marketing,
)
