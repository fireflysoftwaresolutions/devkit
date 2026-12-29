# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Project discovery and inspection, the projects map and the per-project handoff notes."""
from __future__ import annotations

import calendar
import contextlib
import hashlib
import json
import os
import re
import socket
import stat as statmod
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import core, notes as notesmod
from .core import (DEV, HANDOFF, LOCAL, NOTES, RESERVED_TOP, STATE, WT_ROOT, ago, canonical_path, fmt_ts, git,
                   gitout, human_kb, is_active, is_under, note_path, project_identity, read_json, sh, tilde,
                   write_if_changed)

AUTO_START = "<!-- dev:auto:start -->"
AUTO_END = "<!-- dev:auto:end -->"
SKIP_DIRS = {"node_modules", ".git", "vendor", "dist", "build", "target", ".venv", "venv", ".next", "__pycache__"}

# --------------------------------------------------------------------------- discovery


def main_of(path: Path, reads=None):
    """Main checkout of the repo that contains `path` (works from linked worktrees). `reads`: the GitReads to ask."""
    common = (reads or GitReads()).out(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return None
    c = Path(common)
    return c.parent if c.name == ".git" else None


def _git_folders(folder: Path):
    """(its git folder, the repository's common git folder) of the checkout whose top is `folder`, from its .git
    alone (no git call): a folder is a main checkout's git folder; a linked worktree's .git file names its git
    folder, whose `commondir` names the main checkout's (a submodule's has none: it is its own). None when .git is
    neither or cannot be read."""
    g = folder / ".git"
    try:
        if g.is_dir():
            return g, g
        text = g.read_text(errors="replace")
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    gitdir = Path(text[len("gitdir:"):].strip())
    gitdir = gitdir if gitdir.is_absolute() else folder / gitdir
    if not gitdir.is_dir():
        return None
    try:
        common = (gitdir / "commondir").read_text(errors="replace").strip()
    except FileNotFoundError:
        return gitdir, gitdir
    except OSError:
        return None
    c = Path(common)
    return gitdir, Path(os.path.normpath(c if c.is_absolute() else gitdir / c))


def _main_from_files(folder: Path):
    """main_of for the top of a checkout, read from its .git files; git answers when they do not tell."""
    found = _git_folders(folder)
    if found and found[1].name == ".git" and found[1].is_dir():
        return found[1].parent
    return main_of(folder)


# --------------------------------------------------------------------------- cached git reads

READS_VERSION = 1
INSPECT_WORKERS = 8  # checkouts the map inspects at once, and as many repositories (git calls, PR lists)


def _git_configs() -> list:
    """The configuration files git reads besides the repository's own, as git's environment names them."""
    env = core.GIT_ENV
    home = Path(env.get("HOME") or Path.home())
    if env.get("GIT_CONFIG_GLOBAL"):
        files = [Path(env["GIT_CONFIG_GLOBAL"])]
    else:
        files = [home / ".gitconfig", Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "git" / "config"]
    if not env.get("GIT_CONFIG_NOSYSTEM"):
        files += [Path(env.get("GIT_CONFIG_SYSTEM") or "/etc/gitconfig"), Path("/opt/homebrew/etc/gitconfig"),
                  Path("/usr/local/etc/gitconfig")]
    return files


def _ref_state(common: Path) -> str:
    """A digest of everything the cached reads of a repository depend on, from the file system alone: the HEAD of
    every checkout, every ref (each loose ref file and folder, packed-refs, reftable), the repository's and git's
    other configuration files, shallow, grafts and alternates. Git replaces each of these files through a lock file
    and a rename, so any change gives the file a new inode or time and its folder a new time. The index and the
    working trees are left out: git status, which reads them, is never cached."""
    h = hashlib.sha256()

    def add(p):
        try:
            st = os.stat(p)
        except OSError:
            h.update(f"{p}\0-\n".encode())
            return
        if statmod.S_ISREG(st.st_mode) or statmod.S_ISDIR(st.st_mode):
            h.update(f"{p}\0{st.st_mtime_ns}\0{st.st_size}\0{st.st_ino}\n".encode())
        else:  # /dev/null as GIT_CONFIG_GLOBAL: a device whose times say nothing about configuration
            h.update(f"{p}\0special\n".encode())

    for name in ("HEAD", "packed-refs", "config", "config.worktree", "commondir", "shallow", "info/grafts",
                 "objects/info/alternates", "worktrees"):
        add(common / name)
    for top in ("refs", "reftable"):
        for dirpath, dirnames, filenames in os.walk(common / top):
            dirnames.sort()
            add(dirpath)
            for f in sorted(filenames):
                add(os.path.join(dirpath, f))
    try:
        linked = sorted(os.listdir(common / "worktrees"))
    except OSError:
        linked = []
    for w in linked:
        for name in ("HEAD", "gitdir", "locked", "config.worktree"):
            add(common / "worktrees" / w / name)
    for f in _git_configs():
        add(f)
    return h.hexdigest()


class GitReads:
    """The read-only git commands the projects map runs in one repository, answered from STATE/cache/git while what
    they depend on is unchanged (_ref_state), so a map of an unchanged repository runs only git status. Ask it only
    what depends on the repository's refs, HEADs, configuration and the objects they reach: never git status (a
    working tree changes without any of them) and never a command that writes. An answer with exit code 0 or 1 is
    kept (a ref that is not there is an answer too); a timeout or a git error is asked again next time.

    `main`: a checkout of the repository; None, or a folder whose .git cannot be read, runs every command (no
    cache). `fresh`: the old answers are not used, and the new ones are kept for the next map (a refresh). Safe
    across the threads of one map; save() stores what it used."""

    def __init__(self, main=None, fresh: bool = False):
        self._lock = threading.Lock()
        self.used, self.old, self.common, self.state, self.file, self.changed = {}, {}, None, "", None, False
        found = _git_folders(Path(main)) if main else None
        if not found:
            return
        self.common = found[1]
        self.state = _ref_state(self.common)
        self.file = _reads_file(self.common)
        old = None if fresh else read_json(self.file, None)
        if isinstance(old, dict) and old.get("version") == READS_VERSION and old.get("state") == self.state \
                and isinstance(old.get("reads"), dict):
            self.old = old["reads"]

    @staticmethod
    def _key(path, parts) -> str:
        return hashlib.sha256(json.dumps([str(path), list(parts)], sort_keys=True).encode()).hexdigest()

    def _hit(self, k):
        hit = self.used.get(k)
        if hit is None:
            hit = self.old.get(k)
            if hit is not None:
                with self._lock:
                    self.used[k] = hit
        return hit

    def _keep(self, k, entry):
        with self._lock:
            self.used[k] = entry
            self.changed = True

    def git(self, path, *args, timeout=30, input=None) -> tuple:
        """(rc, out, err) of `git -C <path> <args>`, with `input` on its standard input; err is empty for a kept
        answer."""
        if self.common is None:
            return core.sh(["git", "-C", str(path), *args], timeout=timeout, input=input)
        k = self._key(path, ["git", *args, input])
        hit = self._hit(k)
        if isinstance(hit, list) and len(hit) == 2:
            return hit[0], hit[1], ""
        rc, out, err = core.sh(["git", "-C", str(path), *args], timeout=timeout, input=input)
        if rc in (0, 1):
            self._keep(k, [rc, out])
        return rc, out, err

    def out(self, path, *args, timeout=30, input=None) -> str:
        """What the command printed, or "" when it failed (core.gitout)."""
        rc, out, _ = self.git(path, *args, timeout=timeout, input=input)
        return out if rc == 0 else ""

    def value(self, path, parts, compute):
        """compute(), a JSON value made of git reads of `path` alone (tuples come back as lists), kept under `parts`,
        which must name everything it reads besides the repository's refs; None is never kept."""
        if self.common is None:
            return compute()
        k = self._key(path, ["value", *parts])
        hit = self._hit(k)
        if isinstance(hit, dict) and "value" in hit:
            return hit["value"]
        got = compute()
        if got is not None:
            self._keep(k, {"value": got})
        return got

    def save(self) -> None:
        """Keep the answers this map used, and only those (a branch or a worktree that went away drops out), unless
        the repository changed while it read them: one of them may then describe the change and the others not."""
        if self.common is None or (not self.changed and self.used.keys() == self.old.keys()):
            return
        if _ref_state(self.common) != self.state:
            return
        text = json.dumps({"version": READS_VERSION, "repository": str(self.common), "state": self.state,
                           "reads": self.used})
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            core.replace_text(self.file, text)
        except OSError:
            pass  # the next map reads git again


def _reads_file(common: Path) -> Path:
    """Where GitReads keeps the answers of the repository whose common git folder is `common`."""
    return STATE / "cache" / "git" / (hashlib.sha256(str(common).encode()).hexdigest()[:24] + ".json")


READS_KEEP_S = 86400  # a file of answers no map of this Mac names is removed once it is this old (seconds)


def _prune_reads(mains) -> None:
    """Remove the kept answers of repositories that are no longer on this Mac (a clone removed or moved), and a
    write that never finished, once they are a day old: the folder then holds one file per repository mapped."""
    keep = {_reads_file(f[1]) for f in (_git_folders(Path(m)) for m in mains) if f}
    folder = STATE / "cache" / "git"
    try:
        old = [f for f in folder.iterdir() if f not in keep and time.time() - f.stat().st_mtime > READS_KEEP_S]
    except OSError:
        return
    for f in old:
        with contextlib.suppress(OSError):
            f.unlink()


def in_parallel(fn, items, pool=None) -> list:
    """[fn(x) for x in items], run on `pool` (a ThreadPoolExecutor), else on a pool of their own when there are
    several, in their order; the first exception is raised."""
    items = list(items)
    if len(items) < 2:
        return [fn(x) for x in items]
    if pool is not None:
        return list(pool.map(fn, items))
    with ThreadPoolExecutor(max_workers=min(INSPECT_WORKERS, len(items))) as own:
        return list(own.map(fn, items))


def _walk_repos(root: Path, depth: int):
    """("main" | "linked", path) of each repository root below a host folder (any nesting depth up to `depth`), not
    descending into repos."""
    try:
        entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
    except OSError:
        return
    for e in entries:
        if not e.is_dir(follow_symlinks=False) or e.name.startswith(".") or e.name in SKIP_DIRS:
            continue
        p = Path(e.path)
        g = p / ".git"
        if g.is_dir():
            yield "main", p
        elif g.is_file():
            yield "linked", p
        elif depth > 1:
            yield from _walk_repos(p, depth - 1)


def _layout():
    """(kind, folder) of each folder of the dev root's layout, managed worktrees included, in discover()'s order, from
    the file system alone (no git call): "main" (its .git is a folder: a main checkout), "linked" (its .git is a file:
    a linked worktree, whose main checkout git names), "plain" (a folder of _local without git) and "layout" (a folder
    where a repository belongs that is none)."""
    if not DEV.exists():
        return
    for top in sorted(DEV.iterdir(), key=lambda p: p.name.lower()):
        if not top.is_dir() or top.name.startswith(".") or top.name in RESERVED_TOP:
            continue
        g = top / ".git"
        if g.exists():
            yield ("main" if g.is_dir() else "linked"), top
            continue  # reported once, with the exact `dev adopt` fix, by build()
        if "." in top.name:  # host folder: gitlab.com/<group>/<subgroup>/<repo>, bitbucket.org/<ws>/<repo>, …
            yield from _walk_repos(top, 6)
            continue
        for sub in sorted(top.iterdir(), key=lambda p: p.name.lower()):
            if not sub.is_dir() or sub.name.startswith("."):
                continue
            sg = sub / ".git"
            yield ("main" if sg.is_dir() else "linked" if sg.is_file() else "layout"), sub
    if LOCAL.exists():
        for sub in sorted(LOCAL.iterdir(), key=lambda p: p.name.lower()):
            if not sub.is_dir() or sub.name.startswith("."):
                continue
            if (sub / ".git").is_dir():
                yield "main", sub
            elif not (sub / ".git").exists():
                yield "plain", sub
    if WT_ROOT.exists():  # managed worktrees, whose main checkout may live outside DEV
        for dirpath, dirnames, _ in os.walk(WT_ROOT):
            if os.path.isfile(os.path.join(dirpath, ".git")):
                yield "linked", Path(dirpath)
                dirnames[:] = []
            elif dirpath.count(os.sep) - str(WT_ROOT).count(os.sep) > 6:
                dirnames[:] = []


def discover():
    """-> (main checkouts, plain non-git projects in _local, layout issues)."""
    mains, plain, issues = [], [], []
    seen = set()

    def add_main(p: Path):
        rp = core.real(p)
        if rp not in seen:
            seen.add(rp)
            mains.append(Path(rp))

    for kind, p in _layout():
        if kind == "main":
            add_main(p)
        elif kind == "linked":
            m = _main_from_files(p)
            if m:
                add_main(m)
        elif kind == "plain":
            plain.append(p)
        else:
            issues.append(("layout", f"{tilde(p)} is not a git repo (non-repo projects go in {tilde(LOCAL)})"))
    return mains, plain, issues


# --------------------------------------------------------------------------- inspection


def parse_status(out: str) -> dict:
    """The branch, its upstream, how far it is from it and the working tree's counts, from `git status
    --porcelain=v1 -b` or `--porcelain=v2 --branch` (whose lines start with "# branch.")."""
    lines = out.splitlines()
    info = {"branch": None, "upstream": None, "ahead": 0, "behind": 0, "upstream_gone": False,
            "modified": 0, "untracked": 0}
    if any(ln.startswith("# branch.") for ln in lines):
        tracked = False
        for ln in lines:
            key, _, val = ln.partition(" ") if not ln.startswith("# ") else ln[2:].partition(" ")
            if ln.startswith("# branch.head "):
                info["branch"] = None if val == "(detached)" else val
            elif ln.startswith("# branch.upstream "):
                info["upstream"] = val
            elif ln.startswith("# branch.ab "):  # left out when the upstream is gone
                tracked = True
                ahead, _, behind = val.partition(" ")
                info["ahead"], info["behind"] = int(ahead.lstrip("+") or 0), int(behind.lstrip("-") or 0)
            elif key == "?":
                info["untracked"] += 1
            elif key in ("1", "2", "u"):
                info["modified"] += 1
        info["upstream_gone"] = bool(info["upstream"]) and not tracked
        return info
    if lines and lines[0].startswith("## "):
        h = lines[0][3:]
        for prefix in ("No commits yet on ", "Initial commit on "):
            if h.startswith(prefix):
                h = h[len(prefix):]
        bracket = ""
        if h.endswith("]") and " [" in h:
            h, bracket = h.rsplit(" [", 1)
            bracket = bracket[:-1]
        branch, upstream = (h.split("...", 1) + [None])[:2] if "..." in h else (h, None)
        if branch.startswith("HEAD (no branch)"):
            branch = None
        info.update(branch=branch, upstream=upstream)
        for part in bracket.split(", "):
            if part.startswith("ahead "):
                info["ahead"] = int(part[6:])
            elif part.startswith("behind "):
                info["behind"] = int(part[7:])
            elif part == "gone":
                info["upstream_gone"] = True
    for ln in lines[1:]:
        if ln.startswith("??"):
            info["untracked"] += 1
        elif ln.strip():
            info["modified"] += 1
    return info


def default_branch(main: Path, reads=None) -> str:
    g = reads or GitReads()
    ref = g.out(main, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if ref.startswith("origin/"):
        return ref[len("origin/"):]
    for b in ("main", "master", "develop"):
        if g.git(main, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{b}")[0] == 0:
            return b
    return g.out(main, "branch", "--show-current") or "main"


def last_activity(path: Path, gitdir: str, commit_ts: int) -> int:
    ts = [commit_ts or 0]
    for f in ("index", "HEAD", "logs/HEAD", "FETCH_HEAD"):
        try:
            ts.append(int(os.stat(os.path.join(gitdir, f)).st_mtime))
        except OSError:
            pass
    tdir = core.CLAUDE_HOME / "projects" / core.claude_slug(path)
    try:
        for e in os.scandir(tdir):
            if e.name.endswith(".jsonl"):
                ts.append(int(e.stat().st_mtime))
    except OSError:
        pass
    return max(ts)


def inspect_checkout(path: Path, default: str, has_remotes: bool, reads=None) -> dict:
    """One checkout's branch, upstream, working-tree counts (git status, read every time), HEAD, commits on no
    remote and ahead of origin's default branch, last commit and last activity. `reads`: the repository's GitReads,
    which keeps every answer but the status."""
    rc, out, _ = git(path, "status", "--porcelain=v2", "--branch")
    if rc != 0:
        return {"path": str(path), "error": "git status failed"}
    g = reads or GitReads()
    st = parse_status(out)
    st["path"] = str(path)
    found = _git_folders(Path(path))
    gitdir = str(found[0]) if found else g.out(path, "rev-parse", "--absolute-git-dir")
    ts, head, subject = (g.out(path, "log", "-1", "--format=%ct%x1f%h%x1f%s").split("\x1f", 2) + ["", ""])[:3]
    st["head"] = head
    st["unpushed"] = int(g.out(path, "rev-list", "--count", "HEAD", "--not", "--remotes") or 0) if has_remotes else 0
    st["ahead_default"] = int(g.out(path, "rev-list", "--count", f"origin/{default}..HEAD") or 0) if has_remotes else 0
    st["last_commit_ts"] = int(ts) if ts.isdigit() else 0
    st["last_commit"] = subject
    st["last_activity"] = last_activity(path, gitdir, st["last_commit_ts"]) if gitdir else st["last_commit_ts"]
    return st


def list_worktrees(main: Path, reads=None) -> list:
    out = (reads or GitReads()).out(main, "worktree", "list", "--porcelain")
    wts, cur = [], {}
    for ln in out.splitlines() + [""]:
        if not ln.strip():
            if cur:
                wts.append(cur)
            cur = {}
            continue
        key, _, val = ln.partition(" ")
        if key == "worktree":
            cur["path"] = val
        elif key == "branch":
            cur["branch"] = val.replace("refs/heads/", "", 1)
        elif key in ("locked", "prunable", "bare", "detached"):
            cur[key] = val or True
        elif key == "HEAD":
            cur["head"] = val[:8]
    return wts


def classify_location(p: Path, main: Path) -> str:
    if is_under(p, main / ".claude" / "worktrees"):
        return "claude"
    if is_under(p, WT_ROOT):
        return "canonical"
    if is_under(p, core.CODEX_HOME / "worktrees"):
        return "codex"
    if core.is_temp(p):
        return "temp"
    return "stray"


def _pkg_deps(pkg: Path) -> dict:
    d = read_json(pkg, {}) or {}
    deps = {}
    for k in ("dependencies", "devDependencies", "peerDependencies"):
        deps.update(d.get(k) or {})
    return deps


def detect_stack(root: Path) -> list:
    found = []

    def scan(d: Path):
        f = lambda n: (d / n).exists()  # noqa: E731
        if f("pom.xml"):
            found.append("java/maven")
        if f("build.gradle") or f("build.gradle.kts"):
            found.append("java/gradle")
        for manifest in ("pom.xml", "build.gradle", "build.gradle.kts"):
            try:
                with (d / manifest).open("rb") as stream:
                    spring = b"org.springframework" in stream.read(262144)
            except OSError:
                continue
            if spring:
                found.append("spring")
                break
        if f("pyproject.toml") or f("requirements.txt") or f("setup.py"):
            found.append("python")
        if f("composer.json"):
            found.append("laravel" if f("artisan") else "symfony" if f("symfony.lock") else "php")
        if f("package.json"):
            deps = _pkg_deps(d / "package.json")
            if f("angular.json") or "@angular/core" in deps:
                found.append("angular")
            if "next" in deps:
                found.append("nextjs")
            elif "react" in deps:
                found.append("react")
            if "@nestjs/core" in deps:
                found.append("nestjs")
            found.append("typescript" if (f("tsconfig.json") or "typescript" in deps) else "node")
        if f("Cargo.toml"):
            found.append("rust")
        if f("go.mod"):
            found.append("go")
        if f("Dockerfile") or f("docker-compose.yml") or f("compose.yaml") or f("compose.yml"):
            found.append("docker")

    scan(root)
    try:
        for sub in sorted(os.scandir(root), key=lambda e: e.name):
            if sub.is_dir() and not sub.name.startswith(".") and sub.name not in SKIP_DIRS:
                scan(Path(sub.path))
    except OSError:
        pass
    return sorted(set(found), key=found.index)


def detect_commands(root: Path) -> list:
    """Short hints the agent would otherwise spend turns discovering."""
    hints = []
    pkg = root / "package.json"
    if pkg.exists():
        pm = ("pnpm" if (root / "pnpm-lock.yaml").exists() else "yarn" if (root / "yarn.lock").exists()
              else "bun" if (root / "bun.lockb").exists() or (root / "bun.lock").exists() else "npm")
        scripts = list(((read_json(pkg, {}) or {}).get("scripts") or {}).keys())
        keep = [s for s in scripts if s in ("dev", "start", "build", "test", "lint", "typecheck", "check",
                                             "format", "e2e", "test:unit", "test:e2e", "verify")]
        hints.append(f"{pm} run <{'|'.join(keep[:8])}>" if keep else f"{pm} (no standard scripts)")
    if (root / "mvnw").exists():
        hints.append("./mvnw verify")
    elif (root / "pom.xml").exists():
        hints.append("mvn verify")
    if (root / "gradlew").exists():
        hints.append("./gradlew build")
    elif (root / "build.gradle").exists() or (root / "build.gradle.kts").exists():
        hints.append("gradle build")
    if (root / "uv.lock").exists():
        hints.append("uv sync · uv run pytest")
    elif (root / "poetry.lock").exists():
        hints.append("poetry install · poetry run pytest")
    elif (root / "pyproject.toml").exists():
        hints.append("uv venv && uv pip install -e . · pytest")
    if (root / "composer.json").exists():
        scripts = list(((read_json(root / "composer.json", {}) or {}).get("scripts") or {}).keys())
        hints.append("composer install" + (f" · composer <{'|'.join(scripts[:6])}>" if scripts else ""))
        if (root / "artisan").exists():
            hints.append("php artisan test")
    if (root / "Makefile").exists():
        try:
            targets = re.findall(r"^([A-Za-z][\w.-]*):(?!=)", (root / "Makefile").read_text(errors="ignore"), re.M)
            if targets:
                hints.append(f"make <{'|'.join(dict.fromkeys(targets[:8]))}>")
        except OSError:
            pass
    return hints


# --------------------------------------------------------------------------- GitHub PRs


PRS_WAIT = 10.0  # seconds a refresh waits for the PR cache's lock; then it leaves the cache to the process holding it
PRS_KEEP_DAYS = 90  # a merged PR that fell out of the newest 200 stays this long, or while its branch is here


def _local_heads(slug: str, repo=None) -> set:
    """The local branch names of this Mac's clones of `slug`: `repo`'s, or else those of every checkout the projects
    map gives that GitHub name. A checkout that cannot be read adds none."""
    if repo:
        tops = [Path(repo)]
    else:
        reg = core.read_registry({})
        reg = reg if isinstance(reg, dict) else {}
        tops = [Path(p["path"]) for p in (reg.get("projects") or []) if isinstance(p, dict)
                and p.get("github") == slug and isinstance(p.get("path"), str) and Path(p["path"]).is_dir()]
    heads = set()
    for top in tops:
        rc, out, _ = git(top, "for-each-ref", "--format=%(refname)", "refs/heads", timeout=15)
        if rc == 0:
            heads |= {r[len("refs/heads/"):] for r in out.splitlines() if r.startswith("refs/heads/")}
    return heads


def _updated(p: dict) -> float:
    try:
        return float(calendar.timegm(time.strptime(str(p.get("updatedAt") or ""), "%Y-%m-%dT%H:%M:%SZ")))
    except ValueError:
        return 0.0


_GH_AT_ONCE = threading.BoundedSemaphore(INSPECT_WORKERS)  # GitHub's questions of this process that run at once


def _gh_prs(slug: str, state: str, limit: int, fields: str, timeout: int) -> tuple:
    with _GH_AT_ONCE:
        return sh(["gh", "pr", "list", "-R", slug, "--state", state, "--limit", str(limit), "--json", fields],
                  timeout=timeout)


def prs(slug: str, refresh=False, max_age=900, repo=None):
    """Recent PRs of `owner/repo` (cached). None when gh is unavailable. Each has what the merge test's pull-request
    leg reads (headRefOid, isCrossRepository, mergeCommit: branches.pr_merge), so the branch map, `dev free` and the
    backup tell a squash-merged branch from the cache alone. `repo`: the checkout whose branches keep a merged PR
    that gh no longer lists (_local_heads); the projects map's clones of `slug` when None."""
    f = STATE / "prs" / (slug.replace("/", "__") + ".json")
    if not refresh and f.exists() and time.time() - f.stat().st_mtime < max_age:
        return read_json(f)
    # two questions, asked at once: every pull request, and the open ones with their CI checks, review state and author
    with ThreadPoolExecutor(max_workers=1) as second:
        details = second.submit(_gh_prs, slug, "open", 50,
                                "number,statusCheckRollup,reviewDecision,author,mergeable,additions,deletions", 45)
        rc, out, _ = _gh_prs(slug, "all", 200, "number,state,headRefName,title,url,updatedAt,isDraft,headRefOid,"
                                               "isCrossRepository,mergeCommit", 30)
        rc2, out2, _ = details.result()
    if rc == 0:
        if rc2 == 0:
            extra = {p["number"]: p for p in json.loads(out2 or "[]")}
            merged = json.loads(out or "[]")
            for p in merged:
                e = extra.get(p["number"])
                if e:
                    p["checks"] = _checks(e.get("statusCheckRollup") or [])
                    p["review"] = e.get("reviewDecision") or ""
                    p["author"] = (e.get("author") or {}).get("login", "")
                    p["mergeable"] = e.get("mergeable") or ""
                    p["size"] = (e.get("additions") or 0) + (e.get("deletions") or 0)
            out = json.dumps(merged)
    if rc != 0:
        return read_json(f) if f.exists() else None
    rows = json.loads(out or "[]")
    # gh lists the newest 200: a merged PR that falls out of them stays while its branch is on this Mac, or for
    # PRS_KEEP_DAYS since GitHub last updated it, so its squash-merged branch still reads as merged (the branch map,
    # `dev free`, the backup) instead of unpushed. The read of the old cache and the write hold the cache's lock, so
    # two refreshes never drop what the other kept.
    listed = {p.get("number") for p in rows if isinstance(p, dict)}
    cut = time.time() - PRS_KEEP_DAYS * 86400
    with core.file_lock(f, PRS_WAIT) as got:
        old = read_json(f, []) if f.exists() else []
        dropped = [p for p in (old if isinstance(old, list) else [])
                   if isinstance(p, dict) and p.get("state") == "MERGED" and p.get("number") not in listed]
        heads = _local_heads(slug, repo) if any(_updated(p) <= cut for p in dropped) else set()
        rows += [p for p in dropped if _updated(p) > cut or p.get("headRefName") in heads]
        if got:
            f.parent.mkdir(parents=True, exist_ok=True)
            core.replace_text(f, json.dumps(rows))  # whole: another process never reads a half-written cache as none
    return rows


def _checks(rollup: list) -> str:
    """GitHub statusCheckRollup -> passing | failing | pending | none. A rollup whose every check was skipped is
    none: a draft's run skips the jobs with the draft gate, and the real run starts with `dev pr ready`."""
    if not rollup:
        return "none"
    states = []
    for c in rollup:
        st = (c.get("conclusion") or c.get("state") or c.get("status") or "").upper()
        states.append(st)
    if any(x in ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE") for x in states):
        return "failing"
    if any(x in ("PENDING", "QUEUED", "IN_PROGRESS", "EXPECTED", "WAITING", "REQUESTED", "") for x in states):
        return "pending"
    if all(x == "SKIPPED" for x in states):
        return "none"
    return "passing"


def live_sessions(max_age_s: int = 6 * 3600) -> list:
    """Agent sessions devkit is tracking now: agent, project, branch, started, latest [Firefly> DevKit] status line."""
    out = []
    d = STATE / "sessions"
    if not d.exists():
        return out
    now = time.time()
    for f in d.glob("*.json"):
        try:
            age = now - f.stat().st_mtime
            if age > max_age_s:
                continue
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        run, r_ = None, None
        try:
            from . import progress
            r_ = progress.load_run(s.get("agent") or "", s.get("session") or "")
            run = progress.brief(r_) if r_ else None
        except Exception:
            pass
        top = s.get("top") or ""
        if not top and r_ and r_.get("project"):  # a session started outside a repo that works in one
            top = str(core.DEV / r_["project"]) if (core.DEV / r_["project"]).exists() else ""
        if not top or core.is_temp(top):
            continue
        main = main_of(Path(top)) or Path(top)
        pid = core.project_identity(main, gitout(main, "config", "--get", "remote.origin.url"))[0]
        out.append({"agent": s.get("agent"), "project": pid, "branch": gitout(top, "branch", "--show-current")
                    or s.get("branch"), "started": int(s.get("started") or 0), "last_seen": int(f.stat().st_mtime),
                    "status": s.get("status", ""), "path": top, "active": _session_live(s, top),
                    "session": s.get("session"), "progress": run, "subagents": len(s.get("subagents") or {}),
                    "turn_started": int(s.get("turn_started") or 0)})
    return sorted(out, key=lambda x: -x["last_seen"])


def _pid_runs(pid) -> bool:
    try:
        pid = int(pid)
        if pid <= 0:
            return False
        os.kill(pid, 0)
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _session_live(s: dict, top: str) -> bool:
    """A session is live while the agent process SessionStart recorded for it runs, wherever its working folder is
    (the main session often runs from the home folder); without a recorded process, while a process works inside the
    repository."""
    if s.get("pid"):
        return _pid_runs(s["pid"])
    return is_active(top)


# --------------------------------------------------------------------------- who is working (one rule everywhere)

WORKING_S = 30 * 60  # a run is working while the run or one of its lanes reported in the last 30 minutes


def last_report(run: dict) -> float:
    """The newest sign of life of a run: an update, a lane's update, start or end, a step's start or end."""
    ts = [run.get("started") or 0]
    ts += [u.get("ts") or 0 for u in run.get("updates") or []]
    for lane in (run.get("agents") or {}).values():
        ts += [lane.get("started") or 0, lane.get("finished") or 0]
        ts += [u.get("ts") or 0 for u in lane.get("updates") or []]
    for st in run.get("plan") or []:
        if isinstance(st, dict):
            ts += [st.get("started") or 0, st.get("finished") or 0]
    return float(max(ts))


def run_working(run: dict, now: float = None) -> bool:
    """The rule `dev status`, the prompt and the dashboard share (Hamann's change 1)."""
    now = now or time.time()
    return bool(run) and run.get("state") == "running" and now - last_report(run) < WORKING_S


_CODE = re.compile(r"(?<![\w-])(?:[A-Z]{1,3}-)?[A-Z]{1,3}\d+[a-z]?(?:-\d+)?(?![\w-])")


def plain_step(text: str) -> str:
    """What a step does, without the codes the crew uses (F4, R2-3, LC-F6, K1): "F5 evidence and C13 hooks" →
    "evidence and hooks". Empty when the step is only a code."""
    t = _CODE.sub("", text or "")
    t = re.sub(r"\s+", " ", t).strip(" ,;:·-")
    t = re.sub(r"^(?:and|or|&)\s+|\s+(?:and|or|&)$", "", t).strip()
    t = re.sub(r"\b(and|or)\s+(and|or)\b", r"\1", t)
    return "" if t.lower() in ("and", "or", "&") else t


def pr_for_branch(pr_list, branch: str):
    if not pr_list or not branch:
        return None
    mine = [p for p in pr_list if p.get("headRefName") == branch]
    if not mine:
        return None
    mine.sort(key=lambda p: (p.get("state") != "OPEN", p.get("updatedAt", "")), reverse=False)
    open_ = [p for p in mine if p.get("state") == "OPEN"]
    return open_[0] if open_ else sorted(mine, key=lambda p: p.get("updatedAt", ""), reverse=True)[0]


def pr_fresh(slug: str, branch: str):
    """Authoritative PR state for one branch (used right before destructive actions)."""
    rc, out, _ = sh(["gh", "pr", "list", "-R", slug, "--head", branch, "--state", "all", "--json",
                     "number,state,updatedAt,headRefName"], timeout=30)
    if rc != 0:
        return "unknown"
    return pr_for_branch(json.loads(out or "[]"), branch)


# --------------------------------------------------------------------------- sizes


SIZES_WAIT = 10.0  # seconds a size measurement waits to be stored; then it is not kept (measured again later)
SIZE_MAX_AGE = 86400  # the scheduled jobs measure only sizes older than a day: du of every project takes minutes


def _store_sizes(measured: dict, prune: bool):
    """Add `measured` ({path: [KB, when]}) to the size cache: read, merged and replaced under the cache's lock, so
    sizes stored by other processes meanwhile are kept. With `prune`, paths that no longer exist leave it. -> the
    cache as written, or None when another process kept the lock."""
    cache_f = STATE / "cache" / "sizes.json"
    with core.file_lock(cache_f, SIZES_WAIT) as got:
        if not got:
            return None
        cache = read_json(cache_f, {}) or {}
        cache.update(measured)
        if prune:
            cache = {k: v for k, v in cache.items() if os.path.exists(k)}
        cache_f.parent.mkdir(parents=True, exist_ok=True)
        write_if_changed(cache_f, json.dumps(cache))
        return cache


def sizes(paths, refresh=False, max_age=3600) -> dict:
    """{path: KB} of `paths`, from the cache when its size is younger than `max_age` seconds, else measured (du,
    which can take minutes: outside the cache's lock). Each size is stored as soon as it is measured, so a run
    stopped at its time limit keeps what it measured."""
    cache = read_json(STATE / "cache" / "sizes.json", {}) or {}
    now = time.time()
    measured = {}
    for p in paths:
        hit = cache.get(p)
        if refresh or not hit or now - hit[1] > max_age:
            kb = core.du_kb(p, exclude="worktrees")
            if kb is not None:
                measured[p] = [kb, time.time()]
                _store_sizes({p: measured[p]}, prune=False)
    stored = _store_sizes(measured, prune=True)
    cache = stored if stored is not None else {**cache, **measured}
    return {p: cache.get(p, [None, None])[0] for p in paths}


def remember_sizes(measured: dict, now: float = None):
    """Store sizes measured elsewhere (`dev du`) in the same cache, so `dev ls`, the dashboard and `dev du` show the
    same numbers. `measured`: {path: KB}."""
    now = now or time.time()
    _store_sizes({p: [kb, now] for p, kb in measured.items() if kb is not None}, prune=False)


# --------------------------------------------------------------------------- registry


def inspect_repo(main: Path, with_prs=True, refresh_prs=False, pr_max_age=900, pool=None, fresh=None) -> dict:
    """One repository as the projects map holds it: identity, default branch, cached pull requests, its checkouts
    (on `pool`, a ThreadPoolExecutor, or a pool of its own), the branch map, stack and commands. Its git reads go
    through the repository's GitReads; `fresh` (default: `refresh_prs`) reads them all from git again. Whether a
    process works in a worktree comes from the one scan of working folders (core.active_cwds), which build() runs
    before any git command; run alone, the scan starts once the checkouts' git commands ended."""
    g = GitReads(main, fresh=refresh_prs if fresh is None else fresh)
    remote = g.out(main, "config", "--get", "remote.origin.url")
    pid, owner, name = project_identity(main, remote)
    has_remotes = bool(g.out(main, "remote"))
    default = default_branch(main, g) if has_remotes else (g.out(main, "branch", "--show-current") or "main")
    gh_slug = f"{owner}/{name}" if remote and "github.com" in remote and owner else None
    pr_list = (prs(gh_slug, refresh=refresh_prs, max_age=pr_max_age, repo=main)
               if (with_prs and gh_slug and core.have("gh")) else None)
    listed = [w for w in list_worktrees(main, g)[1:] if not w.get("bare")]
    here = [Path(w["path"]) for w in listed if Path(w["path"]).exists()]
    inspected = in_parallel(lambda p: inspect_checkout(p, default, has_remotes, g), [main] + here, pool)
    co, by_path = inspected[0], dict(zip(here, inspected[1:]))
    wts = []
    for w in listed:
        p = Path(w["path"])
        if p not in by_path:
            wts.append({"path": str(p), "branch": w.get("branch"), "missing": True, "location": "missing"})
            continue
        wi = by_path[p]
        wi.update(location=classify_location(p, main), locked=bool(w.get("locked")), active=is_active(p))
        pr = pr_for_branch(pr_list, wi.get("branch"))
        wi["pr"] = {"number": pr["number"], "state": pr["state"], "updatedAt": pr.get("updatedAt"),
                    "title": pr.get("title")} if pr else None
        wts.append(wi)
    main_pr = pr_for_branch(pr_list, co.get("branch")) if co.get("branch") != default else None
    co["pr"] = {"number": main_pr["number"], "state": main_pr["state"], "title": main_pr.get("title")} if main_pr else None
    try:  # the branch map: the PR list above, else its cache; never a GitHub call here
        from . import branches as branchmap
        branch_rows = branchmap.map(main, prs=pr_list, offline=True, pid=pid, default=default,
                                    checkouts=[co] + [w for w in wts if not w.get("missing")], reads=g)
    except Exception:  # one broken repository must not break the map
        branch_rows = []
    merge_states([co] + wts, branch_rows)
    canon = canonical_path(pid)
    activity = max([co.get("last_activity", 0)] + [w.get("last_activity", 0) for w in wts])
    commits = commit_activity(str(main), reads=g)
    g.save()
    return {
        "id": pid, "owner": owner, "name": name or main.name, "path": str(main), "remote": remote,
        "github": gh_slug, "default_branch": default, "canonical": str(canon),
        "canonical_ok": core.real(canon) == core.real(main), "stack": detect_stack(main),
        "commands": detect_commands(main), "main": co, "worktrees": wts,
        "prs_open": [{"number": p["number"], "title": p["title"], "branch": p["headRefName"], "draft": p.get("isDraft"),
                      "url": p.get("url"), "updated": p.get("updatedAt"), "checks": p.get("checks", "unknown"),
                      "review": p.get("review", ""), "author": p.get("author", ""), "mergeable": p.get("mergeable", ""),
                      "size": p.get("size")}
                     for p in (pr_list or []) if p.get("state") == "OPEN"],
        "prs_known": pr_list is not None, "note": str(note_path(pid).relative_to(HANDOFF)),
        "last_activity": activity, "branches": branch_rows, "activity": commits,
    }


def merge_states(checkouts, rows) -> None:
    """Each checkout's `merged` (how origin/<default> holds its branch, by the merge test on the cached pull requests,
    without a GitHub call: "ancestor", "pr", "content" or None), `merged_pr` (with "pr", that pull request's number)
    and `landed` (of its `unpushed` commits, those with an equivalent there), read from the branch map's rows, so a
    branch merged by content or squash-merged by its own pull request is merged, not unpushed. No git calls."""
    from . import branches as branchmap
    how = branchmap.merged_default(rows)
    by = {r["name"]: r for r in rows}
    for c in checkouts:
        b = c.get("branch")
        row = (by.get(b) or {}) if b else {}
        c["merged"] = how.get(b) if b else None
        c["merged_pr"] = row.get("merged_pr") if c["merged"] == "pr" else None
        c["landed"] = row.get("landed", 0)


def unpushed_work(co: dict) -> int:
    """The commits of a checkout that exist only here: on no remote and without an equivalent in origin's default
    branch (none when its branch is merged there)."""
    if co.get("merged"):
        return 0
    return max(0, (co.get("unpushed") or 0) - (co.get("landed") or 0))


def _main_active(main: Path, wts) -> bool:
    """Main checkout is active when a process works in it but outside its nested worktrees."""
    p = core.real(main)
    nested = [core.real(w["path"]) for w in wts]
    for c in core.active_cwds():
        if c == p or c.startswith(p + "/"):
            if not any(c == n or c.startswith(n + "/") for n in nested):
                return True
    return False


def build(with_prs=True, refresh_prs=False, with_sizes=False, refresh_sizes=False, pr_max_age=900,
          size_max_age=3600) -> dict:
    """The projects map of this Mac. The repositories are inspected at once, INSPECT_WORKERS at a time, and their
    checkouts on a second pool of as many (a repository waits for its checkouts, never the other way round), in
    their discover() order. A refresh of the pull requests or the sizes reads every git answer again (GitReads).
    `size_max_age`: with_sizes measures only the sizes older than this many seconds."""
    core.active_cwds()  # first and alone: the scan sees every process's folder, and the map's own git must not be one
    projects = []
    mains, plain, issues = discover()
    with ThreadPoolExecutor(max_workers=INSPECT_WORKERS) as checkouts, \
            ThreadPoolExecutor(max_workers=INSPECT_WORKERS) as repos:
        jobs = [repos.submit(inspect_repo, m, with_prs=with_prs, refresh_prs=refresh_prs, pr_max_age=pr_max_age,
                             pool=checkouts, fresh=refresh_prs or refresh_sizes) for m in mains]
        for m, job in zip(mains, jobs):
            try:
                pr = job.result()
            except Exception as e:  # one broken repo must not break the map
                issues.append(("error", f"{tilde(m)}: {e}"))
                continue
            pr["main"]["active"] = _main_active(m, pr["worktrees"])
            projects.append(pr)
    _prune_reads(mains)
    for p in plain:
        projects.append({"id": f"_local/{p.name}", "owner": None, "name": p.name, "path": str(p), "remote": "",
                         "github": None, "git": False, "canonical": str(p), "canonical_ok": True,
                         "stack": detect_stack(p), "commands": detect_commands(p), "main": {}, "worktrees": [],
                         "prs_open": [], "note": str(note_path(f"_local/{p.name}").relative_to(HANDOFF)),
                         "last_activity": int(os.stat(p).st_mtime)})
    if with_sizes:
        paths = [p["path"] for p in projects] + [w["path"] for p in projects for w in p["worktrees"]
                                                 if not w.get("missing")]
        sz = sizes(paths, refresh=refresh_sizes, max_age=size_max_age)
    else:
        sz = _stored_sizes()
    for p in projects:
        _sized(p, sz)
    issues += _handoff_issues()
    for p in projects:
        issues += project_issues(p)
    projects += note_only_projects({p["id"] for p in projects})
    for p in projects:
        _finish(p)
    inits = initiatives(projects)
    for p in projects:
        p["initiatives"] = [i["id"] for i in inits if p["id"] in i["projects"]]
    projects.sort(key=lambda p: (p["id"].startswith("_local/"), not p.get("local", True), p["id"]))
    try:
        from . import providers
        prov = providers.cached()
    except Exception:
        prov = {}
    return {"version": 1, "host": socket.gethostname().split(".")[0], "dev_root": str(DEV),
            "generated": int(time.time()), "projects": projects, "issues": issues,
            "sessions": live_sessions(), "providers": prov, "github_user": core.github_user(),
            "initiatives": inits, "team": _team()}


def _stored_sizes() -> dict:
    """{path: KB} as the last measurement stored them (sizes)."""
    return {k: v[0] for k, v in (read_json(STATE / "cache" / "sizes.json", {}) or {}).items()}


def _sized(p: dict, sz: dict) -> None:
    p["size_kb"] = sz.get(p["path"])
    for w in p["worktrees"]:
        w["size_kb"] = sz.get(w["path"])


# How the failure record of a commit git refused in the handoff repository starts (cli._commit_handoff writes it): it
# tells a commit that failed from a pull or a push that failed
COMMIT_FAILED = "the handoff repository's changes could not be committed"
PUSH_FAILED = "the handoff repository could not be pushed"  # how its issue says a failed pull or push


def handoff_failure_issues() -> list:
    """The handoff repository's commit, pull or push that failed and has not worked since, read from its record
    (handoff-push-failed.json) at each call, so a view that calls it when it is shown sees the sync that just ended.
    A commit git refused is said to be not committed, the rest not pushed; git's message on one line, with the home
    folder as ~. -> one ("handoff", text) issue, or [] when nothing is recorded."""
    pf = read_json(STATE / "handoff-push-failed.json", None)
    if not pf or not isinstance(pf, dict):
        return []
    error = " ".join(str(pf.get("error") or "").split()).replace(str(core.HOME) + "/", "~/")
    since = fmt_ts(pf.get("ts"))
    if error.startswith(COMMIT_FAILED):
        return [("handoff", f"{COMMIT_FAILED} since {since}: {error[len(COMMIT_FAILED):].lstrip(': ')[:120]} "
                            f"→ `dev sync`")]
    return [("handoff", f"{PUSH_FAILED} since {since}: {error[:120]} → `dev sync`")]


def _handoff_issues() -> list:
    """The handoff repository's issues: a commit or push that keeps failing (handoff_failure_issues), and the notes a
    sync conflict set aside."""
    return handoff_failure_issues() + handoff_conflict_issues()


def project_issues(p: dict) -> list:
    """One inspected project's issues: a checkout outside its canonical folder, worktrees outside the managed
    locations or missing on disk, and work at risk (work_issues). Each text starts with the project's id."""
    out = []
    if not p["canonical_ok"]:
        out.append(("layout", f"{p['id']} lives at {tilde(p['path'])}; canonical is {tilde(p['canonical'])} "
                              f"→ `dev adopt {tilde(p['path'])}`"))
    for w in p["worktrees"]:
        if w.get("location") == "stray":
            out.append(("worktree", f"{p['id']}: worktree outside the managed locations: {tilde(w['path'])}"))
        if w.get("missing"):
            out.append(("worktree", f"{p['id']}: worktree registered but missing on disk ({tilde(w['path'])}) "
                                    f"→ `dev gc --apply` prunes it"))
        out += work_issues(p["id"], w)
    return out


def _finish(p: dict) -> None:
    """What every project of the map carries besides its inspection: here or not, its note, tasks and progress."""
    p.setdefault("local", True)
    enrich(p)
    ns = p.get("note_summary") or {}
    p["progress"], p["progress_source"] = ns.get("progress"), ns.get("progress_source", "none")


# --------------------------------------------------------------------------- the cached map

def cached(complete: bool = False):
    """This Mac's projects map as the last `dev sync` cached it (core.read_registry), read without a git call, while
    it still describes this Mac: None when there is none, it cannot be read, or another Mac or another dev root wrote
    it. `complete`: also None unless it holds every project a build would map now (_holds_all), for a reader that
    weighs projects against each other (match, alias_map)."""
    reg = core.read_registry(None)
    if not isinstance(reg, dict) or reg.get("version") != 1 or not isinstance(reg.get("projects"), list):
        return None
    if reg.get("dev_root") != str(DEV) or reg.get("host") != socket.gethostname().split(".")[0]:
        return None
    if complete and not _holds_all(reg):
        return None
    return reg


def _holds_all(reg: dict) -> bool:
    """Whether the cached map holds every project build() would map now, read from the file system alone (no git
    call): every checkout of the layout, managed worktrees included, with each project it lists as on this Mac still
    in its folder (nothing cloned, moved or removed since the sync), and every project the handoff repository has a
    note for, since a pull brings a teammate's new project without a sync. An alias names a project of the map, so a
    project new to it is one of these."""
    ids, known = set(), set()
    for p in reg["projects"]:
        ids.add(p.get("id"))
        if p.get("path"):
            if p.get("local", True) is not False and not os.path.isdir(p["path"]):
                return False  # moved or removed since the sync
            known.add(core.real(p["path"]))
        known.update(core.real(w["path"]) for w in p.get("worktrees") or [] if w.get("path"))
    if NOTES.exists() and any(str(f.relative_to(NOTES))[:-3] not in ids for f in NOTES.rglob("*.md")):
        return False
    return all(core.real(path) in known for kind, path in _layout()
               if kind != "layout" and not (kind == "linked" and _orphan(path)))


def _orphan(folder: Path) -> bool:
    """Whether a linked worktree's .git file names a git folder that is gone (its main checkout was moved or deleted):
    git cannot open it, so build() maps it to no project (main_of finds none)."""
    try:
        text = (folder / ".git").read_text(errors="replace")
    except OSError:
        return False
    if not text.startswith("gitdir:"):
        return False
    gitdir = Path(text[len("gitdir:"):].strip())
    return not (gitdir if gitdir.is_absolute() else folder / gitdir).exists()


def current(p: dict) -> bool:
    """Whether a cached project record still names its project: a project only in the portfolio still has its note;
    a checkout's folder is still there, and its remote still gives the same id (one git call; a plain folder of _local
    has no remote to ask, and git init makes it another project)."""
    if p.get("local") is False:
        return not p.get("path") and note_path(p["id"]).exists()
    path = p.get("path")
    if not path or not os.path.isdir(path):
        return False
    if p.get("git") is False:
        return not os.path.exists(os.path.join(path, ".git"))
    return project_identity(Path(path), gitout(Path(path), "config", "--get", "remote.origin.url"))[0] == p["id"]


def lookup(query, cwd, complete: bool = False):
    """The cached map (cached) when it finds the one project of `query` (an id, alias, path or part of a name, as
    match ranks them) or, without a query, the project around `cwd` (project_for_cwd), and that record is current:
    the caller resolves the project there as in a built map, without inspecting every project again. None when the
    cache cannot tell (no cache, no match, a tie, a stale record): build the map. A query needs the complete map,
    since a project cloned since the sync could match it too; `complete` asks for it without one."""
    reg = cached(complete=complete or bool(query))
    if reg is None:
        return None
    found = match(reg, query)["projects"] if query else [project_for_cwd(reg, cwd)[0]]
    if len(found) != 1 or not found[0] or not current(found[0]):
        return None
    return reg


def with_fresh(reg: dict, p: dict, with_prs=True, refresh_prs=False, pr_max_age=900, main_active=True) -> dict:
    """A copy of the cached map `reg` with project `p` (one of its checkouts) inspected again as build() inspects
    every project: checkouts, worktrees, branches, cached pull requests, note, sizes and issues. The other projects
    stay as `reg` holds them, for a command that shows one project (`dev status`). `main_active` False: the main
    checkout's "active" is left out, for a reader that never shows it, so a project without worktrees needs no scan
    of every process's working folder (core.active_cwds). Raises what inspect_repo raises (build() reports that
    project's error instead)."""
    main = Path(p["path"])
    fresh = inspect_repo(main, with_prs=with_prs, refresh_prs=refresh_prs, pr_max_age=pr_max_age)
    if main_active:
        fresh["main"]["active"] = _main_active(main, fresh["worktrees"])
    _sized(fresh, _stored_sizes())
    _finish(fresh)
    fresh["initiatives"] = list(p.get("initiatives") or [])  # its initiatives name it, whatever its checkouts hold
    pid = fresh["id"]
    own = (pid + ":", pid + " lives at ")
    kept = [tuple(i) for i in reg.get("issues") or [] if i[0] != "handoff" and not str(i[1]).startswith(own)]
    head = [i for i in kept if i[0] in ("layout", "error")]  # the layout's and failed inspections': first in build()
    rest = [i for i in kept if i[0] not in ("layout", "error")]
    return dict(reg, projects=[fresh if q.get("id") == pid else q for q in reg["projects"]],
                issues=head + _handoff_issues() + rest + project_issues(fresh))


def handoff_conflict_issues() -> list:
    """The files a sync set aside: when a file of the handoff repository changed on this Mac and on another at the
    same place, the pull kept the remote's version and saved this Mac's copy in STATE/handoff-conflicts/ under the
    file's own path (work._set_aside): notes, lessons, plans, work items and other files alike. -> one ("handoff",
    text) issue per file, named by its kind (_set_aside_head) and pointing at its newest copy, until its copies are
    deleted; [] when none is saved. A project's file opens with "<project id>: ", as a project's issues do, so the
    dashboard shows each and the project's `dev status` finds its own."""
    folder = STATE / "handoff-conflicts"
    copies = {}
    for c in sorted(folder.rglob("*.mine.md")) if folder.is_dir() else []:
        rel = re.sub(r"\.\d{8}-\d{6}(?:-\d+)?\.mine\.md$", "", c.relative_to(folder).as_posix())
        copies.setdefault(rel, []).append(c)
    out = []
    for rel in sorted(copies):
        newest = max(copies[rel], key=lambda c: _copy_order(c.name))
        older = len(copies[rel]) - 1
        more = f" and {older} older cop{'y' if older == 1 else 'ies'}" if older else ""
        out.append(("handoff", f"{_set_aside_head(rel)} was set aside after a sync conflict: {tilde(newest)}{more} "
                               "(git merge-file brings your changes back; delete each copy once merged)"))
    return out


def _copy_order(name: str) -> tuple:
    """A set-aside copy's place among the copies of its file: its time, then the counter of a second copy saved in
    the same second (work._set_aside)."""
    m = re.search(r"\.(\d{8}-\d{6})(?:-(\d+))?\.mine\.md$", name)
    return (m.group(1), int(m.group(2) or 1)) if m else ("", 0)


def _set_aside_head(rel: str) -> str:
    """What a set-aside file is, from its path in the handoff repository (without .md): "<project id>: its handoff
    note | its plan <name> | its work item <id>", "the note of initiative <slug>", "lesson <id>", or the path."""
    m = re.fullmatch(r"projects/(.+)", rel)
    if m:
        return f"{m.group(1)}: its handoff note"
    m = re.fullmatch(r"initiatives/([^/]+)/README", rel)
    if m:
        return f"the note of initiative {m.group(1)}"
    m = re.fullmatch(r"lessons/(?:.+/)?(L-[^/]+)", rel)
    if m:
        return f"lesson {m.group(1)}"
    m = re.fullmatch(r"(plans|items)/(.+)/([^/]+)", rel)
    if m:
        return f"{m.group(2)}: its {'plan' if m.group(1) == 'plans' else 'work item'} {m.group(3)}"
    return f"{rel} in the handoff repository"


def work_issues(pid: str, w: dict, now: float = None) -> list:
    """The work at risk in one inspected worktree, as (kind, text) issues: uncommitted changes idle over 7 days, and
    commits that exist only here (unpushed_work: a branch merged by content or by its own pull request has none) idle
    over 2 days."""
    out = []
    idle_d = ((now or time.time()) - w.get("last_activity", 0)) / 86400
    if (w.get("modified") or w.get("untracked")) and idle_d > 7 and not w.get("active"):
        out.append(("work", f"{pid}: uncommitted work idle {int(idle_d)}d in {tilde(w['path'])}"))
    n = unpushed_work(w)
    if n and not w.get("active") and idle_d > 2:
        out.append(("work", f"{pid}: {n} unpushed commit(s) on {w.get('branch')}"))
    return out


def _team():
    try:
        from . import work
        return work.team()
    except Exception:
        return []


def commit_activity(path: str, days: int = 30, reads=None) -> dict:
    """{YYYY-MM-DD: commits} over all branches since midnight `days` days ago: whole days, so the answer stays the
    same all day while no ref moves (`reads`, the repository's GitReads, keeps it)."""
    import datetime as dt
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    out = (reads or GitReads()).out(path, "log", "--all", f"--since={since} 00:00:00", "--format=%ct", timeout=30)
    counts = {}
    for ln in out.splitlines():
        if ln.isdigit():
            d = dt.date.fromtimestamp(int(ln)).isoformat()
            counts[d] = counts.get(d, 0) + 1
    return counts


def status_line(pid: str):
    return read_json(STATE / "status" / (pid.replace("/", "__") + ".json"), None)


def plans_for(pid: str) -> list:
    from . import plans as plansmod
    d = HANDOFF / "plans" / pid
    out = []
    if d.is_dir():
        for f in sorted(d.rglob("*.md"), key=lambda x: -x.stat().st_mtime):
            title = plansmod.title_of(f.read_text(errors="ignore"), f.stem)
            out.append({"title": title, "path": str(f.relative_to(HANDOFF)), "mtime": int(f.stat().st_mtime)})
    return out[:20]


def tasks_for(scope: str, legacy: dict = None, items: list = None) -> dict:
    """Task view for a project or initiative from work items (falls back to legacy note checkboxes)."""
    from . import work
    s = work.summary(scope, items)
    if not s["counts"]["open"] and not s["counts"]["done"] and legacy:
        return legacy
    by = lambda b: [i["title"] for i in s["open"] if i["bucket"] == b]  # noqa: E731
    today = time.strftime("%Y-%m-%d")
    return {"now": by("now"), "next": by("next"), "later": by("later"),
            "done_recent": [i["title"] for i in s["done_recent"]], "open": s["counts"]["open"],
            "done": s["counts"]["done"], "doing": s["counts"]["doing"], "blocked": s["counts"]["blocked"],
            "overdue": [i["title"] for i in s["open"] if i.get("due") and i["due"] < today],
            "items": s["open"] + s["done_recent"]}


def enrich(p: dict):
    """Add handoff-note summary, tasks (work items), activity, latest status line, sessions and plans."""
    from . import work
    f = note_path(p["id"])
    p["note_summary"] = notesmod.summarize(f.read_text()) if f.exists() else None
    if p["note_summary"] is not None:
        ns = p["note_summary"]
        ns["tasks"] = tasks_for(p["id"], ns.get("tasks"))
        if ns["tasks"].get("items") is not None:
            pct, src = work.progress(p["id"])
            if src != "none" and ns.get("progress_source") != "manual":
                ns["progress"], ns["progress_source"] = pct, src
        ns["sessions"] = (work.recent_sessions(p["id"]) + (ns.get("sessions") or []))[:12]
    if p.get("main") and p.get("git", True) is not False and p.get("path") and "activity" not in p:
        p["activity"] = commit_activity(p["path"])  # inspect_repo gives it
    p["status_line"] = status_line(p["id"])
    p["plans"] = plans_for(p["id"])


def ops_log(limit: int = 60) -> list:
    """Recent entries of log/YYYY-MM.md (newest first)."""
    out = []
    for f in sorted((HANDOFF / "log").glob("*.md"), reverse=True):
        for ln in reversed(f.read_text(errors="ignore").splitlines()):
            if ln.startswith("- "):
                out.append(ln[2:])
            if len(out) >= limit:
                return out
    return out


INITIATIVES = HANDOFF / "initiatives"


def initiative_path(slug: str) -> Path:
    return INITIATIVES / slug / "README.md"


def note_only_projects(known: set) -> list:
    """Projects that have a handoff note but no checkout on this machine (cloned elsewhere, or not yet)."""
    out = []
    if not NOTES.exists():
        return out
    for f in sorted(NOTES.rglob("*.md")):
        pid = str(f.relative_to(NOTES))[:-3]
        if pid in known:
            continue
        owner, _, name = pid.rpartition("/")
        out.append({"id": pid, "owner": owner or None, "name": name, "path": None, "remote": "", "github":
                    pid if pid.count("/") == 1 and not pid.startswith("_local/") else None, "local": False,
                    "canonical": str(core.canonical_path(pid)), "canonical_ok": True, "stack": [], "commands": [],
                    "main": {}, "worktrees": [], "prs_open": [], "prs_known": False,
                    "note": str(f.relative_to(HANDOFF)), "last_activity": int(f.stat().st_mtime)})
    return out


def initiatives(projects: list) -> list:
    """Initiatives (initiatives/<slug>/README.md) with member status and progress."""
    out = []
    if not INITIATIVES.exists():
        return out
    by_id = {p["id"]: p for p in projects}
    for d in sorted(x for x in INITIATIVES.iterdir() if x.is_dir()):
        f = d / "README.md"
        if not f.exists():
            continue
        ns = notesmod.summarize(f.read_text())
        from . import work
        scope = f"initiatives/{d.name}"
        items = work.initiative_items(d.name, ns["projects"])
        ns["tasks"] = tasks_for(scope, ns.get("tasks"), items)
        if ns.get("progress_source") != "manual" and ns["tasks"].get("items") is not None:
            ns["progress"], ns["progress_source"] = work.progress(scope, items)
        ns["sessions"] = (work.recent_sessions(scope) + (ns.get("sessions") or []))[:12]
        members = []
        for pid in ns["projects"]:
            p = by_id.get(pid) or {}
            pn = p.get("note_summary") or {}
            members.append({"id": pid, "status": pn.get("status", "unknown"), "local": p.get("local", False) if p else False,
                            "progress": p.get("progress"), "now": (pn.get("tasks") or {}).get("now", [])[:3],
                            "status_line": p.get("status_line"), "workstream": ns["workstreams"].get(pid, "")})
        out.append({"id": d.name, "title": ns["title"] or d.name, "status": ns["status"], "priority": ns["priority"],
                    "milestone": ns["milestone"], "due": ns["due"], "progress": ns["progress"],
                    "progress_source": ns["progress_source"], "projects": ns["projects"], "members": members,
                    "goal": ns["goal"], "scope": ns["scope"], "state": ns["state"], "risks": ns["risks"],
                    "decisions": ns["decisions"], "links": ns["links"], "tasks": ns["tasks"],
                    "sessions": ns["sessions"], "tags": ns["tags"], "owner": ns["owner"], "source": ns["source"],
                    "note": str(f.relative_to(HANDOFF)), "last_activity": int(f.stat().st_mtime),
                    "docs": sorted(str(x.relative_to(HANDOFF)) for x in (d / "docs").rglob("*.md"))
                    if (d / "docs").exists() else []})
    return out


# --------------------------------------------------------------------------- this Mac, aliases and matching


def is_local(p: dict) -> bool:
    """On this Mac: the project has a checkout or a worktree here. The one rule `dev ls`, `dev du` and `dev status`
    use; a project the handoff repository knows but that is not checked out is in the
    portfolio only."""
    if p.get("local") is False:
        return False
    if p.get("path") and os.path.isdir(p["path"]):
        return True
    return any(w.get("path") and not w.get("missing") and os.path.isdir(w["path"]) for w in p.get("worktrees") or [])


def split_local(projects) -> tuple:
    """-> (projects on this Mac, projects only in the portfolio)."""
    here = [p for p in projects if is_local(p)]
    ids = {id(p) for p in here}
    return here, [p for p in projects if id(p) not in ids]


ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")


class AliasError(core.Refusal, ValueError):
    """An alias that cannot be set or removed; the message says why and what to do."""


def aliases_file() -> Path:
    """The team's aliases, in the handoff repository so every Mac and teammate shares them."""
    return core.HANDOFF / "aliases.json"


def load_aliases() -> dict:
    """{alias: {"project", "by", "at"}} as the team set them (one alias per project, the newest wins)."""
    data = read_json(aliases_file(), {}) or {}
    raw = data.get("aliases") if isinstance(data, dict) else None
    out, seen = {}, {}
    for a, rec in sorted((raw or {}).items(), key=lambda kv: str((kv[1] or {}).get("at", ""))):
        if isinstance(rec, dict) and rec.get("project") and ALIAS_RE.match(str(a)):
            if rec["project"] in seen:
                out.pop(seen[rec["project"]], None)
            out[a], seen[rec["project"]] = rec, a
    return out


def alias_map(projects, explicit: dict = None) -> dict:
    """{project id: alias}: the alias the team set, else the repository name when no other project has it (as a name
    or as a set alias), else the project id."""
    explicit = load_aliases() if explicit is None else explicit
    by_project = {rec["project"]: a for a, rec in explicit.items()}
    names = {}
    for p in projects:
        names[(p.get("name") or "").lower()] = names.get((p.get("name") or "").lower(), 0) + 1
    out = {}
    for p in projects:
        name = (p.get("name") or "").lower()
        if p["id"] in by_project:
            out[p["id"]] = by_project[p["id"]]
        elif name and names[name] == 1 and name not in explicit and ALIAS_RE.match(name):
            out[p["id"]] = name
        else:
            out[p["id"]] = p["id"]
    return out


def _short(pid: str) -> str:
    return pid.rsplit("/", 1)[-1]


ALIASES_WAIT = 30.0  # seconds an alias change waits for another process changing the alias file


@contextlib.contextmanager
def _aliases_lock():
    """The alias file's lock (core.file_lock), held from the read of the aliases to the commit of the change, so
    aliases set at the same moment are all kept. Raises AliasError when another process keeps it."""
    with core.file_lock(aliases_file(), ALIASES_WAIT) as got:
        if not got:
            raise AliasError(f"another devkit process kept {tilde(aliases_file())} locked for {ALIASES_WAIT:.0f} s; "
                             "nothing changed, run the command again.", code=core.Busy.code)
        yield


def _save_aliases(aliases: dict, message: str):
    """Write the aliases and commit them; the caller holds _aliases_lock from its read of them."""
    f = aliases_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    core.replace_text(f, json.dumps({"version": 1, "aliases": dict(sorted(aliases.items()))}, indent=2,
                                    ensure_ascii=False) + "\n")
    from . import work
    work._commit([f], message)


def set_alias(alias: str, pid: str, projects, move: bool = False, by: str = None) -> str:
    """Give project `pid` the alias (it replaces the one it had). -> the project that had the alias before, or "".
    Raises AliasError when the alias is not valid, belongs to another project (unless `move`) or is another
    repository's name."""
    a = (alias or "").strip()
    if not ALIAS_RE.match(a):
        raise AliasError(f"“{a}” can't be an alias: use lowercase letters, digits, “.”, “-” or “_”, start with a "
                         "letter or a digit, at most 40 characters.")
    known = {p["id"]: p for p in projects}
    if pid not in known:
        raise AliasError(f"no project “{pid}”: dev ls --all lists them.")
    from . import work
    by = by or core.github_user() or os.environ.get("USER", "")
    with _aliases_lock():
        explicit = load_aliases()
        amap = alias_map(projects, explicit)
        owner = next((q for q, x in amap.items() if x == a and q != pid), "")
        if owner and a not in explicit:
            raise AliasError(f"“{a}” is the repository name of {owner}. Pick another alias.")
        if owner and not move:
            raise AliasError(f"“{a}” is already the alias of {_short(owner)}. Pick another, or move it: "
                             f"dev alias {a} {amap.get(pid, pid)} --move.")
        clash = next((q for q in known.values() if q["id"] != pid and (q.get("name") or "").lower() == a), None)
        if clash and (known[pid].get("name") or "").lower() != a:
            raise AliasError(f"“{a}” is the repository name of {clash['id']}. Pick another alias.")
        for old, rec in list(explicit.items()):
            if rec["project"] == pid or old == a:
                explicit.pop(old)
        explicit[a] = {"project": pid, "by": by, "at": time.strftime("%Y-%m-%d")}
        _save_aliases(explicit, f"alias: {a} → {pid} ({work.actor_str(work.actor())})")
    return owner


def remove_alias(alias: str) -> str:
    """Remove an alias the team set: the project gets its repository name back. -> its project id."""
    a = (alias or "").strip().lower()
    from . import work
    with _aliases_lock():
        explicit = load_aliases()
        if a not in explicit:
            raise AliasError(f"“{a}” is not an alias anyone set (dev alias lists them); a repository name stays.")
        pid = explicit.pop(a)["project"]
        _save_aliases(explicit, f"alias: remove {a} from {pid} ({work.actor_str(work.actor())})")
    return pid


def match(reg: dict, query: str) -> dict:
    """Find projects by a query, ignoring case: 1 an exact id, alias or path;
    2 an exact repository name; 3 a name or alias that starts with the query; 4 one that contains it. The first level
    with a match decides; within it one match wins, or else the only one on this Mac. -> {"projects": the winner,
    or every match of the deciding level when it is a tie, "level", "exact", "matches"}."""
    q = (query or "").strip().rstrip("/")
    ps = reg.get("projects") or []
    out = {"query": q, "projects": [], "matches": [], "level": None, "exact": False}
    if not q:
        return out
    amap = alias_map(ps)
    ql = q.lower()
    path = core.real(os.path.expanduser(q)) if q.startswith(("/", "~", ".")) else None
    names = lambda p: [(p.get("name") or "").lower(), amap.get(p["id"], "").lower()]  # noqa: E731
    levels = [
        lambda p: ql in (p["id"].lower(), amap.get(p["id"], "").lower()) or (
            path is not None and p.get("path") and core.real(p["path"]) == path),
        lambda p: (p.get("name") or "").lower() == ql,
        lambda p: any(n.startswith(ql) for n in names(p)),
        lambda p: any(ql in n for n in names(p)),
    ]
    for level, test in enumerate(levels, 1):
        hits = [p for p in ps if test(p)]
        if not hits:
            continue
        here = [p for p in hits if is_local(p)]
        win = hits if len(hits) == 1 else here if len(here) == 1 else hits
        out.update(projects=win, matches=hits, level=level, exact=level <= 2)
        return out
    return out


def find(reg: dict, query: str):
    """Resolve a project by id, alias, path or name (see match). -> the winner, or every tied match."""
    return match(reg, query)["projects"]


def project_for_cwd(reg: dict, cwd: str):
    """-> (project, worktree-or-None) containing cwd."""
    rc = core.real(cwd)
    best = None
    for p in reg["projects"]:
        for w in p["worktrees"]:
            if is_under(rc, w["path"]):
                return p, w
        if is_under(rc, p["path"]) and (best is None or len(p["path"]) > len(best["path"])):
            best = p
    return (best, None) if best else (None, None)


# --------------------------------------------------------------------------- rendering


def _state(co: dict) -> str:
    if not co:
        return "no git"
    bits = []
    if co.get("modified"):
        bits.append(f"{co['modified']} modified")
    if co.get("untracked"):
        bits.append(f"{co['untracked']} untracked")
    if co.get("ahead"):
        bits.append(f"↑{co['ahead']}")
    if co.get("behind"):
        bits.append(f"↓{co['behind']}")
    n = unpushed_work(co)
    if co.get("merged") == "content":  # its commits are in the default branch by content: merged, not unpushed
        bits.append("merged by content")
    elif co.get("merged") == "pr":  # its own pull request merged it (a squash of several commits too)
        bits.append(f"merged by PR #{co.get('merged_pr')}")
    elif n and not co.get("ahead"):
        bits.append(f"{n} unpushed")
    return ", ".join(bits) or "clean"


def _pr(w) -> str:
    pr = w.get("pr")
    return f"#{pr['number']} {pr['state'].lower()}" if pr else "-"


def render_map(reg: dict) -> str:
    ps = reg["projects"]
    n_wt = sum(len(p["worktrees"]) for p in ps)
    active = sum(1 for p in ps for w in p["worktrees"] if w.get("active")) + sum(1 for p in ps if p["main"].get("active"))
    total_kb = sum((p.get("size_kb") or 0) + sum(w.get("size_kb") or 0 for w in p["worktrees"]) for p in ps)
    out = ["# Projects map", "",
           f"_Generated by `dev sync` on {reg['host']} · {fmt_ts(reg['generated'])} · do not edit by hand; "
           f"handoff notes live in [`projects/`](projects/)._", "",
           f"**{len(ps)} projects** · **{n_wt} worktrees** · **{active} active sessions** · "
           f"**{human_kb(total_kb) if total_kb else '-'}** on disk", ""]
    try:
        from . import canary
        out += [f"**Instruction canary (7 days):** {canary.summary_line(7)} — replies starting with `[Firefly> DevKit]`", ""]
    except Exception:
        pass
    inits = reg.get("initiatives") or []
    if inits:
        out += ["## Initiatives", "", "| Initiative | Status | Progress | Milestone | Due | Projects | Now |",
                "|---|---|---|---|---|---|---|"]
        for i in inits:
            pct = f"{i['progress']}%" + (" (manual)" if i["progress_source"] == "manual" else "") \
                if i["progress"] is not None else "-"
            out.append(f"| [{i['title']}]({i['note']}) | {i['status']} · {i['priority']} | {pct} | {i['milestone'] or '-'} "
                       f"| {i['due'] or '-'} | {', '.join(i['projects']) or '-'} | {'; '.join(i['tasks']['now'][:2]) or '-'} |")
        out.append("")
    if reg["issues"]:
        out += ["## Needs attention", ""] + [f"- **{k}** — {m}" for k, m in reg["issues"]] + [""]
    groups = {}
    for p in ps:
        groups.setdefault(p["id"].rsplit("/", 1)[0], []).append(p)
    for owner in sorted(groups, key=lambda o: (o == "_local", o)):
        out += [f"## {owner}", "", "| Project | Status | Tasks | Stack | Branch | State | Worktrees | Open PRs | "
                "Last activity | Size | Note |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for p in groups[owner]:
            co = p["main"]
            act = sum(1 for w in p["worktrees"] if w.get("active"))
            wt = f"{len(p['worktrees'])}" + (f" ({act} active)" if act else "") if p["worktrees"] else "-"
            branch = co.get("branch") or "-"
            ns = p.get("note_summary") or {}
            st = ns.get("status", "-") + (" ·" + ns["priority"] if ns.get("priority") not in (None, "normal") else "")
            tk = (f"{len(ns['tasks']['now'])} now / {ns['tasks']['open']} open"
                  + (f" · {p['progress']}%" if p.get("progress") is not None else "")) if ns else "-"
            where = p["remote"] or (tilde(p["path"]) if p.get("path") else f"https://github.com/{p['id']}")
            out.append(f"| [{p['name']}]({where}){'' if p.get('local', True) else ' · not cloned'} | {st} | {tk} | "
                       f"{', '.join(p['stack']) or '-'} | `{branch}` | {_state(co)} | {wt} | "
                       f"{len(p['prs_open']) if p.get('prs_known') else '-'} | {fmt_ts(p['last_activity'])} | "
                       f"{human_kb(p.get('size_kb'))} | [note]({p['note']}) |")
        out.append("")
    wts = [(p, w) for p in ps for w in p["worktrees"]]
    if wts:
        out += ["## Worktrees", "", "| Project | Branch | PR | State | Where | Session | Last activity | Size |",
                "|---|---|---|---|---|---|---|---|"]
        for p, w in sorted(wts, key=lambda t: -(t[1].get("last_activity") or 0)):
            out.append(f"| {p['id']} | `{w.get('branch') or 'detached'}` | {_pr(w)} | "
                       f"{'missing' if w.get('missing') else _state(w)} | {w.get('location')} · `{tilde(w['path'])}` | "
                       f"{'active' if w.get('active') else '-'} | {fmt_ts(w.get('last_activity'))} | "
                       f"{human_kb(w.get('size_kb'))} |")
        out.append("")
    return "\n".join(out)


AUTO_PART = "<!-- dev:auto:mac {} -->"  # opens one Mac's part of the auto block, by its machine id (identity.machine)
_AUTO_PART = re.compile(r"^<!-- dev:auto:mac (\S+) -->$", re.M)
_REFRESHED = re.compile(r"_Auto-refreshed by `dev sync`[^.\n]*\.")  # a part's time, which alone is no change


def render_auto(p: dict, me=None) -> str:
    """This Mac's part of the note's auto block (_with_auto_part puts every Mac's together): its checkout, branches
    and PRs, under a line that names the Mac. Times are absolute and no line tells whether a session works in a
    checkout, so the part changes only when the checkout does."""
    from . import identity
    me = me or identity.machine()
    co = p["main"]
    lines = [AUTO_PART.format(me.id),
             f"_Auto-refreshed by `dev sync` on {me.id} · {fmt_ts(time.time())}. Edit outside this block._", ""]
    lines.append(f"- **Path:** `{tilde(p['path'])}`" + ("" if p["canonical_ok"] else f" (canonical: `{tilde(p['canonical'])}`)"))
    if p.get("remote"):
        lines.append(f"- **Remote:** {p['remote']} · default branch `{p.get('default_branch')}`")
    if p["stack"]:
        lines.append(f"- **Stack:** {', '.join(p['stack'])}")
    if p.get("commands"):
        lines.append(f"- **Commands:** {' · '.join('`' + c + '`' for c in p['commands'])}")
    if co:
        lines.append(f"- **Main checkout:** `{co.get('branch')}` · {_state(co)} · last commit {fmt_ts(co.get('last_commit_ts'))}"
                     f" “{(co.get('last_commit') or '')[:80]}”")
    rows = p.get("branches") or []
    if rows:  # one row per branch; absolute times, so the note changes only with a branch
        from . import branches as branchmap
        c = branchmap.counts(rows)
        head = f"{c['total']}" + "".join(f" · {c[k]} {label}" for k, label in (
            ("not_backed_up", "not backed up"), ("embargoed", "embargoed"), ("waiting", "waiting for the backup"))
            if c[k])
        lines.append(f"- **Branches:** {head} (`dev branch ls`)")
        lines += branchmap.note_lines(rows)
    for w in p["worktrees"]:  # without the map, or detached: the worktree lines as before
        if rows and w.get("branch"):
            continue
        lines.append(f"- **Worktree** `{w.get('branch') or 'detached'}` · {_pr(w)} · "
                     f"{'missing' if w.get('missing') else _state(w)} · {w.get('location')}")
    if p.get("prs_open"):
        lines.append("- **Open PRs:** " + ", ".join(f"#{x['number']} {x['title'][:60]}" for x in p["prs_open"][:8]))
    return "\n".join(lines)


def _auto_parts(inner: str) -> dict:
    """The parts of an auto block's text between its markers: {machine id: the part's text}. Text before the first
    part (the one block an older devkit wrote, for no named Mac) is no part."""
    found = list(_AUTO_PART.finditer(inner))
    return {m.group(1): inner[m.start():found[i + 1].start() if i + 1 < len(found) else len(inner)].strip("\n")
            for i, m in enumerate(found)}


def _join_auto(pre: str, parts: dict, post: str) -> str:
    body = "\n\n".join(parts[k] for k in sorted(parts))  # by machine id: every Mac writes the parts in one order
    return pre + AUTO_START + ("\n" + body if body else "") + "\n" + AUTO_END + post


def _with_auto_part(text: str, p: dict) -> str:
    """`text` with this Mac's part of the auto block written from `p` (taken out when this Mac has no checkout of the
    project any more), every other Mac's part as the note has it. Each Mac with a clone writes only its own part, so
    two Macs never trade the block's lines; a Mac without one that has no part leaves the block as it is. A Mac that
    identity.machine names by its hostname (its state cannot be written) leaves the block as it is too: a part under
    the hostname would stay beside the one under its machine id, which no later sync takes out."""
    from . import identity
    me, here = identity.machine(), is_local(p)
    if not identity.MACHINE_ID.fullmatch(me.id):
        return text
    if AUTO_START in text and AUTO_END in text:
        pre, rest = text.split(AUTO_START, 1)
        inner, post = rest.split(AUTO_END, 1)
    elif here:
        head, _, body = text.partition("\n")
        pre, inner, post = head + "\n\n", "", "\n" + body
    else:
        return text
    parts = _auto_parts(inner)
    if here:
        parts[me.id] = render_auto(p, me)
    elif parts.pop(me.id, None) is None:
        return text
    return _join_auto(pre, parts, post)


AUTO_PART_DAYS = 30  # a Mac no presence record shows for this long has its part taken out of every note's auto block


def _stale_parts(text: str, seen: dict, cut: float, me: str) -> list:
    """The machine ids of the parts in `text`'s auto block that `seen` shows no later than `cut`, this Mac's (`me`)
    left out."""
    if AUTO_START not in text or AUTO_END not in text:
        return []
    inner = text.split(AUTO_START, 1)[1].split(AUTO_END, 1)[0]
    return [k for k in sorted(_auto_parts(inner)) if k != me and seen.get(k, 0) <= cut]


def prune_auto_parts(seen: dict, now: float | None = None, days: float = AUTO_PART_DAYS,
                     dry_run: bool = False) -> list:
    """Take out of every project note's auto block the parts of the Macs that `seen` ({machine id: when its presence
    was last written}, sleep.macs_seen) shows no sign of for `days` days: a Mac that is gone, or whose machine id
    changed (its devkit state was reset), would keep its checkout's paths and branches in every note forever. This
    Mac's own part always stays, and no part goes while identity.machine names this Mac by its hostname (its state
    cannot be written): its own part could be any of them. Each note is read again and written under the notes lock;
    while another process keeps the lock, the notes wait for the next night. -> [(note path, machine id)] taken out,
    or with `dry_run` that would be, and nothing is written."""
    from . import identity
    now = time.time() if now is None else now
    cut, folder = now - days * 86400, core.HANDOFF / "projects"  # read at call time: the handoff a caller points at
    notes = sorted(folder.rglob("*.md")) if folder.is_dir() else []
    if not any(_stale_parts(f.read_text(errors="replace"), seen, cut, "") for f in notes):
        return []  # nothing to judge: this Mac's identity is not read
    me = identity.machine().id
    if not identity.MACHINE_ID.fullmatch(me):
        return []
    if dry_run:
        return [(f, k) for f in notes for k in _stale_parts(f.read_text(errors="replace"), seen, cut, me)]
    out = []
    with notes_lock(_note_wait()) as got:
        if not got:
            return []
        for f in notes:
            text = f.read_text(errors="replace") if f.exists() else ""
            drop = _stale_parts(text, seen, cut, me)
            if not drop:
                continue
            pre, rest = text.split(AUTO_START, 1)
            inner, post = rest.split(AUTO_END, 1)
            parts = {k: v for k, v in _auto_parts(inner).items() if k not in drop}
            write_if_changed(f, _join_auto(pre, parts, post))
            out += [(f, k) for k in drop]
    return out


TASKS_START, TASKS_END = "<!-- dev:tasks:start -->", "<!-- dev:tasks:end -->"


def render_tasks_block(scope: str) -> str:
    from . import work
    s = work.summary(scope)
    lines = [TASKS_START, "_Generated from the work items (`dev task`); edit them with `dev task`, not here._"]
    for b in ("now", "next", "later"):
        its = [i for i in s["open"] if i["bucket"] == b]
        lines.append(f"### {b.capitalize()}")
        for i in its:
            lock = f" · 🔒 {work.display(i['claimed_by'].split(' ')[0])}" if i["claimed_by"] else ""
            st = "" if i["status"] in ("todo", "doing") else f" · {i['status']}"
            lines.append(f"- [ ] `{i['id']}` {i['title']}{st}{lock}")
    lines.append("### Done")
    lines += [f"- [x] `{i['id']}` {i['title']}" for i in s["done_recent"][:8]]
    lines.append(TASKS_END)
    return "\n".join(lines)


def migrate_note_tasks(scope: str, f: Path) -> bool:
    """One-time: checkbox tasks written in a note become work items (with an 'imported' changelog entry)."""
    from . import work
    if not f.exists() or work.all_items(scope):
        return False
    text = f.read_text()
    if TASKS_START in text:
        return False
    legacy = notesmod.tasks(text)
    if not legacy:
        return False
    a = work.actor("devkit")
    for t in legacy:
        it = work.create(scope, t["text"].rsplit(" ✓ ", 1)[0], bucket=t["bucket"].lower() if t["bucket"] != "Done"
                         else "next", why="imported from the handoff note", a=a)
        if t["done"]:
            work.update(it, "done", a=a, status="done")
    return True


_NOTES = threading.local()  # per thread: how deep its holds of the notes lock go


@contextlib.contextmanager
def notes_lock(wait: float = 30.0):
    """The lock every writer of a handoff note or initiative README takes around its read and its write (the one
    core.Lock("notes") takes), reentrant within a thread: `dev sync` holds it around its note writes, which take it
    again without waiting for themselves. -> whether it is held (False after `wait` seconds: another process kept
    it)."""
    if getattr(_NOTES, "depth", 0):
        _NOTES.depth += 1
        try:
            yield True
        finally:
            _NOTES.depth -= 1
        return
    with core.Lock("notes", wait=wait) as got:
        if not got:
            yield False
            return
        _NOTES.depth = 1
        try:
            yield True
        finally:
            _NOTES.depth = 0


def _note_wait() -> float:
    """Seconds a note write waits for the notes lock: state.WAIT, 10 in a `dev` command and 2 in a hook."""
    from . import state
    return state.WAIT


def update_note(p: dict, create=True, auto=True) -> bool:
    """Write the project's note again with its generated blocks (tasks, auto) brought up to date. -> whether it
    changed. The read and the write hold the notes lock, so an embargo or a `dev note set` written meanwhile by
    another process is never written over; while another process keeps the lock the note is left as it is (the next
    session start or sync writes it) and False is returned. `auto=False`: the auto block stays as the note has it,
    for a caller whose record is the last sync's (lookup): a sync or session start may have written a newer one."""
    migrate_note_tasks(p["id"], note_path(p["id"]))  # first, outside the lock: it commits work items, never the note
    with notes_lock(_note_wait()) as got:
        return _update_note(p, create, auto) if got else False


def _with_tasks_block(text: str, block: str):
    """`text` with the body of its `## Tasks` section replaced by `block`, up to the next `## ` heading; headings
    inside fenced code are text, never sections (work._fenced, as split_changelog reads them). None when the note
    has no `## Tasks` heading outside fenced code."""
    from . import work
    lines = text.split("\n")
    fenced = work._fenced(lines)
    head = next((i for i in range(1, len(lines) - 1) if lines[i] == "## Tasks" and i not in fenced), None)
    if head is None:
        return None
    nxt = next((j for j in range(head + 1, len(lines)) if lines[j].startswith("## ") and j not in fenced), None)
    rest = "\n" + "\n".join(lines[nxt:]) if nxt is not None else ""
    return "\n".join(lines[:head]) + "\n## Tasks\n" + block + "\n" + rest


def _update_note(p: dict, create: bool, auto: bool = True) -> bool:
    f = note_path(p["id"])
    if not f.exists():
        if not create:
            return False
        text = notesmod.new_note(p["id"])
    else:
        text = notesmod.ensure_structure(f.read_text(), p["id"])
    block = render_tasks_block(p["id"])
    if TASKS_START in text and TASKS_END in text:
        pre, rest = text.split(TASKS_START, 1)
        text = pre + block + rest.split(TASKS_END, 1)[1]
    else:
        text = _with_tasks_block(text, block) or text
    # the auto block tells of checkouts: each Mac that has one writes its own part (_with_auto_part), so two never
    # trade it, and only from a fresh inspection, so it never goes back to an older one
    new = _with_auto_part(text, p) if auto else text
    if f.exists():
        text = f.read_text()
        if _REFRESHED.sub("", text) == _REFRESHED.sub("", new):
            return False
    return write_if_changed(f, new)


def render_tasks(reg: dict) -> str:
    """TASKS.md: every open task across projects, grouped by project, Now first."""
    out = ["# Tasks", "", "_Generated by `dev sync` from the Tasks section of each handoff note. Edit the notes "
           "(or use `dev task`), not this file._", ""]
    rows = []
    for p in reg["projects"]:
        ns = p.get("note_summary")
        if not ns or not ns["tasks"]["open"]:
            continue
        rows.append((ns["priority"] != "high", ns["status"] != "active", p["id"], p, ns))
    if not rows:
        return "\n".join(out + ["No open tasks. Add one with `dev task add \"…\" --now`."])
    for i in reg.get("initiatives") or []:
        if i["tasks"]["open"]:
            rows.append((i["priority"] != "high", i["status"] != "active", "initiative: " + i["title"], {"id": i["id"]},
                         {"tasks": i["tasks"], "status": i["status"], "priority": i["priority"],
                          "milestone": i["milestone"], "due": i["due"]}))
    total_now = sum(len(r[4]["tasks"]["now"]) for r in rows)
    total_open = sum(r[4]["tasks"]["open"] for r in rows)
    out += [f"**{total_open} open tasks** · **{total_now} in progress (Now)** across {len(rows)} projects", ""]
    for _, _, pid, p, ns in sorted(rows):
        badge = f"`{ns['status']}`" + (f" · `{ns['priority']}`" if ns["priority"] != "normal" else "") + \
            (f" · milestone {ns['milestone']}" if ns["milestone"] else "") + (f" · due {ns['due']}" if ns["due"] else "")
        out += [f"## {pid}", "", badge, ""]
        for label, key in (("Now", "now"), ("Next", "next"), ("Later", "later")):
            items = ns["tasks"][key]
            if items:
                out.append(f"**{label}**")
                out += [f"- [ ] {t}" for t in items]
                out.append("")
        if ns["tasks"]["overdue"]:
            out += ["**Overdue:** " + "; ".join(ns["tasks"]["overdue"]), ""]
    return "\n".join(out).rstrip()


def render_activity(reg: dict, days: int = 30) -> str:
    """ACTIVITY.md: recent sessions and operations, newest first."""
    out = ["# Activity", "", f"_Generated by `dev sync`: session lines from the handoff notes and operations from "
           f"`log/` over the last {days} days._", ""]
    import datetime as dt
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    items = []
    for p in reg["projects"]:
        ns = p.get("note_summary") or {}
        for ln in ns.get("sessions", []):
            if ln[:10] >= cutoff:
                items.append((ln[:16], f"**{p['id']}** · {ln[17:] if len(ln) > 17 else ln}"))
    for ln in ops_log(200):
        if ln[:10] >= cutoff:
            items.append((ln[:16], ln[19:] if len(ln) > 19 else ln))
    if not items:
        return "\n".join(out + ["No activity recorded yet."])
    day = None
    for ts, text in sorted(items, reverse=True):
        if ts[:10] != day:
            day = ts[:10]
            out += ["", f"## {day}", ""]
        out.append(f"- {ts[11:16]} · {text}")
    return "\n".join(out).rstrip()


_STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")


def write_generated(path: Path, text: str) -> bool:
    """Write `text` when it differs from the file with every `YYYY-MM-DD HH:MM` masked. -> whether it wrote.
    A generated view whose only change is the time it was made, or a time it shows, stays as it is, so it gives the
    handoff repository no commit; a time that appears or goes is a change."""
    try:
        old = path.read_text()
    except (OSError, UnicodeDecodeError):
        old = None
    if old is not None and _STAMP.sub("<time>", old) == _STAMP.sub("<time>", text):
        return False
    return write_if_changed(path, text)


# Handoff files only one Mac reads, which devkit no longer writes there: registry.json, each Mac's projects map, now
# in devkit's state folder (core.registry_cache). Their ignore rule keeps an untracked copy out of a commit; it changes
# nothing for a copy git still tracks, as devkit 26.11.19 and older committed it, so a Mac still on one of those keeps
# committing its own and this Mac never commits a change to it.
LOCAL_ONLY = ("registry.json",)
# The temporary file of a record write (core.replace_text), which an interrupted write leaves behind, is ignored in
# this Mac's own .git/info/exclude (never committed), so a handoff made before its template ignored such files does
# not commit them, and no Mac on another devkit rewrites a shared rule back and forth.
LOCAL_EXCLUDE = ".*.tmp"
IGNORE_START = "# devkit:local:start · each Mac's own files, kept in devkit's state folder; devkit keeps this block"
IGNORE_END = "# devkit:local:end"


def ensure_handoff_ignore(root: Path) -> bool:
    """Keep the managed block (LOCAL_ONLY) in root/.gitignore, and LOCAL_EXCLUDE in this Mac's .git/info/exclude.
    -> whether .gitignore changed. The repository's own rules stay as they are; the block is added at the end, or
    put back as devkit writes it. A file of the block that git tracks stays tracked: untracking it would commit its
    removal, and a Mac on an older devkit would commit it back on every sync."""
    _exclude_locally(root)
    f = root / ".gitignore"
    try:
        text = f.read_text()
    except FileNotFoundError:
        text = ""
    block = "\n".join([IGNORE_START, *("/" + name for name in LOCAL_ONLY), IGNORE_END])
    if IGNORE_START in text and IGNORE_END in text.split(IGNORE_START, 1)[1]:
        pre, rest = text.split(IGNORE_START, 1)
        new = pre + block + rest.split(IGNORE_END, 1)[1]
    else:
        new = text + ("\n" if text and not text.endswith("\n") else "") + block + "\n"
    return write_if_changed(f, new)


def _exclude_locally(root: Path) -> None:
    f = root / ".git" / "info" / "exclude"
    try:
        text = f.read_text() if f.exists() else ""
        if LOCAL_EXCLUDE not in text.splitlines() and (root / ".git").is_dir():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text + ("\n" if text and not text.endswith("\n") else "") + LOCAL_EXCLUDE + "\n")
    except OSError:
        pass  # without it, a leftover is only a change dev gc removes within the day


def write_outputs(reg: dict) -> list:
    """Write the notes, the initiatives' task blocks and the generated maps of the handoff repository. -> the files
    that changed. Holds the notes lock (a caller may hold it already); [] while another process keeps it. A file that
    cannot be written (a read-only folder, a full disk) is left as it is and named once on stderr; every other file
    is still written, and the sync goes on to commit and push what this Mac has."""
    with notes_lock(_note_wait()) as got:
        return _write_outputs(reg) if got else []


def _write_outputs(reg: dict) -> list:
    changed, unwritten = [], []

    def write(name: str, writer) -> None:  # one file: written, unchanged, or named in the warning
        try:
            if writer():
                changed.append(name)
        except OSError as e:
            unwritten.append((name, e))
    try:
        HANDOFF.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        unwritten.append((tilde(HANDOFF), e))
    if (HANDOFF / ".git").exists():
        write(".gitignore", lambda: ensure_handoff_ignore(HANDOFF))
    for p in reg["projects"]:
        write(p["note"], lambda p=p: update_note(p))
    write("TASKS.md", lambda: write_generated(HANDOFF / "TASKS.md", render_tasks(reg) + "\n"))
    write("ACTIVITY.md", lambda: write_generated(HANDOFF / "ACTIVITY.md", render_activity(reg) + "\n"))
    for i in reg.get("initiatives") or []:  # initiatives get the same generated task block as projects
        f = HANDOFF / i["note"]
        try:
            txt = f.read_text()
        except OSError:
            continue
        block = render_tasks_block(f"initiatives/{i['id']}")
        if TASKS_START in txt and TASKS_END in txt:
            pre, rest = txt.split(TASKS_START, 1)
            new_txt = pre + block + rest.split(TASKS_END, 1)[1]
        else:
            new_txt = _with_tasks_block(txt, block)
            if new_txt is None:
                continue
        write(i["note"], lambda f=f, new_txt=new_txt: write_generated(f, new_txt))
    cache = core.registry_cache()
    old = read_json(cache, {}) or {}  # this Mac's own map only: never the handoff copy an older devkit wrote
    strip = lambda r: {k: v for k, v in r.items() if k != "generated"}  # noqa: E731
    if strip(old) != strip(json.loads(json.dumps(reg))):
        # the cache, in devkit's state folder, keeps every change (its readers want this Mac's latest map); the shared
        # view only a real one

        try:  # not a file of the handoff repository: never one of the files the sync reports as changed
            cache.parent.mkdir(parents=True, exist_ok=True)
            write_if_changed(cache, json.dumps(reg, indent=1, sort_keys=False) + "\n")
        except OSError as e:
            unwritten.append((tilde(cache), e))
        write("PROJECTS.md", lambda: write_generated(HANDOFF / "PROJECTS.md", render_map(reg) + "\n"))
    if unwritten:
        _say_unwritten(unwritten)
    return changed


def _say_unwritten(unwritten: list) -> None:
    """Name the files write_outputs could not write, once: how many, the first and its reason, and the repair."""
    from . import ui
    name, e = unwritten[0]
    more = f" and {len(unwritten) - 1} more" if len(unwritten) > 1 else ""
    ui.warn(f"handoff repository: {len(unwritten)} file(s) could not be written ({name}{more}: "
            f"{getattr(e, 'strerror', None) or e}), so they keep their last version. Make {tilde(HANDOFF)} and "
            f"{tilde(STATE)} writable and free space on their disk; the next dev sync writes them.")
