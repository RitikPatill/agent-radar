"""
Trend scout for the AI-agent niche specifically. Where autodev's scout
casts a wide net across AI/ML, agent-radar's scout filters hard for
agent-related signal: agent frameworks, multi-agent systems, agent evals,
MCP servers, agent memory, agent observability, and agentic RAG.

Sources:
- GitHub Trending (Python + TypeScript) — filtered to repos whose name or
  description mentions agent / langgraph / mcp / etc.
- Hacker News via Algolia API — query for "agent" with last-7d filter.
- HuggingFace Papers — filtered to titles mentioning agent / multi-agent /
  tool-use / LLM-as-judge.
- r/MachineLearning, r/LocalLLaMA via the public .json endpoints —
  posts mentioning agent / framework keywords.

Scoring is two-stage: a fast keyword-density score for the planner queue,
then the Opus planner does the smart selection later. We keep low-signal
trends out of the queue rather than relying on the planner to filter
mountains of noise.
"""
from __future__ import annotations

import re
from typing import Iterable

import requests
from bs4 import BeautifulSoup

import state


# Strict agent-niche regex. We deliberately do NOT include generic AI/ML
# words like "llm" alone, "openai", "rag" by themselves — the planner
# will see context anyway, and over-broad filters dilute the queue.
AGENT_KEYWORDS = re.compile(
    r"\b("
    r"agent|agents|agentic|"
    r"multi[- ]?agent|"
    r"langgraph|crewai|autogen|swarm|smolagents|babyagi|"
    r"mcp[- ]server|model[- ]context[- ]protocol|"
    r"tool[- ]use|tool[- ]calling|function[- ]calling|"
    r"agent[- ](memory|eval|tracing|orchestrat|framework|loop)|"
    r"llm[- ]as[- ]judge|llm[- ]evals|"
    r"voice[- ]agent|browser[- ]agent|computer[- ]use|"
    r"react[- ]agent|reflection[- ]agent|planner[- ]agent"
    r")\b",
    re.IGNORECASE,
)

# Secondary signal — matches indicate AI relevance but not agent-specific.
# We use these only as a small bonus when paired with at least one agent
# keyword, NOT as a primary include filter.
AI_CONTEXT = re.compile(
    r"\b(llm|claude|gpt|anthropic|openai|llama|mistral|rag|"
    r"retrieval|embeddings?|vector|prompt|reasoning|"
    r"tool|function|memory|trace|eval|judge|planner)\b",
    re.IGNORECASE,
)


def _agent_score(text: str) -> float:
    """
    Returns a score in [0, 1]. Requires at least one strict agent keyword
    to register at all — avoids dragging in generic AI repos.
    """
    if not text:
        return 0.0
    agent_hits = len(AGENT_KEYWORDS.findall(text))
    if agent_hits == 0:
        return 0.0
    ctx_hits = len(AI_CONTEXT.findall(text))
    # Saturate at 4 agent hits + ctx contribution.
    return min(agent_hits / 4.0 + ctx_hits / 12.0, 1.0)


# --- GitHub Trending ------------------------------------------------------ #

def _scout_github_trending(language: str) -> int:
    inserted = 0
    url = f"https://github.com/trending/{language}?since=daily"
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "agent-radar/0.1"})
        r.raise_for_status()
    except requests.RequestException as e:
        state.log("WARN", "scout", f"github trending {language}: {e}")
        return 0
    soup = BeautifulSoup(r.text, "html.parser")
    for box in soup.select("article.Box-row"):
        link = box.select_one("h2 a")
        if not link:
            continue
        repo_path = link.get("href", "").strip("/")
        if not repo_path or "/" not in repo_path:
            continue
        title = repo_path
        repo_url = f"https://github.com/{repo_path}"
        desc_el = box.select_one("p")
        summary = desc_el.get_text(" ", strip=True) if desc_el else ""
        score = _agent_score(f"{title} {summary}")
        if score < 0.25:  # niche filter — skip non-agent repos
            continue
        score = min(0.5 + 0.5 * score, 1.0)  # boost: GitHub-trending prior
        if state.insert_trend("github_trending", title, repo_url, summary, score,
                              {"language": language}):
            inserted += 1
    return inserted


# --- Hacker News ---------------------------------------------------------- #

def _scout_hn() -> int:
    inserted = 0
    url = "https://hn.algolia.com/api/v1/search"
    queries = ["agent OR agentic OR \"multi-agent\"", "MCP server", "LangGraph OR CrewAI"]
    for q in queries:
        try:
            r = requests.get(
                url,
                params={"query": q, "tags": "story", "hitsPerPage": 30},
                timeout=15,
            )
            r.raise_for_status()
            hits = r.json().get("hits", [])
        except requests.RequestException as e:
            state.log("WARN", "scout", f"hn {q!r}: {e}")
            continue
        for h in hits:
            title = h.get("title") or h.get("story_title") or ""
            link = h.get("url") or h.get("story_url") or ""
            if not title or not link:
                continue
            score = _agent_score(title)
            if score < 0.20:
                continue
            points = h.get("points") or 0
            comments = h.get("num_comments") or 0
            popularity = min((points + comments) / 400.0, 1.0)
            score = min(0.4 * popularity + 0.6 * score, 1.0)
            if state.insert_trend("hn", title, link, "", score, {"points": points}):
                inserted += 1
    return inserted


# --- HuggingFace papers --------------------------------------------------- #

def _scout_hf_papers() -> int:
    inserted = 0
    url = "https://huggingface.co/papers"
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "agent-radar/0.1"})
        r.raise_for_status()
    except requests.RequestException as e:
        state.log("WARN", "scout", f"hf papers: {e}")
        return 0
    soup = BeautifulSoup(r.text, "html.parser")
    for a in soup.select("article a[href^='/papers/']"):
        href = a.get("href", "")
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 12:
            continue
        score = _agent_score(title)
        if score < 0.30:
            continue
        full_url = f"https://huggingface.co{href}"
        score = min(0.6 + 0.4 * score, 1.0)  # papers are inherently high-signal
        if state.insert_trend("hf_papers", title, full_url, "", score, {}):
            inserted += 1
    return inserted


# --- Reddit (read-only public JSON) -------------------------------------- #

def _scout_reddit(subreddit: str) -> int:
    """
    Pull top posts of the week from a subreddit. Reddit's .json endpoint
    is open without auth for read-only browse. Filter by agent score.
    """
    inserted = 0
    url = f"https://www.reddit.com/r/{subreddit}/top.json?t=week&limit=30"
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "agent-radar/0.1"})
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        state.log("WARN", "scout", f"reddit r/{subreddit}: {e}")
        return 0
    for child in data.get("data", {}).get("children", []):
        post = child.get("data", {})
        title = post.get("title") or ""
        # Prefer external link if present, else the reddit thread.
        link = post.get("url_overridden_by_dest") or f"https://reddit.com{post.get('permalink', '')}"
        score = _agent_score(title)
        if score < 0.25:
            continue
        ups = post.get("ups") or 0
        popularity = min(ups / 600.0, 1.0)
        score = min(0.4 * popularity + 0.6 * score, 1.0)
        if state.insert_trend(f"reddit:{subreddit}", title, link, "", score, {"ups": ups}):
            inserted += 1
    return inserted


# --- Public entry --------------------------------------------------------- #

def run_scout() -> int:
    total = 0
    sources = [
        (lambda: _scout_github_trending("python"), "github/python"),
        (lambda: _scout_github_trending("typescript"), "github/typescript"),
        (lambda: _scout_hn(), "hn"),
        (lambda: _scout_hf_papers(), "hf-papers"),
        (lambda: _scout_reddit("LocalLLaMA"), "reddit/LocalLLaMA"),
        (lambda: _scout_reddit("LangChain"), "reddit/LangChain"),
        (lambda: _scout_reddit("AI_Agents"), "reddit/AI_Agents"),
    ]
    for fn, label in sources:
        n = fn()
        state.log("INFO", "scout", f"{label}: +{n} agent-niche trends")
        total += n
    return total


if __name__ == "__main__":
    state.init_db()
    n = run_scout()
    print(f"\nInserted {n} new trends.")
    for t in state.unused_trends(limit=15):
        print(f"  [{t['source']:20s}] {t['score']:.2f}  {t['title'][:80]}")
