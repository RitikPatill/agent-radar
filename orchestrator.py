"""
Main orchestrator loop. This is the heart of autodev.

Each "tick" (default every 10 minutes) the loop decides one thing:

  1. Is there an active project?
       NO  -> if we're under the weekly cap and have enough trends, plan one;
              else run the scout to gather more trends.
       YES -> is there a pending milestone?
                YES -> are we inside a "human commit window" AND under the
                       per-day commit cap AND past the min-gap?
                         YES -> build the milestone, commit, push.
                         NO  -> sleep till the next window.
                NO  -> mark project done, archive, and on next tick start a new one.

The whole loop is restart-safe. SQLite holds all state; on boot we just read
where we were and continue. No in-memory queues, no locks across runs.

The "human pace" is the strategic point of the whole project: we deliberately
do NOT push as fast as Claude can build, because that's the giveaway. We
build at most 1-4 commits/day in evening windows with random skips.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import builder
import claude_cli
import planner
import publisher
import scout
import state
from agents import marketing, seo
from config import (
    BASE_DIR,
    COMMITS_PER_DAY_MAX,
    COMMITS_PER_DAY_MIN,
    ENABLE_MARKETING,
    ENABLE_MARKETING_AUTO_TRIGGER,
    MAX_MILESTONE_ATTEMPTS,
    MAX_PROJECTS_PER_WEEK,
    MIN_COMMIT_GAP_SECONDS,
    ORCHESTRATOR_TICK_SECONDS,
    PR_MERGE_DELAY_MIN_SECONDS,
    PR_MERGE_DELAY_MAX_SECONDS,
    SKIP_DAY_PROBABILITY,
    WEEKDAY_COMMIT_HOURS,
    WEEKEND_COMMIT_HOURS,
)


# --- Pacing helpers -------------------------------------------------------- #

def _now_local() -> datetime:
    return datetime.now().astimezone()


def _is_commit_window(now: datetime | None = None) -> bool:
    now = now or _now_local()
    weekend = now.weekday() >= 5
    lo, hi = WEEKEND_COMMIT_HOURS if weekend else WEEKDAY_COMMIT_HOURS
    return lo <= now.hour < hi


def _is_skip_day() -> bool:
    """
    Random rest days. Seeded by date so a single day is consistently
    "rest" or "active" no matter how many ticks happen — otherwise we'd
    flip back and forth within the same day.
    """
    today = _now_local().date()
    rng = random.Random(today.isoformat())
    return rng.random() < SKIP_DAY_PROBABILITY


def _daily_commit_cap() -> int:
    """Number of commits allowed today. Stable across ticks via date-seeded RNG."""
    today = _now_local().date()
    rng = random.Random(f"{today.isoformat()}-cap")
    return rng.randint(COMMITS_PER_DAY_MIN, COMMITS_PER_DAY_MAX)


def _is_catchup_window(now: datetime | None = None) -> bool:
    """
    Wider window used ONLY when yesterday was a missed day. Lets a morning
    "catch-up" commit happen at 9am if the laptop was off all evening.
    """
    now = now or _now_local()
    return 8 <= now.hour < 23


def _yesterday_was_missed(project_id: int) -> bool:
    """
    Returns True if yesterday was supposed to be an active commit day
    (cap > 0, not random skip) but ZERO commits/merges happened for this
    project. That means the laptop was likely off; today gets one extra
    commit during a wider window so we don't lose the day silently.
    """
    yesterday = _now_local().date() - timedelta(days=1)
    cap = random.Random(f"{yesterday.isoformat()}-cap").randint(
        COMMITS_PER_DAY_MIN, COMMITS_PER_DAY_MAX,
    )
    skip = random.Random(yesterday.isoformat()).random() < SKIP_DAY_PROBABILITY
    if cap == 0 or skip:
        return False
    # Local-time bounds for yesterday, converted to UTC ISO for the SQL.
    local_tz = _now_local().tzinfo
    y_start = datetime.combine(yesterday, datetime.min.time(), tzinfo=local_tz).astimezone(timezone.utc)
    y_end = datetime.combine(yesterday + timedelta(days=1), datetime.min.time(),
                             tzinfo=local_tz).astimezone(timezone.utc)
    with state.connect() as con:
        row = con.execute(
            "SELECT COUNT(*) AS n FROM milestones WHERE project_id = ? AND ("
            "  (status = 'committed' AND committed_at BETWEEN ? AND ?) OR "
            "  (status = 'merged'    AND merged_at    BETWEEN ? AND ?)"
            ")",
            (project_id, y_start.isoformat(), y_end.isoformat(),
             y_start.isoformat(), y_end.isoformat()),
        ).fetchone()
    return row["n"] == 0


def _can_commit_now(project_id: int) -> tuple[bool, str]:
    """
    Returns (allowed, reason). Catch-up rules: if yesterday was a missed
    day (laptop off, scheduled commits never fired), today gets a wider
    window AND +1 to its daily cap, AND skip-day is overridden — so the
    user doesn't silently lose a day's worth of activity.
    """
    catchup = _yesterday_was_missed(project_id)
    in_window = _is_commit_window() or (catchup and _is_catchup_window())
    if not in_window:
        return False, "outside commit window" + (" (incl. catchup)" if catchup else "")
    if _is_skip_day() and not catchup:
        return False, "rest day (random)"
    n_today = state.commits_today(project_id)
    cap = _daily_commit_cap() + (1 if catchup else 0)
    if n_today >= cap:
        return False, f"daily cap reached ({n_today}/{cap})" + (" [catchup]" if catchup else "")
    last = state.last_committed_at(project_id)
    if last:
        gap = (datetime.now(timezone.utc) - last).total_seconds()
        if gap < MIN_COMMIT_GAP_SECONDS:
            return False, f"min-gap not elapsed ({int(gap)}s/{MIN_COMMIT_GAP_SECONDS}s)"
    return True, "" + ("catchup commit" if catchup else "")


def _under_weekly_cap() -> bool:
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    return state.projects_completed_since(week_ago) < MAX_PROJECTS_PER_WEEK


# --- One-tick logic -------------------------------------------------------- #

def _process_due_merges() -> int:
    """
    Find PRs whose scheduled merge time has arrived and merge them.
    Returns the count merged. Runs first in every tick — merges have already
    been "scheduled" and should fire as close to schedule as possible.
    """
    merged = 0
    due = state.milestones_awaiting_merge()
    for m in due:
        project = state.get_project(m["project_id"])
        slug = project["slug"]
        try:
            merge_sha = publisher.merge_pr(slug, m["pr_number"], method="squash")
            publisher.delete_branch(slug, m["branch_name"])
            workspace = Path(project["workspace_path"])
            publisher.sync_main(workspace)
        except Exception as e:
            state.log("ERROR", "orchestrator",
                      f"merge PR #{m['pr_number']} for M{m['seq']} failed: {e}")
            continue
        state.update_milestone(
            m["id"], status="merged",
            commit_sha=merge_sha or m["commit_sha"],
            merged_at=datetime.now(timezone.utc).isoformat(),
        )
        merged += 1
    return merged


def tick() -> None:
    # Phase 1 — settle anything already in flight.
    _process_due_merges()

    project = state.active_project()

    if not project:
        if not _under_weekly_cap():
            state.log("INFO", "orchestrator", "weekly project cap reached, idling")
            return
        if len(state.unused_trends(limit=5)) < 5:
            scout.run_scout()
        try:
            new_id = planner.plan_next_project()
        except claude_cli.RateLimited as e:
            state.log("WARN", "orchestrator", str(e))
            return
        if new_id:
            state.update_project(new_id, status="building")
        return

    project_id = project["id"]
    milestones = state.project_milestones(project_id)

    # If a PR is open and not yet merged, wait — don't pile on a second branch.
    # This mirrors how a real dev waits for one PR to land before opening
    # the next one for the same repo.
    if any(m["status"] == "pr_opened" for m in milestones):
        return

    milestone = state.next_pending_milestone(project_id)
    if not milestone:
        # All milestones merged or committed -> project done.
        state.update_project(
            project_id, status="done",
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
        state.log("INFO", "orchestrator", f"project #{project_id} '{project['title']}' DONE")
        # SEO first — sets topics + pages so the repo is discoverable
        # before we generate marketing copy that may reference the Pages URL.
        try:
            seo.configure_seo(project_id)
        except Exception as e:
            state.log("ERROR", "orchestrator", f"seo configure failed: {e}")
        # Marketing draftsman. Drafts saved to disk for manual posting;
        # never auto-posted to social platforms (ToS).
        if ENABLE_MARKETING and ENABLE_MARKETING_AUTO_TRIGGER:
            try:
                marketing.draft_for_project(project_id)
            except Exception as e:
                state.log("ERROR", "orchestrator",
                          f"marketing draft generation failed: {e}")
        return

    allowed, reason = _can_commit_now(project_id)
    if not allowed:
        state.log("INFO", "orchestrator", f"holding M{milestone['seq']} — {reason}")
        return

    # Phase 2 — build the next milestone via the agent chain.
    try:
        raw_msg = builder.build_milestone(project_id, milestone["id"])
    except claude_cli.RateLimited as e:
        state.log("WARN", "orchestrator", str(e))
        return
    except Exception as e:
        # Milestone build failed. Increment attempt counter; if we've burned
        # too many attempts, terminate this milestone permanently so the
        # project can move on. Otherwise leave it pending for retry.
        attempts = (milestone["attempt_count"] or 0) + 1
        if attempts >= MAX_MILESTONE_ATTEMPTS:
            new_status = "failed_terminal"
            state.log("ERROR", "orchestrator",
                      f"M{milestone['seq']} failed after {attempts} attempts — "
                      f"marking failed_terminal: {e}")
        else:
            new_status = "pending"
            state.log("WARN", "orchestrator",
                      f"M{milestone['seq']} build attempt {attempts} failed, will retry: {e}")
        state.update_milestone(
            milestone["id"], status=new_status,
            attempt_count=attempts,
            last_error=str(e)[:500],
        )
        return

    commit_msg = publisher.normalize_commit_message(raw_msg, milestone["title"])
    state.update_milestone(
        milestone["id"], status="built",
        built_at=datetime.now(timezone.utc).isoformat(),
        commit_message=commit_msg,
    )

    _publish_built_milestone(project, dict(milestone) | {"commit_message": commit_msg})


def _publish_built_milestone(project, milestone) -> None:
    """
    Publish a milestone that's already in 'built' status. Extracted from
    tick() so the startup self-heal can re-run it after a crash between
    build and publish.

    M1 goes direct-to-main (realistic "initial commit" pattern). M2+
    uses a feature branch + PR + scheduled merge.
    """
    project_id = project["id"]
    workspace = Path(project["workspace_path"])
    commit_msg = milestone.get("commit_message") or milestone["title"]
    try:
        clone_url = publisher.create_repo(project["slug"], project["description"])
        if milestone["seq"] == 1:
            sha = publisher.commit_and_push_main(workspace, commit_msg, clone_url)
            state.update_milestone(
                milestone["id"], status="committed",
                commit_sha=sha,
                committed_at=datetime.now(timezone.utc).isoformat(),
            )
        else:
            # If self-heal is replaying a milestone whose branch already
            # exists from a partial earlier run, reuse it instead of
            # erroring on the create.
            branch = milestone.get("branch_name") or publisher.branch_name_for_milestone(
                commit_msg, milestone["seq"], milestone["title"],
            )
            publisher.checkout_new_branch(workspace, branch)
            sha = publisher.commit_and_push_branch(workspace, branch, commit_msg)
            pr_title = commit_msg
            pr_body = publisher.generate_pr_body(dict(milestone), dict(project))
            pr = publisher.open_pr(project["slug"], pr_title, pr_body, head=branch)
            delay_s = random.randint(PR_MERGE_DELAY_MIN_SECONDS, PR_MERGE_DELAY_MAX_SECONDS)
            merge_at = datetime.now(timezone.utc) + timedelta(seconds=delay_s)
            state.update_milestone(
                milestone["id"], status="pr_opened",
                commit_sha=sha,
                committed_at=datetime.now(timezone.utc).isoformat(),
                branch_name=branch,
                pr_number=pr["number"],
                pr_url=pr["html_url"],
                pr_opened_at=datetime.now(timezone.utc).isoformat(),
                merge_scheduled_at=merge_at.isoformat(),
            )
            state.log("INFO", "orchestrator",
                      f"M{milestone['seq']} PR #{pr['number']} open — merge scheduled in "
                      f"{delay_s // 60} min")
    except Exception as e:
        state.log("ERROR", "orchestrator", f"publish failed: {e}\n{traceback.format_exc()}")
        return

    state.update_project(project_id, repo_url=publisher.repo_url(project["slug"]))


# --- Main loop ------------------------------------------------------------- #

def _self_heal_on_startup() -> None:
    """
    Find and resume any milestones that were interrupted between build and
    publish. We saved status='built' before publishing; if the orchestrator
    died between those steps, the workspace already has the code changes
    from the build but they were never committed/pushed. Replaying the
    publish step is idempotent (no-op if there's nothing to commit).
    """
    with state.connect() as con:
        built = list(con.execute(
            "SELECT m.*, p.slug, p.workspace_path, p.description, p.title, p.spec, p.id AS pid "
            "FROM milestones m JOIN projects p ON p.id = m.project_id "
            "WHERE m.status = 'built'"
        ))
    if not built:
        return
    state.log("INFO", "orchestrator", f"self-heal: {len(built)} interrupted milestone(s) to publish")
    for m in built:
        project = {
            "id": m["pid"], "slug": m["slug"], "title": m["title"],
            "description": m["description"], "spec": m["spec"],
            "workspace_path": m["workspace_path"],
        }
        try:
            _publish_built_milestone(project, dict(m))
        except Exception as e:
            state.log("ERROR", "orchestrator", f"self-heal failed on M{m['seq']}: {e}")


def run_forever() -> None:
    state.init_db()
    state.log("INFO", "orchestrator", f"autodev starting (pid={os.getpid()})")
    # Sanity check: token present, claude on PATH.
    if not _preflight_ok():
        sys.exit(1)

    # Resume any work interrupted by a crash / shutdown between build and
    # publish. Safe and idempotent — git commit on a clean workspace is a
    # no-op, and PR opening is gated by repo state.
    _self_heal_on_startup()

    while True:
        try:
            tick()
        except Exception:
            state.log("ERROR", "orchestrator", f"unhandled tick error:\n{traceback.format_exc()}")
        # Add jitter so we don't always hit external services on the same second.
        sleep_for = ORCHESTRATOR_TICK_SECONDS + random.randint(-30, 30)
        time.sleep(max(60, sleep_for))


def _preflight_ok() -> bool:
    from config import GITHUB_TOKEN, CLAUDE_BIN
    import shutil

    if not GITHUB_TOKEN or GITHUB_TOKEN.startswith("ghp_replace"):
        state.log("ERROR", "orchestrator",
                  "GITHUB_TOKEN missing/placeholder. Edit autodev/.env first.")
        return False
    if not shutil.which(CLAUDE_BIN):
        state.log("ERROR", "orchestrator",
                  f"`{CLAUDE_BIN}` not found on PATH. Install Claude Code CLI first.")
        return False
    try:
        user = publisher.detect_username()
        state.log("INFO", "orchestrator", f"authenticated as github.com/{user}")
    except Exception as e:
        state.log("ERROR", "orchestrator", f"GitHub auth failed: {e}")
        return False
    return True


# --- One-shot CLI ---------------------------------------------------------- #
# Note: agent-radar deliberately omits the daily meta-reviewer pass that
# autodev has. Opus quota stays free for the user's primary work.

def _run_seo(slug: str | None) -> None:
    """Apply SEO settings (topics, description, Pages) to a project's repo."""
    with state.connect() as con:
        if slug:
            row = con.execute("SELECT id FROM projects WHERE slug = ?", (slug,)).fetchone()
        else:
            row = con.execute(
                "SELECT id FROM projects WHERE status IN ('done', 'building') "
                "ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
    if not row:
        print("no project found")
        return
    cfg = seo.configure_seo(row["id"])
    print("applied SEO config:")
    print(f"  topics:      {', '.join(cfg['topics'])}")
    print(f"  description: {cfg['description']}")
    print(f"  homepage:    {cfg.get('homepage') or '(none)'}")
    print(f"  pages_url:   {cfg.get('pages_url') or '(disabled)'}")


def _run_marketing(slug: str | None) -> None:
    """One-off marketing draft generation. Useful for past projects or
    re-running after meta-reviewer tweaks the marketing prompts."""
    with state.connect() as con:
        if slug:
            row = con.execute("SELECT id FROM projects WHERE slug = ?", (slug,)).fetchone()
            if not row:
                print(f"no project with slug '{slug}'")
                return
            project_id = row["id"]
        else:
            row = con.execute(
                "SELECT id, slug FROM projects WHERE status = 'done' "
                "ORDER BY completed_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                print("no completed projects yet — pass --slug to draft for an in-progress one")
                return
            project_id = row["id"]
            slug = row["slug"]
    drafts_dir = marketing.draft_for_project(project_id)
    print(f"drafts ready: {drafts_dir}")


def _show_drafts(slug: str | None) -> None:
    drafts_root = BASE_DIR / "drafts"
    if not drafts_root.exists():
        print("no drafts yet — generate with: python orchestrator.py marketing")
        return
    if slug:
        target = drafts_root / slug
        if not target.exists():
            print(f"no drafts for '{slug}'")
            return
        for f in sorted(target.glob("*.md")):
            print(f"\n=== {f.name} ===\n")
            print(f.read_text(encoding="utf-8"))
    else:
        for proj in sorted(drafts_root.iterdir()):
            if proj.is_dir():
                files = sorted(p.name for p in proj.glob("*.md"))
                print(f"  {proj.name}/  [{', '.join(files)}]")
        print("\nshow one: python orchestrator.py drafts <slug>")


def main() -> None:
    parser = argparse.ArgumentParser(description="autodev — autonomous portfolio agent")
    parser.add_argument("command", nargs="?", default="run",
                        choices=["run", "tick", "scout", "plan",
                                 "seo", "marketing", "drafts",
                                 "preflight", "status", "health"],
                        help="run=loop forever, tick=one tick, scout=run scout once, "
                             "plan=plan one project, "
                             "seo=apply topics+pages+meta to a repo, "
                             "marketing=generate drafts, drafts=show drafts, "
                             "preflight=check setup, status=show DB, "
                             "health=full system check")
    parser.add_argument("--slug", help="optional project slug for marketing/drafts")
    parser.add_argument("slug_pos", nargs="?", help="positional alternative to --slug")
    args = parser.parse_args()

    slug = args.slug or args.slug_pos

    state.init_db()

    if args.command == "run":
        run_forever()
    elif args.command == "tick":
        tick()
    elif args.command == "scout":
        n = scout.run_scout()
        print(f"scouted {n} new trends")
    elif args.command == "plan":
        pid = planner.plan_next_project()
        print(f"planned project_id={pid}")
    elif args.command == "seo":
        _run_seo(slug)
    elif args.command == "marketing":
        _run_marketing(slug)
    elif args.command == "drafts":
        _show_drafts(slug)
    elif args.command == "preflight":
        ok = _preflight_ok()
        sys.exit(0 if ok else 1)
    elif args.command == "status":
        _print_status()
    elif args.command == "health":
        _print_health()


def _print_health() -> None:
    """One-screen view: is everything OK? Shows last tick, last commit,
    Task Scheduler state, any stuck milestones, catch-up posture."""
    import subprocess

    print("\n=== autodev health ===\n")

    # Last orchestrator tick
    with state.connect() as con:
        last_tick = con.execute(
            "SELECT ts, message FROM log WHERE component = 'orchestrator' "
            "AND (message LIKE 'autodev starting%' OR message LIKE 'holding%' "
            "  OR message LIKE 'M%') ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if last_tick:
        print(f"last tick:        {last_tick['ts'][:19].replace('T', ' ')}  {last_tick['message'][:80]}")
    else:
        print("last tick:        (none — orchestrator hasn't run yet)")

    # Active project + milestone state
    proj = state.active_project()
    print(f"active project:   {proj['title'] if proj else '(none)'}")
    if proj:
        ms = state.project_milestones(proj["id"])
        statuses = {s: sum(1 for m in ms if m["status"] == s)
                    for s in ("pending", "built", "committed", "pr_opened", "merged", "failed")}
        print(f"milestones:       {' | '.join(f'{k}:{v}' for k, v in statuses.items() if v)}")
        # Catch-up posture
        if _yesterday_was_missed(proj["id"]):
            print(f"catchup mode:     YES (yesterday had 0 commits but was scheduled)")
        else:
            print(f"catchup mode:     no (yesterday was either rest day, no-cap, or active)")
        # Pending PR merges
        with state.connect() as con:
            pr_open = list(con.execute(
                "SELECT seq, pr_number, merge_scheduled_at FROM milestones "
                "WHERE project_id = ? AND status = 'pr_opened'", (proj["id"],),
            ))
        for m in pr_open:
            print(f"  PR #{m['pr_number']:<4} M{m['seq']:<2} merge scheduled at {m['merge_scheduled_at'][:19].replace('T', ' ')}")

    # Last public-visible event
    if proj:
        last = state.last_committed_at(proj["id"])
        if last:
            from datetime import datetime as _dt, timezone as _tz
            ago = (_dt.now(_tz.utc) - last).total_seconds()
            mins = int(ago / 60)
            hrs = mins // 60
            label = f"{hrs}h{mins % 60}m ago" if hrs else f"{mins}m ago"
            print(f"last commit/merge: {last.isoformat()[:19].replace('T', ' ')}  ({label})")

    # Today pacing
    now = _now_local()
    weekend = now.weekday() >= 5
    win = WEEKEND_COMMIT_HOURS if weekend else WEEKDAY_COMMIT_HOURS
    print(f"today:            cap={_daily_commit_cap()}, skip_day={_is_skip_day()}, "
          f"window={win[0]:02d}:00-{win[1]:02d}:00, in_window={_is_commit_window()}")

    # Quota
    print(f"claude calls/5h:  {state.claude_calls_in_window(5)}")

    # Lifetime stats — useful for "is this thing actually shipping work"
    with state.connect() as con:
        n_done = con.execute(
            "SELECT COUNT(*) AS n FROM projects WHERE status = 'done'"
        ).fetchone()["n"]
        n_total = con.execute("SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
        n_merged = con.execute(
            "SELECT COUNT(*) AS n FROM milestones WHERE status = 'merged'"
        ).fetchone()["n"]
        n_committed = con.execute(
            "SELECT COUNT(*) AS n FROM milestones WHERE status = 'committed'"
        ).fetchone()["n"]
        n_terminal = con.execute(
            "SELECT COUNT(*) AS n FROM milestones WHERE status = 'failed_terminal'"
        ).fetchone()["n"]
    print(f"lifetime:         {n_done}/{n_total} projects done, "
          f"{n_committed + n_merged} milestones shipped, "
          f"{n_terminal} terminal failures")

    # Drafts ready for the user to post
    drafts_root = BASE_DIR / "drafts"
    drafts_ready = []
    if drafts_root.exists():
        for d in drafts_root.iterdir():
            if d.is_dir() and any(d.glob("*.md")):
                drafts_ready.append(d.name)
    if drafts_ready:
        print(f"drafts to post:   {len(drafts_ready)} ready  ({', '.join(drafts_ready[:3])}{'...' if len(drafts_ready) > 3 else ''})")
    else:
        print("drafts to post:   none yet")

    # agent-radar has no daily meta-reviewer (cost discipline). Skip.

    # Task Scheduler status
    try:
        out = subprocess.run(
            ["schtasks", "/Query", "/TN", "autodev", "/V", "/FO", "LIST"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
        )
        if out.returncode == 0:
            for line in out.stdout.splitlines():
                if line.startswith(("Status:", "Last Run Time:", "Last Result:", "Next Run Time:")):
                    print(f"task scheduler:   {line.strip()}")
        else:
            print(f"task scheduler:   NOT REGISTERED — run install_autostart.ps1")
    except Exception as e:
        print(f"task scheduler:   query failed: {e}")

    print()


def _print_status() -> None:
    proj = state.active_project()
    print(f"\nactive project: {proj['title'] if proj else '(none)'}")
    if proj:
        print(f"  status: {proj['status']}, slug: {proj['slug']}")
        for m in state.project_milestones(proj["id"]):
            sha = (m["commit_sha"] or "")[:8]
            print(f"   M{m['seq']:2d} [{m['status']:10s}] {sha:8s} {m['title']}")
    print(f"\nclaude calls in last 5h: {state.claude_calls_in_window(5)}")
    print(f"unused trends queued:    {len(state.unused_trends(limit=999))}")


if __name__ == "__main__":
    main()
