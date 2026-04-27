"""
Publisher. Owns everything related to GitHub and local git.

Per-milestone flow (M2 onward):
  1. Make sure local main is up-to-date.
  2. Create a feature branch (feat/m2-..., fix/..., docs/..., etc.).
  3. Caller (builder) runs the agent chain on that branch.
  4. Commit on the branch with a Conventional Commits message.
  5. Push the branch.
  6. Open a PR with a short, human-style body.
  7. Wait a randomized delay (handled by the orchestrator state machine).
  8. Squash-merge the PR, delete the branch.

Why this matters: every interviewer who looks at the GitHub graph forms an
impression in 5 seconds. A graph of straight-to-main commits with no PRs
screams "scripted". A graph of feature branches and squash-merged PRs with
Conventional Commit titles looks like real engineering. The actual content
of the commits is the same; the metadata is what reads as professional.

M1 (scaffold) stays direct-to-main because that's the realistic pattern
for an "initial commit" — most repos start that way.

Auth model: GitHub OAuth/PAT lives in .env. Token is embedded in the
git remote URL only (.git/config), never committed. Same token authorizes
the REST API for repo/PR creation.
"""
from __future__ import annotations

import random
import re
import subprocess
from pathlib import Path

import requests

import state
from config import GITHUB_TOKEN


GITHUB_API = "https://api.github.com"


class GitHubError(Exception):
    pass


# --- helpers --------------------------------------------------------------- #

def _gh_headers() -> dict[str, str]:
    if not GITHUB_TOKEN:
        raise GitHubError(
            "GITHUB_TOKEN is empty. Create a fine-grained PAT at "
            "https://github.com/settings/personal-access-tokens "
            "with Contents:write, Metadata:read, Administration:write, "
            "and put it in autodev/.env"
        )
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _git(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    """Run git in the workspace. Errors include stderr for debugging."""
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


# --- GitHub API ------------------------------------------------------------ #

_username_cache: str | None = None


def detect_username() -> str:
    global _username_cache
    if _username_cache:
        return _username_cache
    r = requests.get(f"{GITHUB_API}/user", headers=_gh_headers(), timeout=15)
    if r.status_code != 200:
        raise GitHubError(f"GET /user failed: {r.status_code} {r.text[:200]}")
    _username_cache = r.json()["login"]
    return _username_cache


def create_repo(slug: str, description: str, private: bool = False) -> str:
    user = detect_username()
    r = requests.get(f"{GITHUB_API}/repos/{user}/{slug}", headers=_gh_headers(), timeout=15)
    if r.status_code == 200:
        state.log("INFO", "publisher", f"repo {user}/{slug} already exists, reusing")
        return r.json()["clone_url"]
    payload = {
        "name": slug,
        "description": description[:350] if description else "",
        "private": private,
        "auto_init": False,
        "has_issues": True,
        "has_wiki": False,
        "has_projects": False,
    }
    r = requests.post(f"{GITHUB_API}/user/repos", headers=_gh_headers(),
                      json=payload, timeout=20)
    if r.status_code not in (200, 201):
        raise GitHubError(f"create repo failed: {r.status_code} {r.text[:300]}")
    state.log("INFO", "publisher", f"created repo {user}/{slug}")
    return r.json()["clone_url"]


def make_repo_private(slug: str) -> None:
    user = detect_username()
    r = requests.patch(
        f"{GITHUB_API}/repos/{user}/{slug}",
        headers=_gh_headers(),
        json={"private": True},
        timeout=15,
    )
    if r.status_code != 200:
        raise GitHubError(f"make private failed: {r.status_code} {r.text[:200]}")


def repo_url(slug: str) -> str:
    user = detect_username()
    return f"https://github.com/{user}/{slug}"


# --- SEO operations -------------------------------------------------------- #
# All purely first-party API calls on Ritik's own repos. Zero ToS / ban risk.

def set_repo_topics(slug: str, topics: list[str]) -> None:
    """
    Set the topic tags on a repo. GitHub topics power the topic landing
    pages (github.com/topics/<topic>) and improve in-platform search rank.

    Constraints from GitHub: max 20 topics, lowercase, alphanumeric +
    hyphens, ≤ 50 chars each. We sanitize defensively before sending.
    """
    user = detect_username()
    cleaned: list[str] = []
    for t in topics:
        t = t.strip().lower()
        # GitHub validation: lowercase letters, numbers, hyphens; can't
        # start/end with hyphen; max 50 chars.
        import re as _re
        t = _re.sub(r"[^a-z0-9\-]", "-", t).strip("-")[:50]
        if t and t not in cleaned:
            cleaned.append(t)
    cleaned = cleaned[:20]
    r = requests.put(
        f"{GITHUB_API}/repos/{user}/{slug}/topics",
        headers=_gh_headers(),
        json={"names": cleaned},
        timeout=15,
    )
    if r.status_code not in (200, 201):
        raise GitHubError(f"set topics failed: {r.status_code} {r.text[:300]}")
    state.log("INFO", "publisher", f"set topics on {slug}: {', '.join(cleaned)}")


def update_repo_meta(slug: str, description: str | None = None,
                     homepage: str | None = None) -> None:
    """Update repo description and/or homepage URL."""
    payload: dict[str, str] = {}
    if description is not None:
        payload["description"] = description[:350]
    if homepage is not None:
        payload["homepage"] = homepage
    if not payload:
        return
    user = detect_username()
    r = requests.patch(
        f"{GITHUB_API}/repos/{user}/{slug}",
        headers=_gh_headers(),
        json=payload,
        timeout=15,
    )
    if r.status_code != 200:
        raise GitHubError(f"update meta failed: {r.status_code} {r.text[:300]}")
    state.log("INFO", "publisher", f"updated meta on {slug}: {list(payload.keys())}")


def enable_github_pages(slug: str, branch: str = "main", path: str = "/") -> str | None:
    """
    Enable GitHub Pages for the repo, serving from `branch` and `path`.
    Returns the Pages URL if newly created, None if already enabled
    (treated as success — we just want it on).
    """
    user = detect_username()
    r = requests.post(
        f"{GITHUB_API}/repos/{user}/{slug}/pages",
        headers=_gh_headers(),
        json={"source": {"branch": branch, "path": path}},
        timeout=15,
    )
    if r.status_code in (201,):
        url = r.json().get("html_url") or f"https://{user}.github.io/{slug}/"
        state.log("INFO", "publisher", f"enabled pages on {slug}: {url}")
        return url
    if r.status_code == 409:
        state.log("INFO", "publisher", f"pages already enabled on {slug}")
        return f"https://{user}.github.io/{slug}/"
    # 422 = no content yet on the branch; fine to skip.
    if r.status_code == 422:
        state.log("INFO", "publisher", f"pages skipped on {slug} (no content yet)")
        return None
    state.log("WARN", "publisher", f"enable pages on {slug}: {r.status_code} {r.text[:200]}")
    return None


# --- PR REST API ----------------------------------------------------------- #

def open_pr(slug: str, title: str, body: str, head: str, base: str = "main") -> dict:
    user = detect_username()
    r = requests.post(
        f"{GITHUB_API}/repos/{user}/{slug}/pulls",
        headers=_gh_headers(),
        json={"title": title, "body": body, "head": head, "base": base},
        timeout=20,
    )
    if r.status_code not in (200, 201):
        raise GitHubError(f"open PR failed: {r.status_code} {r.text[:300]}")
    pr = r.json()
    state.log("INFO", "publisher", f"opened PR #{pr['number']} {head} -> {base}: {title}")
    return pr


def merge_pr(slug: str, pr_number: int, method: str = "squash") -> str:
    """
    Merge a PR. Returns the merge commit SHA. method ∈ {merge, squash, rebase}.

    Handles two real-world non-200 cases gracefully:
      - PR already merged (e.g. self-heal restart after a partial merge):
        return the existing merge SHA, don't error.
      - PR not mergeable (e.g. conflicts): raise so caller can mark failed.
    """
    user = detect_username()
    r = requests.put(
        f"{GITHUB_API}/repos/{user}/{slug}/pulls/{pr_number}/merge",
        headers=_gh_headers(),
        json={"merge_method": method},
        timeout=20,
    )
    if r.status_code == 200:
        sha = r.json().get("sha", "")
        state.log("INFO", "publisher", f"merged PR #{pr_number} ({method}) sha={sha[:8]}")
        return sha

    # 405 = "Method not allowed" — typical for "PR is not in a mergeable
    # state", which includes already-merged. Check the PR's actual state.
    if r.status_code in (405, 409, 422):
        info = requests.get(
            f"{GITHUB_API}/repos/{user}/{slug}/pulls/{pr_number}",
            headers=_gh_headers(), timeout=15,
        )
        if info.status_code == 200:
            data = info.json()
            if data.get("merged"):
                sha = data.get("merge_commit_sha", "")
                state.log("INFO", "publisher",
                          f"PR #{pr_number} already merged sha={sha[:8]} — treating as success")
                return sha
    raise GitHubError(f"merge PR #{pr_number} failed: {r.status_code} {r.text[:300]}")


def delete_branch(slug: str, branch: str) -> None:
    user = detect_username()
    r = requests.delete(
        f"{GITHUB_API}/repos/{user}/{slug}/git/refs/heads/{branch}",
        headers=_gh_headers(),
        timeout=15,
    )
    # 204 No Content on success; 422 if already gone (squash-merge auto-delete).
    if r.status_code not in (204, 422):
        state.log("WARN", "publisher", f"delete branch {branch} returned {r.status_code}")


# --- Local git ops --------------------------------------------------------- #

def _ensure_repo_initialized(workspace: Path, clone_url: str) -> None:
    if (workspace / ".git").exists():
        return
    _git(["init", "-b", "main"], cwd=workspace)
    user = detect_username()
    authed = clone_url.replace("https://", f"https://{user}:{GITHUB_TOKEN}@", 1)
    _git(["remote", "add", "origin", authed], cwd=workspace)


def commit_and_push_main(workspace: Path, message: str, clone_url: str) -> str:
    """
    Direct-to-main path. Used only for M1 (scaffold). After M1 we always
    branch + PR + merge.
    """
    _ensure_repo_initialized(workspace, clone_url)
    _git(["add", "-A"], cwd=workspace)
    diff_check = _git(["diff", "--cached", "--quiet"], cwd=workspace, check=False)
    if diff_check.returncode == 0:
        state.log("WARN", "publisher", "no staged changes, skipping commit")
        return ""
    cp = _git(["commit", "-m", message], cwd=workspace)
    if cp.returncode != 0:
        raise GitHubError(f"commit failed: {cp.stderr[:300]}")
    sha = _git(["rev-parse", "HEAD"], cwd=workspace).stdout.strip()
    push = _git(["push", "-u", "origin", "main"], cwd=workspace, check=False)
    if push.returncode != 0:
        raise GitHubError(f"push failed: {push.stderr[:400]}")
    state.log("INFO", "publisher", f"pushed main {sha[:8]} — {message}")
    return sha


def checkout_new_branch(workspace: Path, branch_name: str) -> None:
    """Sync main, then create + checkout a fresh branch from it."""
    _git(["checkout", "main"], cwd=workspace, check=False)
    _git(["pull", "--ff-only", "origin", "main"], cwd=workspace, check=False)
    _git(["checkout", "-b", branch_name], cwd=workspace)


def commit_and_push_branch(workspace: Path, branch: str, message: str) -> str:
    """Stage everything, commit, push the feature branch."""
    _git(["add", "-A"], cwd=workspace)
    diff_check = _git(["diff", "--cached", "--quiet"], cwd=workspace, check=False)
    if diff_check.returncode == 0:
        state.log("WARN", "publisher", f"no staged changes on {branch}, skipping commit")
        return ""
    cp = _git(["commit", "-m", message], cwd=workspace)
    if cp.returncode != 0:
        raise GitHubError(f"commit failed: {cp.stderr[:300]}")
    sha = _git(["rev-parse", "HEAD"], cwd=workspace).stdout.strip()
    push = _git(["push", "-u", "origin", branch], cwd=workspace, check=False)
    if push.returncode != 0:
        raise GitHubError(f"push branch failed: {push.stderr[:400]}")
    state.log("INFO", "publisher", f"pushed {branch} {sha[:8]} — {message}")
    return sha


def sync_main(workspace: Path) -> None:
    """After a PR merges on GitHub, pull the merge commit into local main."""
    _git(["checkout", "main"], cwd=workspace, check=False)
    _git(["pull", "--ff-only", "origin", "main"], cwd=workspace, check=False)


# --- Conventional Commits + branch naming -------------------------------- #

# Allowed types per https://www.conventionalcommits.org/ (subset we use).
_ALLOWED_TYPES = {"feat", "fix", "docs", "chore", "refactor", "test", "perf", "style"}
_CONVENTIONAL_RE = re.compile(
    r"^(feat|fix|docs|chore|refactor|test|perf|style)(\([\w\-./]+\))?:\s*(.+)$"
)


def normalize_commit_message(raw: str, milestone_title: str) -> str:
    """
    Ensure the message is in Conventional Commits form. If the agent gave us
    something already-conventional, keep it. If not, infer a type from the
    milestone title and prepend.

    Subject is lowercased and capped at 72 chars (GitHub truncates at 72 in
    most views; subject conventions cap at 50 but 72 is widely tolerated).
    """
    msg = (raw or "").strip().splitlines()[0] if raw else ""
    msg = msg.strip()
    if _CONVENTIONAL_RE.match(msg):
        return msg[:72]

    # Strip leading prefixes the agents sometimes produce (e.g. "M2: ...").
    msg = re.sub(r"^(M\d+:?\s*|COMMIT:?\s*)", "", msg, flags=re.IGNORECASE).strip()
    msg = msg.lower().rstrip(".") if msg else milestone_title.lower()

    # Heuristic type from milestone title's leading word(s). Substring
    # matching is too greedy — "add /health endpoint with test" should be
    # `feat:` (the test is incidental), not `test:`. Anchor on the start.
    title_lower = (milestone_title or "").lower().lstrip()
    if title_lower.startswith(("scaffold", "init", "set up", "setup")):
        ctype = "chore"
    elif title_lower.startswith(("polish", "readme", "docs", "document")):
        ctype = "docs"
    elif title_lower.startswith(("fix", "bug", "patch")):
        ctype = "fix"
    elif title_lower.startswith(("add tests", "test coverage", "improve test")):
        ctype = "test"
    elif title_lower.startswith(("refactor", "rewrite", "extract")):
        ctype = "refactor"
    else:
        ctype = "feat"

    return f"{ctype}: {msg}"[:72]


_BRANCH_TYPE_FROM_COMMIT = {
    "feat": "feat", "fix": "fix", "docs": "docs",
    "chore": "chore", "refactor": "refactor", "test": "test",
    "perf": "perf", "style": "chore",
}


def branch_name_for_milestone(commit_message: str, seq: int, milestone_title: str) -> str:
    m = _CONVENTIONAL_RE.match(commit_message)
    btype = _BRANCH_TYPE_FROM_COMMIT.get(m.group(1) if m else "feat", "feat")
    slug = re.sub(r"[^a-z0-9]+", "-", milestone_title.lower()).strip("-")
    slug = slug[:32].strip("-") or "milestone"
    return f"{btype}/m{seq}-{slug}"


# --- PR body generation ---------------------------------------------------- #

# Variation matters — if every PR body looks like the same template,
# pattern-detection scripts pick up on it. Mix terse and slightly fuller.
# All templates avoid bullets, emoji, and AI-tells.

_PR_BODY_TEMPLATES_TERSE = [
    "{title}.",
    "M{seq}: {title}.",
    "{title} - closes M{seq}.",
    "{title} for {project}.",
]

_PR_BODY_TEMPLATES_MED = [
    "{title}.\n\n{detail}",
    "{title}. {detail_inline}",
    "Adds {title_lower}. {detail_inline}",
    "{title}.\n\nPart of the {project} build.",
]


def generate_pr_body(milestone: dict, project: dict) -> str:
    """Pick a template at random — keeps the PR list from looking templated."""
    title = milestone["title"].strip().rstrip(".")
    title_lower = title[0].lower() + title[1:] if title else title
    detail_full = (milestone.get("description") or "").strip().rstrip(".")
    # First sentence-ish for inline use.
    detail_inline = re.split(r"(?<=[.!?])\s", detail_full)[0] if detail_full else ""
    if detail_inline.endswith("."):
        detail_inline = detail_inline[:-1]
    project_name = project.get("title", "the project").split(":")[0].strip()

    # 30% terse, 70% medium. Real humans write more often than less.
    pool = _PR_BODY_TEMPLATES_TERSE if random.random() < 0.30 else _PR_BODY_TEMPLATES_MED
    template = random.choice(pool)
    return template.format(
        title=title,
        title_lower=title_lower,
        seq=milestone["seq"],
        project=project_name,
        detail=detail_full[:300] + ("." if detail_full and not detail_full.endswith(".") else ""),
        detail_inline=(detail_inline + ".") if detail_inline else "",
    ).strip()
