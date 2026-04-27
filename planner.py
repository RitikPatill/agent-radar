"""
Project planner. Takes the current trend pool and asks Claude to:
  1. pick ONE topic worth a 2-3 day project,
  2. propose a project name, slug, stack, and short description,
  3. break the work into 4-7 milestones, each shippable as one commit.

Output is a structured dict written to the projects + milestones tables.

We call Claude here because trend selection and project shaping are real
judgement calls — picking the topic is the hard part of doing this well,
and a hard-coded heuristic would give boring picks.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import claude_cli
import state
from config import (
    MIN_TRENDS_BEFORE_PLAN,
    MILESTONES_PER_PROJECT_MIN,
    MILESTONES_PER_PROJECT_MAX,
    PLANNER_MODEL,
    WORKSPACE_DIR,
)


PLANNER_PROMPT = """You are an AI agent infrastructure expert picking the
next portfolio project for a full-stack developer who wants to land an
AI agent engineering role in Germany. The output will auto-generate a
real GitHub repo over 1-2 weeks at a human pace via PRs.

YOU ARE RUNNING ON OPUS. Use the deeper judgment that buys you. Picking
the topic IS the hard part of doing this well. Don't just take the
trend with the highest score — read the candidates, think about which
one has the best combination of:
  (a) genuinely-trending in the AI agent space (not just "AI" generally),
  (b) buildable end-to-end by Sonnet workers in 6-10 milestones,
  (c) gives a recruiter a clear "oh, this person understands agent
      systems" signal,
  (d) demoable visually — a real running thing with a UI or live URL,
      not just a CLI library.

NICHE FILTER — only pick a topic if it fits ONE of these buckets:
- Agent frameworks / orchestrators (LangGraph-likes, multi-agent systems)
- Agent evals (rubric-based, LLM-as-judge, structured testing)
- Agent memory architectures (KG, episodic, working memory, scratchpad)
- Agent tools / MCP servers (real-world capability extensions)
- RAG-with-agents (retrieval as a tool, agentic retrieval, query planners)
- Agent observability / tracing
- Agent UX patterns (chat UIs that demo agent behavior well)
- Code agents (small, focused — not "another Cursor")
- Voice / multimodal agents

REJECT (do not pick):
- Pure ML training / fine-tuning (off-topic for agents)
- Vague chatbots ("a Claude wrapper")
- Anything that needs paid APIs beyond OpenAI/Anthropic free tier
- Anything that needs GPUs
- Anything requiring deployment on someone's paid infra
- Anything that's a thin wrapper around an existing trending repo

OUTPUT FORMAT — return ONLY a JSON object, nothing else:
{{
  "title": "Human-readable project name",
  "slug": "kebab-case-repo-slug",
  "description": "One sentence pitch (~140 chars). Lead with what it DOES.",
  "stack": ["python", "fastapi", "streamlit", "..."],
  "trend_id": <integer id from the list>,
  "rationale": "2-3 sentences on why THIS topic, why now, what the demo looks like.",
  "spec": "Markdown describing what this project does, why it exists, what's in scope, what's out, the demo flow, and an ASCII/mermaid architecture sketch. 500-800 words.",
  "milestones": [
    {{"title": "scaffold + readme", "description": "Initialize repo, write initial README, add license + gitignore + dev tooling."}},
    {{"title": "...", "description": "..."}}
  ]
}}

REQUIRED MILESTONE STRUCTURE:
- M1: "scaffold + readme" — repo skeleton, README, license, gitignore
- M2 to M(N-2): feature implementation, one milestone per major capability
- M(N-1): "demo + screenshots" — make the demo runnable end-to-end and add
  docs/screenshot.png + docs/demo.gif placeholder + record_demo.sh script
- M(N): "polish: readme + architecture + roadmap" — final portfolio pass

Number of milestones: between {min_m} and {max_m}.

TRENDS:
{trends}
"""


def _format_trends(trends: list) -> str:
    lines = []
    for t in trends:
        lines.append(
            f"  id={t['id']} src={t['source']} score={t['score']:.2f}\n"
            f"     title: {t['title']}\n"
            f"     url:   {t['url']}\n"
            f"     summary: {(t['summary'] or '')[:200]}"
        )
    return "\n".join(lines)


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "project"


def plan_next_project() -> int | None:
    """
    Plan one project. Returns the new project_id, or None if not enough
    trends are queued yet (caller should run scout first).
    """
    trends = state.unused_trends(limit=25)
    if len(trends) < MIN_TRENDS_BEFORE_PLAN:
        state.log("INFO", "planner", f"only {len(trends)} unused trends, need {MIN_TRENDS_BEFORE_PLAN}")
        return None

    prompt = PLANNER_PROMPT.format(
        min_m=MILESTONES_PER_PROJECT_MIN,
        max_m=MILESTONES_PER_PROJECT_MAX,
        trends=_format_trends(trends),
    )

    state.log("INFO", "planner",
              f"planning from {len(trends)} candidate trends (model={PLANNER_MODEL})")
    raw = claude_cli.call_claude(prompt, component="planner", model=PLANNER_MODEL,
                                 timeout_s=2400)
    plan = claude_cli.extract_json(raw)

    # Defensive parsing — Claude is good but not infallible.
    title = plan["title"].strip()
    slug = _slugify(plan.get("slug") or title)
    description = plan["description"].strip()
    spec = plan["spec"]
    trend_id = int(plan["trend_id"])
    milestones = plan["milestones"]

    if not (MILESTONES_PER_PROJECT_MIN <= len(milestones) <= MILESTONES_PER_PROJECT_MAX):
        raise ValueError(f"planner returned {len(milestones)} milestones, out of range")

    workspace_path = WORKSPACE_DIR / slug
    if workspace_path.exists():
        # Slug collision — append timestamp suffix so we don't clobber.
        slug = f"{slug}-{int(datetime.now(timezone.utc).timestamp())}"
        workspace_path = WORKSPACE_DIR / slug

    project_id = state.create_project(
        slug=slug,
        title=title,
        description=description,
        spec=spec,
        trend_id=trend_id,
        workspace_path=str(workspace_path),
    )
    state.add_milestones(
        project_id,
        [(i + 1, m["title"], m["description"]) for i, m in enumerate(milestones)],
    )
    state.mark_trend_used(trend_id)

    state.log(
        "INFO", "planner",
        f"planned project #{project_id} '{title}' ({slug}) with {len(milestones)} milestones",
    )
    return project_id


if __name__ == "__main__":
    state.init_db()
    pid = plan_next_project()
    print(f"\nplanned project_id={pid}")
    if pid:
        p = state.get_project(pid)
        print(f"  title: {p['title']}")
        print(f"  slug:  {p['slug']}")
        for m in state.project_milestones(pid):
            print(f"   M{m['seq']}: {m['title']}")
