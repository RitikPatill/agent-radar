# agent-radar

A specialized sibling to [autodev](https://github.com/RitikPatill/autodev),
focused entirely on the **AI agent niche**: agent frameworks, multi-agent
systems, MCP servers, agent evals, agentic RAG, agent memory architectures,
agent observability.

It scouts trending agent topics from HN, GitHub Trending, HuggingFace
Papers, and three subreddits (`r/LocalLLaMA`, `r/LangChain`, `r/AI_Agents`),
filters hard for the agent niche, lets an Opus planner pick the most
interesting candidate, then a Sonnet build chain ships it as a public
GitHub repo over 1-2 weeks at a human pace via PRs.

> Status: working sibling system. Pacing is deliberately slower than
> autodev (1 project/week vs 2) because each project gets more polish:
> bigger milestone count, demo screenshots, GitHub Pages enabled by
> default, more aggressive topic-tagging for SEO.

---

## Differences from autodev

| Dimension          | autodev (general AI/ML)        | agent-radar (this repo)              |
|--------------------|---------------------------------|---------------------------------------|
| Topic filter       | Broad: any AI/ML topic         | Strict: agent-niche only              |
| Trend sources      | HN, GitHub, HF Papers          | + 3 agent subreddits, harder filter   |
| Planner model      | Sonnet                         | **Opus** — deeper topic-selection      |
| Daily Opus meta    | Yes (eval-gated improvement)   | **No** — Opus quota saved for primary work |
| Project cadence    | 2/week                         | 1/week                                |
| Milestones/project | 4-7                            | 6-10 (more polish per project)        |
| GitHub Pages       | Only if project has UI         | Always-on (every project gets a URL)  |
| Topic tags         | 8-15                           | Up to 18                              |

## Architecture

```
  ┌─────────┐   ┌─────────┐   ┌─────────┐   ┌──────────┐   ┌────────────┐
  │  scout  │──▶│ planner │──▶│ builder │──▶│ publisher│──▶│  GitHub    │
  └─────────┘   └─Opus────┘   └────┬────┘   └──────────┘   └────────────┘
       ▲                           │             ▲
       │                           ▼             │
       │                  ┌────────────────┐     │
       │                  │ agent chain:   │     │
       │                  │  architect →   │     │
       │                  │  coder →       │     │
       │                  │  reviewer →    │     │
       │                  │  readme_curator│     │
       │                  └────────────────┘     │
       │                                          │
       │                  ┌────────────────┐     │
       │                  │ on completion: │     │
       │                  │  seo (Haiku)   │     │
       │                  │  marketing     │     │
       │                  │  (Haiku)       │     │
       │                  └────────────────┘     │
       │                                          │
       └────── orchestrator (tick loop, SQLite state) ──┘
```

## Components

| File / dir                 | Role                                            | Model       |
|----------------------------|-------------------------------------------------|-------------|
| `scout.py`                 | Pulls agent-niche trends from 7 sources         | none (HTTP) |
| `planner.py`               | Picks ONE topic, writes spec, milestones        | Opus 4.7    |
| `agents/architect.py`      | Plans file changes (read-only)                  | Sonnet 4.6  |
| `agents/coder.py`          | Implements the plan (full tools)                | Sonnet 4.6  |
| `agents/reviewer.py`       | Reads diff, returns pass/fix verdict            | Sonnet 4.6  |
| `agents/readme_curator.py` | Owns README quality every milestone             | Sonnet 4.6  |
| `agents/seo.py`            | Sets topics, Pages, repo description            | Haiku 4.5   |
| `agents/marketing.py`      | Drafts LinkedIn/Twitter/HN/Dev.to posts         | Haiku 4.5   |
| `publisher.py`             | GitHub repo + branch + PR + squash-merge        | none (API)  |
| `orchestrator.py`          | Tick loop, pacing, self-heal, retries           | none        |
| `state.py`                 | SQLite (state in `%LOCALAPPDATA%\agent-radar`)  | none        |
| `claude_cli.py`            | Wrapper around `claude -p` headless             | none        |

## Setup

Same as autodev — see [autodev's README](https://github.com/RitikPatill/autodev).
TL;DR: Python 3.10+, Claude Code CLI authenticated to a Max plan, a fine-grained
GitHub PAT in `.env`, then `python orchestrator.py preflight`.

## Running

```bash
python orchestrator.py run        # loop forever
python orchestrator.py tick       # one tick (debug)
python orchestrator.py scout      # refresh trend pool
python orchestrator.py plan       # plan one project (uses Opus)
python orchestrator.py status     # current project + milestones
python orchestrator.py health     # full system check
python orchestrator.py seo <slug> # apply SEO to a repo
python orchestrator.py marketing  # generate posting drafts
```

For unattended operation: `install_autostart.ps1` registers a Task
Scheduler entry that auto-starts on login with a 30-min heartbeat
(offset 15 min from autodev so they don't tick on the same minute).

## Why this exists separately from autodev

Two reasons.

**Specialization beats generalization for hiring signal.** A recruiter
filtering for "AI agent engineer" hits topic pages and search like
`agent-framework`, `multi-agent`, `mcp-server`. agent-radar's projects
are tagged for those queries; autodev's spread across general AI/ML.
Two specialized portfolios catch more queries than one generic one.

**Cost discipline.** autodev runs an Opus daily meta-reviewer for eval-
gated self-improvement. That's worth the Opus tokens for one orchestrator,
not two. agent-radar drops the daily meta and uses Opus only for the
planner — the highest-leverage call where deep judgment about which
agent topic to invest a 1-2 week project into matters most.

## Roadmap

- [ ] Auto-screenshot agent that runs the generated project and captures
      docs/screenshot.png + docs/demo.gif via Playwright
- [ ] Per-project landing page in `docs/` deployed to GitHub Pages
- [ ] Agent quality scoring loop — track stars/views per repo, feed back
      into planner prompt as historical signal

## License

MIT — see [LICENSE](LICENSE).

---

Built autonomously by [autodev](https://github.com/RitikPatill/autodev)'s
sibling system. agent-radar is the specialized agent-niche cousin.
