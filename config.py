"""
Central configuration for agent-radar.

Sibling project to autodev, but specialized for the AI-agents niche:
trending agent frameworks, multi-agent systems, agent evals, MCP servers,
RAG-with-agents, etc. Drops the daily Opus meta-reviewer (autodev's
self-improvement layer) to keep Opus quota free for the user's interactive
work — Opus is reserved here for the planner only, where deep judgment
about which agent topic is worth a 2-week project actually pays off.
"""
from __future__ import annotations

import os
import platform
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# --- Local-only home (NOT on OneDrive) ----------------------------------- #
if platform.system() == "Windows":
    _APPDATA = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
else:
    _APPDATA = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
LOCAL_HOME = Path(os.getenv("AGENT_RADAR_LOCAL_HOME", str(_APPDATA / "agent-radar")))

# --- GitHub --------------------------------------------------------------- #
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

# --- Model assignments --------------------------------------------------- #
# User's explicit cost discipline: Opus only where deep judgment is needed
# (project planning), Sonnet for build agents, Haiku for marketing/SEO.
# No daily Opus meta-reviewer — saves quota for the user's primary work.
PLANNER_MODEL = os.getenv("PLANNER_MODEL", "claude-opus-4-7")
BUILDER_MODEL = os.getenv("BUILDER_MODEL", "claude-sonnet-4-6")
MARKETING_MODEL = os.getenv("MARKETING_MODEL", "claude-haiku-4-5-20251001")
CLAUDE_MODEL = BUILDER_MODEL  # default for general claude_cli calls
CLAUDE_BIN = os.getenv("CLAUDE_BIN", "claude")
CLAUDE_CALL_TIMEOUT_SECONDS = int(os.getenv("CLAUDE_CALL_TIMEOUT_SECONDS", "1800"))

# --- Paths --------------------------------------------------------------- #
DATA_DIR = LOCAL_HOME / "data"
WORKSPACE_DIR = LOCAL_HOME / "workspace"
LOG_DIR = BASE_DIR / "logs"
PROMPTS_DIR = BASE_DIR / "prompts"
DB_PATH = DATA_DIR / "agent-radar.db"

for d in (LOCAL_HOME, DATA_DIR, WORKSPACE_DIR, LOG_DIR, PROMPTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

# --- Throttles ----------------------------------------------------------- #
# Stricter than autodev because we share the user's Max plan with autodev
# itself plus the user's interactive Claude Code work.
CLAUDE_CALLS_PER_5H = int(os.getenv("CLAUDE_CALLS_PER_5H", "15"))
ORCHESTRATOR_TICK_SECONDS = int(os.getenv("ORCHESTRATOR_TICK_SECONDS", "900"))  # 15 min

# --- Commit drip pacing -------------------------------------------------- #
# Slightly offset hours from autodev so the two systems don't commit
# minute-for-minute together (would look obviously scripted on the graph).
WEEKDAY_COMMIT_HOURS = (20, 23)        # 8pm - 11pm (autodev was 19-23)
WEEKEND_COMMIT_HOURS = (11, 22)        # 11am - 10pm (autodev was 10-23)
COMMITS_PER_DAY_MIN = 1
COMMITS_PER_DAY_MAX = 3
SKIP_DAY_PROBABILITY = 0.22            # rests slightly more than autodev
MIN_COMMIT_GAP_SECONDS = int(os.getenv("MIN_COMMIT_GAP_SECONDS", "2400"))  # 40 min

PR_MERGE_DELAY_MIN_SECONDS = int(os.getenv("PR_MERGE_DELAY_MIN_SECONDS", "1200"))  # 20 min
PR_MERGE_DELAY_MAX_SECONDS = int(os.getenv("PR_MERGE_DELAY_MAX_SECONDS", "3600"))  # 60 min

# --- Scout config --------------------------------------------------------- #
TRENDS_PER_SCOUT = 30
MIN_TRENDS_BEFORE_PLAN = 8

# --- Project sizing ------------------------------------------------------- #
# Bigger, more polished projects than autodev. The whole positioning of
# agent-radar is "fewer projects, each demo-ready and SEO-tuned".
MILESTONES_PER_PROJECT_MIN = 6
MILESTONES_PER_PROJECT_MAX = 10

# --- Safety caps --------------------------------------------------------- #
MAX_ACTIVE_PROJECTS = 1
MAX_PROJECTS_PER_WEEK = 1   # half autodev's rate, more polish per project

# --- Multi-agent flow ---------------------------------------------------- #
ENABLE_REVIEWER = bool(int(os.getenv("ENABLE_REVIEWER", "1")))
MAX_FIX_ROUNDS = int(os.getenv("MAX_FIX_ROUNDS", "1"))
MAX_MILESTONE_ATTEMPTS = int(os.getenv("MAX_MILESTONE_ATTEMPTS", "3"))

# --- Marketing ----------------------------------------------------------- #
ENABLE_MARKETING = bool(int(os.getenv("ENABLE_MARKETING", "1")))
ENABLE_MARKETING_AUTO_TRIGGER = bool(int(os.getenv("ENABLE_MARKETING_AUTO_TRIGGER", "1")))

# --- SEO -----------------------------------------------------------------#
# More aggressive than autodev: always enable Pages where possible, push
# topic count to the GitHub max (20).
SEO_MAX_TOPICS = int(os.getenv("SEO_MAX_TOPICS", "18"))
SEO_FORCE_ENABLE_PAGES = bool(int(os.getenv("SEO_FORCE_ENABLE_PAGES", "1")))
