"""
README curator. Runs after every milestone.

Why a dedicated agent: the README is the only thing recruiters read. Letting
the coder agent update it as a side-task means the README accumulates
chronological cruft over six commits. A specialist that owns README quality
end-to-end produces a coherent narrative as features come online, and a
final-polish pass on the last milestone rewrites it for portfolio
presentation.

The curator runs in two modes:
  - incremental (any non-final milestone): update README to reflect what
    just shipped, keeping the existing structure intact.
  - polish (final milestone only): full narrative rewrite, screenshot
    placeholders, demo instructions, attribution footer.

Tool access: Read, Write, Edit, Bash (for `ls -R`, `cat package.json`,
`git diff HEAD~1`). NOT given Glob/Grep across the whole drive — scoped to
the workspace cwd.
"""
from __future__ import annotations

from pathlib import Path

import claude_cli


INCREMENTAL_PROMPT = """You are the README CURATOR for an in-progress
portfolio project. The coder just finished M{seq} ({title}). Your job is
to update README.md so it accurately reflects what currently works AND
keeps the document interview-ready.

PROJECT TITLE: {project_title}
PITCH: {description}

THE MILESTONE THAT JUST SHIPPED:
M{seq}: {title}
{m_description}

CURRENT README + REPO STATE:
First read the existing README.md and `ls -R`-equivalent of the workspace
so you know what's actually there.

YOUR JOB:
1. If the README still reflects only earlier milestones, update it so the
   "Features" / "What works" section lists what M{seq} added.
2. If the architecture section is now stale, update it.
3. Keep all existing sections (Quickstart, Architecture, Roadmap, License).
4. Keep tone confident and dry. NO emoji. NO "exciting!" or "powerful!".
5. Preserve any `<!-- TODO -->` placeholders the user is meant to fill in.
6. DO NOT touch source code files. README.md only.

When done print on the LAST line a Conventional Commits message:
  COMMIT: docs: update readme for m{seq}
or, if you ALSO touched dependency or config files:
  COMMIT: docs(<scope>): update readme for m{seq}
"""


POLISH_PROMPT = """You are the README CURATOR doing the FINAL POLISH pass.
The project is feature-complete. Rewrite README.md so it reads like a
portfolio piece a hiring manager would actually open.

PROJECT TITLE: {project_title}
PITCH: {description}
FULL SPEC:
{spec}

REQUIRED STRUCTURE (in this order):

```
# {{project_title}}

> {{one-line pitch — exactly the description above}}

<!-- TODO: replace with a 5-10 second demo gif. Record with ScreenToGif on
     Windows or peek on macOS. Save to docs/demo.gif and update path here. -->
![demo](docs/demo.gif)

## What it is
1-2 short paragraphs. What it does, in plain English.

## Quickstart
```bash
git clone https://github.com/RitikPatill/{{slug}}.git
cd {{slug}}
# (project-specific install + run commands here, copy-pasteable)
```

## Usage
A short example. If it has an API, show one curl. If it has a UI, describe
the user flow in 3-5 lines. No screenshots in this section — just words.

## Architecture
A short ASCII or mermaid diagram showing the major components and data
flow. Stay below 15 lines.

## Project structure
A `tree`-style listing of the top-level directories with one-line each.

## Roadmap
3-5 bullets, each prefixed `- [ ]` (unchecked). Things this project
*could* do next.

## License
MIT — see LICENSE.

---

Built autonomously by [autodev](https://github.com/RitikPatill/autodev),
a multi-agent orchestrator I designed. Each commit in this repo was
authored by me; the implementation work was performed by Sonnet under
the orchestrator's control. Read the orchestrator's README to see how.
```

CONSTRAINTS:
- Read what's actually in the repo first (`ls -R`, README, package files)
  before writing. Do not invent commands that won't work.
- The Quickstart MUST work as written. If you're not sure, run it in
  your head: clone → cd → install → run.
- DO NOT touch source code files. README.md only.
- No emoji. No marketing language.

When done print on the LAST line a Conventional Commits message:
  COMMIT: docs: polish readme for portfolio presentation
"""


def curate(
    *,
    project: dict,
    milestone: dict,
    is_final: bool,
    workspace: Path,
) -> str:
    if is_final:
        prompt = POLISH_PROMPT.format(
            project_title=project["title"],
            description=project["description"],
            spec=project["spec"],
        )
        component = "readme_polish"
    else:
        title_slug = milestone["title"].lower().replace(" ", "-")[:30]
        prompt = INCREMENTAL_PROMPT.format(
            project_title=project["title"],
            description=project["description"],
            seq=milestone["seq"],
            title=milestone["title"],
            title_slug=title_slug,
            m_description=milestone["description"],
        )
        component = "readme_curator"

    return claude_cli.call_claude(
        prompt,
        cwd=workspace,
        component=component,
        allowed_tools=["Read", "Write", "Edit", "Bash"],
    )
