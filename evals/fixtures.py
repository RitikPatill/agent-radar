"""
Frozen test cases for prompt evaluation. Each fixture pairs an input
(matching the real agent's kwargs) with rubric criteria the output should
satisfy.

Fixtures are deliberately small: enough to discriminate between a good
prompt and a bad one, not so big that running them costs significant
quota. ~3 per agent is the sweet spot.

Adding fixtures over time is good — it sharpens what "improvement" means.
But every fixture is a quota cost forever, so don't over-add.
"""
from __future__ import annotations


# --- Architect fixtures --------------------------------------------------- #
# The architect outputs a plan in markdown. Rubric grades its specificity,
# scope discipline, and inclusion of required sections.

ARCHITECT_FIXTURES = [
    {
        "id": "architect-fastapi-health",
        "milestone": {
            "seq": 2,
            "title": "add /health endpoint with test",
            "description": (
                "Add a GET /health endpoint to the existing FastAPI app that "
                "returns {\"status\": \"ok\"}. Wire it into the main router. "
                "Add one pytest test that hits the endpoint and asserts the "
                "response."
            ),
        },
        "spec": (
            "A FastAPI service for project status checks. Single-file app "
            "at app/main.py, pytest in tests/. Python 3.11."
        ),
        "all_milestones_str": (
            "  M1: scaffold + readme [committed]\n"
            "  M2: add /health endpoint [pending]\n"
            "  M3: add /version endpoint reading from package metadata [pending]\n"
            "  M4: dockerize + readme polish [pending]"
        ),
        "rubric_criteria": [
            "Plan names specific file paths (app/main.py, tests/test_health.py or similar)",
            "Plan describes the endpoint signature (route, method, return shape)",
            "Plan describes the test (what it asserts)",
            "Plan does NOT pre-implement /version or dockerize work (M3, M4)",
            "Plan flags whether requirements.txt needs a change (httpx for testing) or notes none needed",
        ],
    },
    {
        "id": "architect-readme-only",
        "milestone": {
            "seq": 5,
            "title": "polish readme with usage examples",
            "description": (
                "Rewrite README to include a Usage section with 3 example "
                "CLI invocations and their expected outputs. Update the "
                "install instructions to reflect the published PyPI name."
            ),
        },
        "spec": (
            "A small CLI tool 'csvjson' that converts CSV files to JSON. "
            "Single Python package, click-based CLI, published on PyPI."
        ),
        "all_milestones_str": (
            "  M1-M4: feature implementation [committed/merged]\n"
            "  M5: polish readme [pending]"
        ),
        "rubric_criteria": [
            "Plan focuses on README.md only, not code files",
            "Plan specifies which 3 CLI examples to show (or describes them concretely)",
            "Plan addresses the install instruction update explicitly",
            "Plan does NOT propose adding new features or changing source code",
        ],
    },
    {
        "id": "architect-bug-investigation",
        "milestone": {
            "seq": 3,
            "title": "fix flaky cosine similarity test",
            "description": (
                "The test_cosine_similarity test in tests/test_retrieval.py "
                "fails intermittently with a 1e-7 difference. Investigate "
                "and fix the underlying cause — do not just relax the "
                "assertion tolerance."
            ),
        },
        "spec": (
            "A small KG retrieval engine with cosine similarity over "
            "pre-computed embeddings stored in SQLite."
        ),
        "all_milestones_str": (
            "  M1: scaffold [committed]\n"
            "  M2: cosine similarity implementation [merged]\n"
            "  M3: fix flaky test [pending]"
        ),
        "rubric_criteria": [
            "Plan proposes investigating the source of nondeterminism (e.g. dict iteration, FP order, etc.)",
            "Plan calls out which file to read first to diagnose",
            "Plan does NOT recommend simply increasing tolerance",
            "Plan includes a verification step (run test multiple times)",
        ],
    },
]


# --- README curator fixtures ---------------------------------------------- #
# The curator outputs an updated README. Rubric grades structure, accuracy
# vs the milestone scope, and avoidance of AI-tells.

README_CURATOR_FIXTURES = [
    {
        "id": "readme-incremental-after-feature",
        "is_final": False,
        "project": {
            "title": "Embedding Cache",
            "description": "An in-memory embedding cache with TTL eviction for OpenAI/Anthropic embedding APIs.",
            "spec": "Python library, single module, SQLite-backed persistent layer optional.",
            "slug": "embedding-cache",
        },
        "milestone": {
            "seq": 3,
            "title": "add SQLite persistent layer",
            "description": (
                "Add an optional SQLite backend so the cache survives "
                "process restarts. Auto-migrates schema. Settable via "
                "EmbeddingCache(persist_path='cache.db')."
            ),
        },
        "preexisting_readme": (
            "# Embedding Cache\n\n"
            "In-memory embedding cache with TTL eviction.\n\n"
            "## Quickstart\n```python\nfrom embedding_cache import EmbeddingCache\n"
            "cache = EmbeddingCache(ttl=3600)\n```\n"
        ),
        "rubric_criteria": [
            "Updated README mentions the SQLite persistence feature added in M3",
            "Updated README preserves the existing Quickstart section",
            "Updated README does NOT contain emoji",
            "Updated README does NOT mention AI / Claude / autodev anywhere",
            "Output ends with a Conventional Commit line: COMMIT: docs(...)... or COMMIT: docs:...",
        ],
    },
    {
        "id": "readme-final-polish",
        "is_final": True,
        "project": {
            "title": "MicroFeed",
            "description": "A self-hosted RSS reader with full-text search.",
            "spec": "FastAPI backend + Vue frontend. SQLite + FTS5. Single docker image.",
            "slug": "microfeed",
        },
        "milestone": {
            "seq": 6,
            "title": "polish readme for portfolio",
            "description": "Final pass: pitch, demo placeholder, quickstart, usage, architecture, roadmap, license, attribution footer.",
        },
        "preexisting_readme": (
            "# MicroFeed\n\nIt's a feed reader.\n\n"
            "## Setup\n```\ndocker run microfeed\n```\n"
        ),
        "rubric_criteria": [
            "Polished README contains all required sections: pitch, quickstart, usage, architecture, roadmap, license",
            "Polished README contains a demo GIF placeholder (e.g. ![demo](docs/demo.gif) with a TODO comment)",
            "Polished README contains the autodev attribution footer",
            "Polished README does NOT use emoji",
            "Polished README does NOT use marketing language like 'powerful', 'amazing', 'blazing'",
        ],
    },
]


def fixtures_for(agent_name: str) -> list[dict]:
    return {
        "architect": ARCHITECT_FIXTURES,
        "readme_curator": README_CURATOR_FIXTURES,
    }.get(agent_name, [])
