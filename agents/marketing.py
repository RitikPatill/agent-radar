"""
Marketing draftsman. Runs after a project completes. Generates
platform-specific draft posts that the user reviews and posts manually.

Why drafts, not auto-post: every platform that matters (LinkedIn, Reddit,
Hacker News, Twitter) has explicit anti-automation ToS. Auto-posting gets
accounts banned. Brand-new accounts trigger spam heuristics on day one.
The authentic move is to write good drafts, hand them to the user, let
them post in five minutes per channel. Same reach, no risk.

The one truly safe auto-channel is GitHub Discussions on the user's own
repo — that's first-party content, no platform ToS issue. We post a
"Project shipped" thread there automatically.

Model: Haiku 4.5. Marketing copy is short, structurally repetitive, and
doesn't benefit from Sonnet/Opus's deeper reasoning. Using Haiku here
saves the user's Sonnet quota for actual building work and Opus for the
daily meta-review.

Outputs:
  autodev/drafts/<slug>/linkedin.md          — 1300-char professional post
  autodev/drafts/<slug>/twitter_thread.md    — 5-7 tweet thread
  autodev/drafts/<slug>/hackernews.md        — title + Show HN comment
  autodev/drafts/<slug>/devto.md             — long-form technical article
  autodev/drafts/<slug>/index.md             — copy-paste cheatsheet

The user reads index.md, picks the channels they want, copies the text,
posts. ~5 minutes per project release.
"""
from __future__ import annotations

import re
from pathlib import Path

import claude_cli
import state
from config import MARKETING_MODEL, BASE_DIR


# Each platform-specific prompt is tuned to that platform's culture: what
# length, tone, and structure get engagement THERE. Generic LinkedIn copy
# bombs on HN. Generic HN copy reads as cold on LinkedIn. Hence separate.

LINKEDIN_PROMPT = """Write a LinkedIn post announcing a personal AI/ML
project. Audience: AI/ML hiring managers and engineers in Germany.

PROJECT TITLE: {title}
PITCH: {description}
WHAT IT DOES (from spec):
{spec_excerpt}
GITHUB: {repo_url}

CONSTRAINTS:
- ~1300 characters TOTAL (LinkedIn cuts off at 1300 in feed view).
- Hook in first sentence. No "I'm excited to share". No "Thrilled to announce".
- Concrete: lead with what the project DOES, not how I FEEL about it.
- ONE technical detail that makes the project sound real.
- ONE honest tradeoff or constraint (shows engineering maturity).
- End with a question that invites a reply (not a generic CTA).
- No emoji. No hashtags except 1-2 at the very bottom (#AI #LLM or similar).
- First-person from Ritik's voice. Direct, dry, technical.

Output ONLY the post text. No preamble. No "Here's the post:".
"""

TWITTER_PROMPT = """Write a Twitter/X thread of 5-7 tweets announcing a
personal AI/ML project. Each tweet ≤ 280 characters. Number them like
"1/", "2/", etc.

PROJECT TITLE: {title}
PITCH: {description}
WHAT IT DOES:
{spec_excerpt}
GITHUB: {repo_url}

CONSTRAINTS:
- Tweet 1: hook with the most interesting concrete fact about the project.
- Tweets 2-5: technical detail per tweet (architecture, key choice,
  gotcha, demo description).
- Tweet 6 or 7: link to repo + invitation to try it.
- No emoji except in tweet 1 if it really earns its place. Default: none.
- No hashtag soup. At most 1 hashtag per tweet, sparingly.
- Voice: builder talking to other builders.

Output ONLY the thread, separated by blank lines.
"""

HACKERNEWS_PROMPT = """Draft a Hacker News submission for a personal
AI/ML project.

PROJECT TITLE: {title}
PITCH: {description}
WHAT IT DOES:
{spec_excerpt}
GITHUB: {repo_url}

OUTPUT TWO PARTS:

# Title
A single line, max 80 chars. Format: "Show HN: {{name}} – {{description}}".
Be descriptive, not clickbait. HN moderators kill clickbait fast.

# Lead comment
Write the FIRST comment Ritik should post under his own submission. This
is convention on HN — explain context, motivation, what's interesting,
what's NOT done yet. ~150-300 words. Honest about limits. No marketing
language. No emoji. Plain prose.

Output exactly those two sections, in order. Nothing else.
"""

DEVTO_PROMPT = """Write a Dev.to article (long-form technical writeup)
about a personal AI/ML project.

PROJECT TITLE: {title}
PITCH: {description}
FULL SPEC:
{spec}
GITHUB: {repo_url}

CONSTRAINTS:
- 1500-2500 words.
- Frontmatter at top:
    ---
    title: "..."
    published: false
    description: "..."
    tags: ai, llm, python, opensource
    ---
- Sections: Why I built this, How it works (with one architecture
  diagram in mermaid), Key technical choices and tradeoffs, What I'd
  do differently, How to try it.
- Include 2-3 small code snippets that illustrate the design.
- First-person, technical, dry. No "in this article we will explore".
- Be honest about scope and limitations.
- No emoji.

Output the full article in markdown.
"""


# --- Helpers --------------------------------------------------------------- #

def _spec_excerpt(spec: str, max_chars: int = 800) -> str:
    """Pull the first ~max_chars of the project spec for prompt brevity."""
    if not spec:
        return ""
    text = spec.strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    last_period = cut.rfind(". ")
    return cut[:last_period + 1] if last_period > 200 else cut


def _platform_call(prompt: str, component: str) -> str:
    """All marketing calls share the same Haiku invocation pattern."""
    return claude_cli.call_claude(
        prompt,
        component=component,
        model=MARKETING_MODEL,
        allowed_tools=[],         # text generation only — no tools needed
        timeout_s=300,
    )


# --- Public entry --------------------------------------------------------- #

def draft_for_project(project_id: int) -> Path:
    """
    Generate platform drafts for the given completed project. Returns the
    drafts directory path. Idempotent — re-running overwrites existing
    drafts (useful when meta-reviewer tweaks marketing prompts).
    """
    project = state.get_project(project_id)
    if not project:
        raise ValueError(f"no project {project_id}")

    drafts_dir = BASE_DIR / "drafts" / project["slug"]
    drafts_dir.mkdir(parents=True, exist_ok=True)

    repo_url = project["repo_url"] or f"https://github.com/RitikPatill/{project['slug']}"
    spec = project["spec"] or ""
    spec_excerpt = _spec_excerpt(spec)

    common_kwargs = {
        "title": project["title"],
        "description": project["description"],
        "spec_excerpt": spec_excerpt,
        "spec": spec,
        "repo_url": repo_url,
    }

    # Generate each platform's draft. We run them sequentially rather than
    # in parallel because all four hit the same Max plan auth and we'd
    # rather not race the rate-limit detector.
    state.log("INFO", "marketing", f"drafting for project '{project['slug']}' (Haiku)")

    artifacts = {
        "linkedin.md": _platform_call(LINKEDIN_PROMPT.format(**common_kwargs), "marketing:linkedin"),
        "twitter_thread.md": _platform_call(TWITTER_PROMPT.format(**common_kwargs), "marketing:twitter"),
        "hackernews.md": _platform_call(HACKERNEWS_PROMPT.format(**common_kwargs), "marketing:hn"),
        "devto.md": _platform_call(DEVTO_PROMPT.format(**common_kwargs), "marketing:devto"),
    }

    for name, content in artifacts.items():
        (drafts_dir / name).write_text(content.strip() + "\n", encoding="utf-8")

    # Index.md is the cheatsheet — quick navigation for the user.
    index = _build_index(project, drafts_dir, list(artifacts.keys()))
    (drafts_dir / "index.md").write_text(index, encoding="utf-8")

    state.log("INFO", "marketing",
              f"drafts ready at autodev/drafts/{project['slug']}/ ({len(artifacts)} channels)")
    return drafts_dir


def _build_index(project: dict, drafts_dir: Path, files: list[str]) -> str:
    repo_url = project["repo_url"] or ""
    lines = [
        f"# Marketing drafts — {project['title']}",
        "",
        f"Generated by autodev's marketing agent (Haiku 4.5).",
        f"Repo: {repo_url}",
        "",
        "## How to use",
        "",
        "Each file in this folder is a platform-specific draft. Read,",
        "edit if needed, post manually. Order I'd suggest:",
        "",
        "1. `linkedin.md` — most important for Berlin AI/ML hiring",
        "2. `hackernews.md` — submit at 7am US Eastern (1pm CET) for best traction",
        "3. `twitter_thread.md` — post the day after HN; quote-tweet your own HN if it lands",
        "4. `devto.md` — needs more time, post within the week",
        "",
        "## Drafts in this folder",
        "",
    ]
    for f in files:
        lines.append(f"- [{f}]({f})")
    lines.extend([
        "",
        "## What NOT to do",
        "",
        "- Do not auto-post any of these. LinkedIn / Reddit / HN / Twitter all ban automation.",
        "- Do not post all on the same day. Stagger across 3-4 days for sustained attention.",
        "- Do not post AI-flavored versions verbatim. Read each one and adjust 1-2 sentences",
        "  in your voice — that small humanization defeats AI-content detection on LinkedIn.",
    ])
    return "\n".join(lines) + "\n"
