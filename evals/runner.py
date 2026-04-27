"""
Run an agent's prompt against a fixture and return the agent's text output.

This bypasses the agent's normal Python entry point and calls
claude_cli.call_claude directly with a prompt formatted from `prompt_text`
and the fixture inputs. That way we can swap baseline vs candidate prompts
without modifying the agent module on disk.

Currently fixtured agents: architect, readme_curator. Other agents would
require a synthetic workspace and richer setup; left as TODO.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import claude_cli


def run_agent_on_fixture(agent_name: str, prompt_template: str, fixture: dict) -> str:
    """
    Render prompt_template with fixture inputs and invoke claude_cli.
    Returns the model's text output.
    """
    if agent_name == "architect":
        return _run_architect(prompt_template, fixture)
    if agent_name == "readme_curator":
        return _run_readme_curator(prompt_template, fixture)
    raise ValueError(f"no eval runner for agent '{agent_name}'")


def _run_architect(prompt_template: str, fixture: dict) -> str:
    prompt = prompt_template.format(
        spec=fixture["spec"],
        all_milestones=fixture["all_milestones_str"],
        seq=fixture["milestone"]["seq"],
        title=fixture["milestone"]["title"],
        description=fixture["milestone"]["description"],
    )
    # Architect runs in an EMPTY workspace by design — its allowed_tools
    # are read-only and we want isolation between fixtures.
    with tempfile.TemporaryDirectory(prefix="autodev-eval-arch-") as td:
        return claude_cli.call_claude(
            prompt,
            cwd=Path(td),
            component=f"eval:architect:{fixture['id']}",
            allowed_tools=["Read", "Glob", "Grep"],
            timeout_s=600,
        )


def _run_readme_curator(prompt_template: str, fixture: dict) -> str:
    is_final = fixture["is_final"]
    project = fixture["project"]
    milestone = fixture["milestone"]

    if is_final:
        prompt = prompt_template.format(
            project_title=project["title"],
            description=project["description"],
            spec=project["spec"],
        )
    else:
        title_slug = milestone["title"].lower().replace(" ", "-")[:30]
        prompt = prompt_template.format(
            project_title=project["title"],
            description=project["description"],
            seq=milestone["seq"],
            title=milestone["title"],
            title_slug=title_slug,
            m_description=milestone["description"],
        )

    # README curator needs a workspace that already has a README to update.
    with tempfile.TemporaryDirectory(prefix="autodev-eval-readme-") as td:
        td_path = Path(td)
        (td_path / "README.md").write_text(fixture["preexisting_readme"], encoding="utf-8")
        return claude_cli.call_claude(
            prompt,
            cwd=td_path,
            component=f"eval:readme_curator:{fixture['id']}",
            allowed_tools=["Read", "Write", "Edit", "Bash"],
            timeout_s=600,
        )
