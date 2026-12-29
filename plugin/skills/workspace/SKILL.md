---
name: workspace
description: "Work with the ~/Development layout and the `dev` CLI: clone, create, find and move repositories, worktrees, disk space, Docker, and a project's vendor AI tooling. Use when cloning, creating or locating a repository, when parallel work needs a worktree, and when branches pile up or the disk is full."
---

# devkit workspace

devkit's configuration and installation commands run for whoever calls them; changing them is a decision about the
developer's machine, so in guided mode ask first. Read `configuration` for strict settings and recovery; host trust,
login, and sudo remain separate from devkit.

## Layout

| What | Where | Command |
| --- | --- | --- |
| GitHub repo | `~/Development/<owner>/<repo>` (lowercase) | `dev clone <owner/repo>` |
| GitLab, Bitbucket, Azure DevOps, self-hosted | `~/Development/<host>/<group>/<…>/<repo>` | `dev clone <https-or-ssh-url>` |
| No remote yet | `~/Development/_local/<name>` | `dev new <name>` (`--github` creates it on GitHub) |
| Worktree | `~/Development/.worktrees/<project path>/<branch>` | `dev wt new <branch>` |
| Scratch | session scratchpad or `~/Development/.tmp/` | — |
| Map / notes / plans | `~/Development/.handoff/` | `dev sync` (automatic) |

Find a project: `dev go <query>` prints its path, and `dev go <query> <branch>` the path of its worktree for that
branch; `dev ls` lists all; `dev status` describes the current one.

Never make a sibling copy of a repository (`repo-pr12`, `repo-copy`, `repo-ci`) or clone outside this layout: a second
branch at once is a worktree. Moving or renaming a repository is `dev adopt`, with the developer.

## Parallel work with worktrees

Only when the user asks or two sessions must change the same repository at once:

```bash
dev wt new feat/short-topic          # from inside the repo; branches from origin/<default>
dev wt new fix/bug-123 --base origin/release-2.4
dev wt ls                            # this repo; --all for every repo
dev wt rm feat/short-topic           # refuses if there are uncommitted or unpushed changes
```

`dev wt new` copies `node_modules` copy-on-write when the lockfile matches (no reinstall), and copies the files
listed in `.worktreeinclude` (for example `.env`). Python: run `uv sync` in the new worktree.

A worktree lives as long as its branch. Once the branch is merged (by ancestry, by a merged PR, or by content), it
goes: `dev pr merge` deletes the branch with its clean worktree, `dev release` deletes the branches a release merged,
and the nightly `gc` job removes an idle, clean, merged worktree with its branch, a merged local branch that has not
moved for 24 hours, and a merged remote branch whose PR merged or that devkit backed up. `dev branch prune` lists
every branch here and on origin with its state, and `--apply` deletes the merged ones with their clean worktrees; the
current branch, a branch with an open PR, an embargoed branch, and a worktree with uncommitted changes or a live
session are kept. A branch deleted on origin cannot be restored from there: `--local` keeps the remote branches, and
`dev sync --scheduled` can delete merged branches on origin too. `dev free`, `dev wt ls`, and `dev branch clean` use the same merge test, so a
squash- or cherry-pick-merged branch counts as merged, not unpushed, and a `dev sync --offline` or `--no-push`
deletes nothing on origin. Remove the worktree of an abandoned branch with `dev wt rm <branch>`.

One worktree removal runs at a time: `dev free`, the cleanup (`dev gc --apply`, the nightly `gc`, the hourly sync),
`dev wt rm`, `dev branch prune`, `dev pr merge`, and `dev release` take the same lock. While another one holds it, a
command keeps the worktree, says why, and gives the command to run once the other one ends; run that, never
`git worktree remove` or `rm -rf`.

## Disk

`dev du` shows what fills the disk and a numbered plan; `dev free <n>` frees those items after it checks them again
(`dev gc` is its old name). `dev gc --apply` runs the unattended cleanup. Neither touches uncommitted or unpushed
work, live sessions, or main checkouts. The nightly `gc` job applies the safe cases automatically. On a full disk
they still work, and say what they could not save.

## Docker

`dev docker up` starts Colima (Docker CLI context and `DOCKER_HOST` are preconfigured, Testcontainers works);
`dev docker status`, `dev docker down`. Never prune volumes.

## Vendor AI tooling per project (run inside the project, only when the user wants it)

- **Laravel:** `composer require laravel/boost --dev && php artisan boost:install` (choose Claude Code and Codex).
- **Symfony:** `composer require --dev symfony/ai-mate && vendor/bin/mate init`.
- **FastAPI:** `uvx library-skills` (Codex) and `uvx library-skills --claude` (Claude)—version-matched skill.
- **Next.js 16+:** the `next-devtools` MCP server. Add it through the supported configuration path; it then runs in
  every project on this Mac: `dev ext add mcp next-devtools --command "npx -y next-devtools-mcp@<exact version>"
  --license <its license> --why "…"`. Never `claude mcp add` or `codex mcp add`: a server added that way skips the
  pin and license checks, and shows as drift.
- **New Angular app:** `ng new <name> --ai-config=claude-code,open-ai-codex`.
- **Large Java codebase:** in IntelliJ IDEA, go to Settings → AI → MCP Server → Auto-configure (Claude Code + Codex).

These write project files (AGENTS.md, .mcp.json, .codex/config.toml): show the user the diff before committing.
