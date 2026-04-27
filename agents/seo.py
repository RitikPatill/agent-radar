"""
GitHub SEO agent. Optimizes a generated repo's GitHub-side metadata so it
shows up on topic pages, in GitHub search, and presents well when shared.

What it actually does (all via first-party GitHub API on YOUR OWN repos —
zero ban risk, no platform ToS issue):

  1. Sets 8-15 topic tags on the repo (GitHub Topics powers topic landing
     pages and is a strong search signal).
  2. Refreshes the repo description with a keyword-dense version.
  3. Sets the homepage URL to the GitHub Pages URL where applicable.
  4. Enables GitHub Pages on `main` for projects that have a UI / docs site.

Model: Haiku 4.5. Topic curation and short-copy generation is a small,
structured task — Haiku is the right choice cost/quality-wise. Sonnet
quota stays free for actual building.

Trigger: runs once per project on `done` transition, BEFORE the marketing
draftsman (so the marketing drafts can reference the live Pages URL).
Manual: `python orchestrator.py seo [slug]`.
"""
from __future__ import annotations

from pathlib import Path

import claude_cli
import publisher
import state
from config import MARKETING_MODEL, SEO_FORCE_ENABLE_PAGES, SEO_MAX_TOPICS


# Allowlist heavily weighted toward agent topics. agent-radar only ships
# agent-niche projects so the topics need to match. Generic AI tags are
# included so the agent project also catches generic-AI search traffic.
RELEVANT_TOPICS = """
agents, ai-agents, autonomous-agents, multi-agent, agent-framework,
agentic-ai, agentic-workflows, agent-orchestration, agent-memory,
agent-evals, llm-as-judge, agent-tracing, agent-observability,
mcp, model-context-protocol, mcp-server, tool-use, tool-calling,
function-calling, langgraph, langchain, llamaindex, crewai, autogen,
llm, ai, claude, anthropic, openai, gpt, llama, mistral,
rag, retrieval-augmented-generation, agentic-rag, semantic-search,
vector-database, embeddings, knowledge-graph,
voice-agent, browser-agent, computer-use, code-agent, coding-agent,
prompt-engineering, prompts, evals, eval-framework,
fastapi, streamlit, gradio, nextjs, typescript, python,
machine-learning, nlp, multimodal,
chatbot, copilot, llmops, mlops,
open-source, oss, cli-tool, web-app, api,
research, paper-implementation
"""

PROMPT = """You are doing GitHub SEO for a portfolio project. Pick the
metadata that maximizes discoverability on GitHub topic pages and
in-platform search.

PROJECT TITLE: {title}
PITCH: {description}
SPEC:
{spec}

REPO USERNAME: {username}
REPO SLUG: {slug}

Available high-signal topics (you may use these AND add specific ones
the project clearly matches even if not listed; do NOT invent low-traffic
made-up topics):
{topic_pool}

Output ONLY a JSON object with these fields:
{{
  "topics": ["topic-1", "topic-2", ...],
    /*  8-15 lowercase hyphenated tags. Mix at least 3 broad (e.g. "ai",
        "llm", "python") with project-specific ones (e.g. "knowledge-graph"
        for a KG project). Do not pad past 15 with weak guesses.       */
  "description": "<= 350 chars optimized repo description",
    /*  Lead with what it does, plain English, keyword-dense but readable.
        No emoji. No marketing words. Should answer "what is this and
        what's it for" in one sentence.                                 */
  "homepage": null,
    /*  null unless the project has a real demo URL we can deduce
        (e.g. when GitHub Pages is enabled, this becomes
        https://{username}.github.io/{slug}/ — but only if the repo
        actually serves something there).                              */
  "should_enable_pages": false
    /*  true ONLY if the project has a static site or HTML output that
        makes sense to host on Pages. For a backend-only library, false.
        For a Streamlit/FastAPI app with no static export, false.
        For a docs site or a rendered demo, true.                       */
}}
"""


def configure_seo(project_id: int) -> dict:
    """
    Compute and apply SEO settings for the project. Returns the applied
    config dict.
    """
    project = state.get_project(project_id)
    if not project:
        raise ValueError(f"no project {project_id}")

    username = publisher.detect_username()
    prompt = PROMPT.format(
        title=project["title"],
        description=project["description"],
        spec=(project["spec"] or "")[:2000],
        username=username,
        slug=project["slug"],
        topic_pool=RELEVANT_TOPICS,
    )

    state.log("INFO", "seo", f"computing SEO config for {project['slug']} (Haiku)")
    raw = claude_cli.call_claude(
        prompt,
        component="seo",
        model=MARKETING_MODEL,
        allowed_tools=[],
        timeout_s=120,
    )
    config = claude_cli.extract_json(raw)

    topics = (config.get("topics") or [])[:SEO_MAX_TOPICS]
    description = config.get("description") or project["description"]
    homepage = config.get("homepage")
    # SEO_FORCE_ENABLE_PAGES = True for agent-radar by default — every project
    # gets a Pages URL even if it's just a docs/index.html. Recruiters love
    # clickable demo links and we'd rather have a placeholder Pages URL than
    # no homepage at all.
    should_pages = SEO_FORCE_ENABLE_PAGES or bool(config.get("should_enable_pages"))

    if topics:
        publisher.set_repo_topics(project["slug"], topics)

    pages_url: str | None = None
    if should_pages:
        pages_url = publisher.enable_github_pages(project["slug"])
        if pages_url and not homepage:
            homepage = pages_url

    publisher.update_repo_meta(project["slug"], description=description, homepage=homepage)

    state.log("INFO", "seo",
              f"applied to {project['slug']}: {len(topics)} topics, "
              f"pages={'on' if pages_url else 'off'}, homepage={homepage or 'none'}")
    return {
        "topics": topics,
        "description": description,
        "homepage": homepage,
        "pages_url": pages_url,
    }
