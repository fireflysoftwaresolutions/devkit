# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Disk use on this Mac and the plan to free it.

`dev du` measures each project on this Mac (its main checkout, managed worktrees, Claude Code and Codex worktrees and
copies outside the layout, with their largest ignored folders found by measuring), Colima and Docker, and the agents'
data and caches. It saves the measurement with its time and ends with a plan ranked by the space each item frees.

`dev free <n>` deletes plan item n only when the plan the developer saw is still the current one; it lists what goes,
asks once, checks safety again at that moment (changes, commits not pushed, a program using the folder), never
touches Docker volumes, and records every deletion in the audit trail. `dev gc` is the same command under its old
name. Deletion reuses gc's engine: `git worktree remove` through gc.remove_worktree, and only folders git ignores.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import core, gc, registry, ui

MIN_FOLDER_KB = 50 * 1024      # folders under 50 MB are not listed
MIN_ITEM_KB = 100 * 1024       # plan items under 100 MB are left out
SMALL_PROJECT_KB = 100 * 1024  # projects under 100 MB get one line per kind of checkout
AUTO_REFRESH_S = 12 * 3600     # an older measurement is taken again before it is shown
SAME_SIZE = 0.10               # a plan item whose size moved less than this is the same item
WORKERS = 4

DEPS = {"node_modules", ".venv", "venv", ".pnpm-store", "bower_components", ".bundle", "Pods", "jspm_packages",
        ".yarn"}
BUILD = {"dist", "build", "target", "out", ".next", ".nuxt", ".output", ".svelte-kit", "DerivedData", ".build",
         "storybook-static", "_build", ".vercel", ".expo"}
CACHES = {".cache", ".turbo", ".parcel-cache", ".pytest_cache", ".mypy_cache", ".ruff_cache", "__pycache__",
          ".gradle", ".angular", ".nx", "coverage", ".tox", ".nox", ".hypothesis", ".sass-cache", ".eslintcache"}
KIND = {"build": "build output", "deps": "dependencies", "cache": "caches", "other": "other ignored files"}
LOCATION = {"canonical": "worktree", "claude": "claude", "codex": "codex", "temp": "temp", "stray": "copy"}
GROUP = {"worktree": "Worktrees", "claude": "Claude Code worktrees", "codex": "Codex worktrees",
         "temp": "Temporary worktrees", "copy": "Copies outside the layout"}
IMAGES = {"semgrep": "security scanner", "osv-scanner": "security scanner", "trivy": "security scanner",
          "gitleaks": "secret scanner", "zizmor": "workflow scanner"}
CODEX_PARTS = {"plugins": "Codex's plugins", "vendor_imports": "Codex's imported tools", "cache": "Codex's cache",
               "log": "Codex's logs", "logs": "Codex's logs", "sqlite": "Codex's databases"}


def cache_file() -> Path:
    return core.STATE / "cache" / "disk.json"


def seen_file() -> Path:
    return core.STATE / "cache" / "disk-seen.json"


def _disk_usage():
    """(total KB, free KB) of the volume that holds the home folder."""
    u = shutil.disk_usage(str(core.HOME))
    return u.total // 1024, u.free // 1024


def _processes() -> list:
    """The command line of every process, to see whether a tool that owns a cache is running."""
    return core.sh(["ps", "-axo", "command="], timeout=10)[1].splitlines()


# --------------------------------------------------------------------------- measuring: folders and checkouts


def du_many(paths, timeout=900) -> dict:
    """{path: KB} for many folders, with one du process per hundred folders."""
    out, paths = {}, list(paths)
    for i in range(0, len(paths), 100):
        _, text, _ = core.sh(["du", "-sk", *paths[i:i + 100]], timeout=timeout)
        for ln in text.splitlines():
            kb, _, p = ln.partition("\t")
            if kb.strip().isdigit():
                out[p] = int(kb)
    return out


def classify(full: str) -> str:
    """What an ignored folder is: deps, build, cache or other. Names first, then contents: a virtual environment is
    known by its pyvenv.cfg and a cache by the CACHEDIR.TAG that cargo, pytest and others write."""
    name = os.path.basename(full)
    if name in DEPS or os.path.exists(os.path.join(full, "pyvenv.cfg")) or (
            name == "vendor" and os.path.exists(os.path.join(os.path.dirname(full), "composer.json"))):
        return "deps"
    if name in BUILD:
        return "build"
    if name in CACHES or os.path.exists(os.path.join(full, "CACHEDIR.TAG")):
        return "cache"
    return "other"


def ignored_folders(path: str, skip=()) -> list:
    """The folders git ignores in a checkout, at any depth, measured and classified, largest first: every build
    folder (dev free deletes them all) and the others from MIN_FOLDER_KB up. `skip`: nested checkouts."""
    rc, out, _ = core.git(path, "status", "--ignored", "--porcelain", "-z", "--untracked-files=normal", timeout=180)
    if rc != 0:
        return []
    skip = [core.real(s) for s in skip]
    rels = []
    for entry in out.split("\0"):
        if not (entry.startswith("!! ") and entry.endswith("/")):
            continue
        rel = entry[3:].rstrip("/")
        full = os.path.join(path, rel)
        rf = core.real(full)
        if os.path.islink(full) or not os.path.isdir(full) or any(
                rf == s or rf.startswith(s + "/") or s.startswith(rf + "/") for s in skip):
            continue
        rels.append(rel)
    sizes = du_many(os.path.join(path, r) for r in rels)
    found = []
    for rel in rels:
        full = os.path.join(path, rel)
        kb, kind = sizes.get(full), classify(full)
        if kb is None or (kind != "build" and kb < MIN_FOLDER_KB):
            continue
        f = {"rel": rel, "kb": kb, "kind": kind}
        if kind == "build" and os.path.basename(rel) == "target" and os.path.exists(
                os.path.join(os.path.dirname(full), "Cargo.toml")):
            f["rust"] = True
        found.append(f)
    return sorted(found, key=lambda f: -f["kb"])


def _merged(kind: str, info: dict, has_remote: bool) -> bool:
    # its pull request, or the registry's merge test (registry.merge_states: an ancestor of origin/<default>, its own
    # merged pull request, or merged by content)
    pr = info.get("pr") or None
    return kind != "main" and has_remote and (bool(pr and pr.get("state") in ("MERGED", "CLOSED"))
                                              or info.get("ahead_default") == 0
                                              or info.get("merged") in ("ancestor", "pr", "content"))


def _checkout(kind: str, info: dict, kb, folders: list, has_remote: bool, held: str = "",
              on_remote: bool = False) -> dict:
    # unpushed: only the commits with no equivalent in origin/<default> (registry.unpushed_work); held: why
    # gc.remove_worktree keeps a merged checkout for its ignored files (gc.ignored_hold), or ""; on_remote: its
    # branch is on origin, so it stays there when the worktree goes
    pr = info.get("pr") or None
    how = info.get("merged")
    merged = _merged(kind, info, has_remote)
    return {"kind": kind, "path": info["path"], "name": os.path.basename(info["path"]), "kb": kb or 0,
            "branch": info.get("branch"), "pr": {"number": pr["number"], "state": pr["state"]} if pr else None,
            "merged": merged, "how": how if merged else None, "ahead_default": info.get("ahead_default") or 0,
            "merged_pr": info.get("merged_pr") if merged and how == "pr" else None,
            "unpushed": registry.unpushed_work(info),
            "modified": info.get("modified") or 0, "untracked": info.get("untracked") or 0,
            "active": bool(info.get("active")), "locked": bool(info.get("locked")),
            "last_activity": info.get("last_activity") or 0, "folders": folders, "held": held if merged else "",
            "on_remote": on_remote}


def measure_projects(reg: dict, workers: int = WORKERS):
    """-> (the projects on this Mac with their checkouts measured, largest first; how many are only in the
    portfolio). Only local projects are measured."""
    here, away = registry.split_local(reg.get("projects") or [])
    amap = registry.alias_map(reg.get("projects") or [])
    jobs = []
    for i, p in enumerate(here):
        nested = [w["path"] for w in p.get("worktrees") or [] if w.get("path")]
        if p.get("path") and os.path.isdir(p["path"]):
            jobs.append((i, "main", dict(p.get("main") or {}, path=p["path"]), nested))
        for w in p.get("worktrees") or []:
            if not w.get("missing") and w.get("path") and os.path.isdir(w["path"]):
                jobs.append((i, LOCATION.get(w.get("location"), "copy"), w, []))

    def one(job):
        i, kind, info, nested = job
        kb = core.du_kb(info["path"], timeout=900, exclude="worktrees" if kind == "main" else None)
        removable = kind != "codex" and _merged(kind, info, bool(here[i].get("remote")))
        held = gc.ignored_hold(here[i]["path"], info["path"])[1] if removable else ""  # remove_worktree's own check
        on_remote = removable and bool(info.get("branch")) and core.git(
            here[i]["path"], "rev-parse", "--verify", "-q", f"refs/remotes/origin/{info['branch']}")[0] == 0
        return kb, ignored_folders(info["path"], nested), held, on_remote

    with concurrent.futures.ThreadPoolExecutor(max(1, workers)) as ex:
        results = list(ex.map(one, jobs))
    out = []
    for i, p in enumerate(here):
        has_remote = bool(p.get("remote"))
        cos = [_checkout(kind, info, kb, folders, has_remote, held, on_remote)
               for (j, kind, info, _), (kb, folders, held, on_remote) in zip(jobs, results) if j == i]
        order = ["main", "worktree", "claude", "codex", "temp", "copy"]
        cos.sort(key=lambda c: (order.index(c["kind"]), -c["kb"]) if c["kind"] != "main" else (0, 0))
        out.append({"id": p["id"], "alias": amap.get(p["id"], p["id"]), "name": p.get("name") or "",
                    "path": p.get("path"), "remote": has_remote, "github": p.get("github"),
                    "canonical_ok": p.get("canonical_ok", True), "default_branch": p.get("default_branch") or "main",
                    "kb": sum(c["kb"] for c in cos), "checkouts": cos})
    out.sort(key=lambda x: -x["kb"])
    try:  # the sizes dev ls shows: a side product that a full disk must not cost the measurement
        registry.remember_sizes({c["path"]: c["kb"] for p in out for c in p["checkouts"]})
    except OSError:
        pass
    return out, len(away)


# --------------------------------------------------------------------------- measuring: Colima and Docker


def docker_kb(s) -> int:
    """KB from Docker's decimal sizes: 2.472GB, 59.5MB, 22.6kB, 0B."""
    m = re.match(r"\s*([\d.]+)\s*([kKmMgGtT]?)[bB]", str(s or ""))
    if not m:
        return 0
    return int(float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6, "g": 1e9, "t": 1e12}[m.group(2).lower()] / 1024)


def _int(v) -> int:
    v = str(v or "").strip()
    return int(v) if v.isdigit() else 0


def _json_lines(text: str) -> list:
    out = []
    for ln in (text or "").splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return [x for x in out if isinstance(x, dict)]


def colima_home(home=None) -> Path:
    return Path(os.environ.get("COLIMA_HOME") or Path(home or core.HOME) / ".colima")


def colima_profiles() -> list:
    """[{"name", "status", "disk"}] from `colima list --json`, one per profile."""
    rc, out, _ = core.sh(["colima", "list", "--json"], timeout=20)
    return _json_lines(out) if rc == 0 else []


def colima_instance(profile: str) -> str:
    """The name of a Colima profile's virtual machine, its folders under `_lima` and its Docker context: colima for
    the default profile, colima-<profile> for the others."""
    return "colima" if profile in ("", "default") else f"colima-{profile}"


def _profile_paths(ch: Path, name: str) -> list:
    """A profile's own files in Colima's home: its virtual machine (the system disk), its data disk (Docker's images,
    containers and volumes; Colima 0.7 and later keep it apart) and its settings."""
    inst = colima_instance(name)
    return [ch / "_lima" / inst, ch / "_lima" / "_disks" / inst, ch / name]


def _vm_used_kb(name: str):
    """KB in use inside a running profile's virtual machine (`df` of Docker's disk and the system disk), or None
    when devkit cannot look inside."""
    rc, out, _ = core.sh(["colima", "ssh", "-p", name, "--", "df", "-k", "/var/lib/docker", "/"], timeout=30)
    used, seen = None, set()
    for ln in out.splitlines()[1:] if rc == 0 else []:
        parts = ln.split()
        if len(parts) >= 3 and parts[2].isdigit() and parts[0] not in seen:
            seen.add(parts[0])
            used = (used or 0) + int(parts[2])
    return used


LOW_DOCKER_KB = 5 * 1024 * 1024  # less free space than this on Docker's own disk, and containers soon fail to write


def docker_free_kb(name: str):
    """KB free on Docker's disk inside a running profile's virtual machine, or None when it does not answer."""
    rc, out, _ = core.sh(["colima", "ssh", "-p", name, "--", "df", "-k", "/var/lib/docker", "/"], timeout=15)
    for ln in out.splitlines()[1:] if rc == 0 else []:
        parts = ln.split()
        if len(parts) >= 6 and parts[5] == "/var/lib/docker" and parts[3].isdigit():
            return int(parts[3])
    return None


def running_profiles() -> list:
    return [str(p.get("name") or "default") for p in colima_profiles()
            if str(p.get("status", "")).lower() == "running"]


def docker_space_warning(name: str) -> str:
    """Why containers in a running profile are about to fail, and what to do, or "" while its disk has room."""
    flag = "" if name == "default" else f" -p {name}"
    free = docker_free_kb(name)
    if free is None:
        return (f"Colima's virtual machine ({name}) says it runs but does not answer: `colima restart{flag}` when "
                "nothing you need runs in it")
    if free >= LOW_DOCKER_KB:
        return ""
    return (f"Docker's disk ({name}) has {ui.size_text(free)} free: containers and Testcontainers fail with \"No space "
            "left on device\". See what to delete with `dev du`; `dev docker prune` removes stopped containers and the "
            "build cache")


_ANONYMOUS = re.compile(r"[0-9a-f]{64}")  # the name Docker gives a volume nobody named


def docker_endpoint() -> str:
    """Where the `docker` command sends its calls, as it resolves it itself: DOCKER_HOST, else DOCKER_CONTEXT, else the
    current context's endpoint. "" when it does not say."""
    rc, out, _ = core.sh(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], timeout=15)
    return out.strip() if rc == 0 else ""


def _on(endpoint: str) -> dict:
    """The environment that sends a `docker` call to this local socket, whatever the current context becomes."""
    return {**{k: v for k, v in core.GIT_ENV.items() if k != "DOCKER_CONTEXT"}, "DOCKER_HOST": endpoint}


def leftover_volumes(env=None) -> list:
    """The anonymous volumes no container uses: what a container that was removed without its volumes leaves, such as
    a crashed test run's -> [(name, KB)], the largest first. Docker does not record which project made one, nor what
    is in it. A volume with a name of its own is never one of them, whatever its labels say."""
    rc, out, _ = core.sh(["docker", "system", "df", "-v", "--format", "{{json .Volumes}}"], timeout=60, env=env)
    try:
        rows = core.load_json(out) if rc == 0 else []
    except ValueError:
        rows = []
    found = [(str(v.get("Name")), docker_kb(v.get("Size"))) for v in rows if isinstance(v, dict) and
             str(v.get("Links")) == "0" and "com.docker.volume.anonymous" in str(v.get("Labels") or "") and
             _ANONYMOUS.fullmatch(str(v.get("Name")))] \
        if isinstance(rows, list) else []
    return sorted(found, key=lambda x: -x[1])


def docker_status_notes() -> list:
    """What `dev docker status` adds: each running profile that is short of space, then the leftover volumes, which it
    only lists."""
    notes = [f"  {ui.WARN} {w}" for w in map(docker_space_warning, running_profiles()) if w]
    left = leftover_volumes()
    if left:
        notes.append(f"  {len(left)} anonymous volume{'s' if len(left) != 1 else ''} no container uses on "
                     f"{docker_endpoint() or 'a Docker that did not say where it is'}, "
                     f"{ui.size_text(sum(kb for _, kb in left))}: often what a stopped test run left. Docker does not "
                     "say whose each one is. `dev docker volumes` lists them all; to delete them, run "
                     "`dev docker volumes --delete` in your terminal:")
        notes += [f"    {name}  {ui.dim(ui.size_text(kb))}" for name, kb in left[:10]]
        if len(left) > 10:
            notes.append(f"    and {len(left) - 10} more")
    return notes


def _made(names: list, env=None) -> dict:
    """{name: when Docker made the volume, "2026-11-07 09:12"} for the names Docker answers for."""
    _, out, _ = core.sh(["docker", "volume", "inspect", *names], timeout=60, env=env)
    try:
        rows = core.load_json(out or "[]")
    except ValueError:
        rows = []
    return {str(v.get("Name")): str(v.get("CreatedAt") or "")[:16].replace("T", " ")
            for v in (rows if isinstance(rows, list) else []) if isinstance(v, dict)}


def cmd_volumes(a) -> int:
    """`dev docker volumes [--delete]`: the anonymous volumes no container uses (leftover_volumes), and with --delete,
    after the list, their deletion. Only the developer deletes them, in their own terminal, by typing what the
    question names: they can hold another project's data, and nothing brings one back. Only on this Mac: a Docker
    reached any other way than through a local socket (Colima's, Docker Desktop's) can be another machine, so nothing
    is deleted there, and every call goes to the socket the list named. Each volume goes by its name, without force,
    so Docker itself keeps one that a container took meanwhile."""
    if a.delete and not (core.set_by_developer() and sys.stdin.isatty()):
        ui.err("deleting Docker volumes is for the developer alone, in their own terminal: nothing was deleted. Give "
               "the developer this command: dev docker volumes --delete")
        return 2
    endpoint = docker_endpoint()
    where, local = endpoint or "a Docker that did not say where it is", endpoint.startswith("unix:///")
    if a.delete and not local:
        ui.err(f"docker talks to {where}, not to a local socket, so it can be another machine: nothing was deleted. "
               "Unset DOCKER_HOST or choose a local context (docker context use <name>), then run this again")
        return 1
    env = _on(endpoint) if local else None
    if core.sh(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=15, env=env)[0] != 0:
        ui.err(f"Docker does not answer on {where}. Start it first: dev docker up")
        return 1
    left = leftover_volumes(env)
    if not left:
        print(f"{ui.OK} no anonymous volume without a container on {where}")
        return 0
    n, made = len(left), _made([name for name, _ in left], env)
    what = _plural(n, "anonymous volume")
    print(f"{what} no container uses on {where}, {ui.size_text(sum(kb for _, kb in left))}. "
          "Often what a stopped test run left; Docker does not say which project made one.")
    for name, kb in left:
        print(f"  {name}  {ui.size_text(kb)}" + (f" · made {made[name]}" if made.get(name) else ""))
    if not a.delete:
        print("To delete them, the developer runs, in their own terminal: dev docker volumes --delete")
        return 0
    try:
        typed = input(f"Their data is gone for good. Type `delete {n}` to delete {'it' if n == 1 else 'them'} "
                      f"on {endpoint}: ")
    except EOFError:
        typed = ""
        print()
    if typed.strip() != f"delete {n}":
        print(f"{ui.WARN} nothing deleted")
        return 1
    from . import audit
    gone = 0
    for name, kb in left:
        rc, out, err = core.sh(["docker", "volume", "rm", name], timeout=60, env=env)
        gone += rc == 0
        audit.record("docker.volume-delete", name, ui.size_text(kb) if rc == 0 else f"kept: {(err or out)[-200:]}",
                     "ok" if rc == 0 else "failed")
        if rc != 0:
            print(f"  {ui.WARN} {name[:12]} stays: {(err or out)[-200:]}")
    print(f"{ui.OK if gone == n else ui.WARN} {gone} of {n} deleted; `dev docker trim` returns the space to macOS")
    return 0 if gone == n else 1


def docker_profile(running: list):
    """The running Colima profile the docker command talks to: the only one running, else the one DOCKER_HOST
    points at, else the one of Docker's current context; None when none of them says."""
    if len(running) < 2:
        return running[0] if running else None
    host = os.environ.get("DOCKER_HOST") or ""
    if host:
        return next((n for n in running if host.rstrip("/").endswith(f"/{n}/docker.sock")), None)
    ctx = core.sh(["docker", "context", "show"], timeout=10)[1].strip()
    return next((n for n in running if colima_instance(n) == ctx), None)


def colima_info(home=None):
    """Colima's disk on the Mac, each profile's own share of it, and what each running profile's virtual machine
    uses inside, or None when Colima is not set up. A stopped profile is not looked inside."""
    ch = colima_home(home)
    if not core.have("colima") or not ch.exists():
        return None
    listed = [(str(p.get("name") or "default"), str(p.get("status") or "unknown").lower(), int(p.get("disk") or 0))
              for p in colima_profiles()]
    paths = {name: [str(x) for x in _profile_paths(ch, name) if x.exists()] for name, _, _ in listed}
    sizes = du_many([x for xs in paths.values() for x in xs], timeout=300)
    profiles = [{"name": name, "status": status, "on_mac_kb": sum(sizes.get(x, 0) for x in paths[name]),
                 "logical_kb": disk_bytes // 1024, "vm_used_kb": _vm_used_kb(name) if status == "running" else None}
                for name, status, disk_bytes in listed]
    running = [p["name"] for p in profiles if p["status"] == "running"]
    used = [p["vm_used_kb"] for p in profiles if p["vm_used_kb"] is not None]
    return {"home": str(ch), "measured": time.time(), "on_mac_kb": core.du_kb(ch, timeout=120) or 0,
            "logical_kb": sum(p["logical_kb"] for p in profiles), "profiles": [p["name"] for p in profiles],
            "running": running, "vm_used_kb": sum(used) if used else None, "by_profile": profiles,
            "docker_profile": docker_profile(running)}


def docker_info():
    """What Docker holds (`docker system df`) and its images with whether a container uses them, or None when
    Docker is not installed; {"reachable": False} when it does not answer."""
    if not core.have("docker"):
        return None
    if core.sh(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=15)[0] != 0:
        return {"reachable": False}
    df = {}
    for row in _json_lines(core.sh(["docker", "system", "df", "--format", "{{json .}}"], timeout=60)[1]):
        key = {"Images": "images", "Containers": "containers", "Local Volumes": "volumes",
               "Build Cache": "build_cache"}.get(row.get("Type"))
        if key:
            df[key] = {"count": _int(row.get("TotalCount")), "active": _int(row.get("Active")),
                       "kb": docker_kb(row.get("Size")), "reclaimable_kb": docker_kb(row.get("Reclaimable"))}
    used_by = set(core.sh(["docker", "ps", "-a", "--format", "{{.Image}}"], timeout=30)[1].split())
    images = []
    for im in _json_lines(core.sh(["docker", "image", "ls", "--format", "{{json .}}"], timeout=60)[1]):
        repo, tag, iid = im.get("Repository") or "<none>", im.get("Tag") or "<none>", im.get("ID") or ""
        names = {repo, f"{repo}:{tag}", iid} | ({f"{repo}:latest"} if tag == "latest" else set())
        in_use = bool(names & used_by) or any(u and iid.startswith(u) for u in used_by) or \
            str(im.get("Containers") or "0") not in ("0", "N/A", "")
        images.append({"repo": repo, "tag": tag, "id": iid, "kb": docker_kb(im.get("Size")), "in_use": in_use})
    images.sort(key=lambda x: -x["kb"])
    total = sum(v["kb"] for v in df.values())
    return {"reachable": True, "df": df, "images": images, "total_kb": total}


# --------------------------------------------------------------------------- measuring: agent data and caches


def _env_path(name, default) -> Path:
    return Path(os.environ[name]) if os.environ.get(name) else Path(default)


def agent_data(home=None, tmp=None, dev_tmp=None) -> list:
    """The agents' data and the package caches, each with what it is, whether it is safe to clear, and the command
    of its own tool that clears it (None: devkit lists it but does not free it)."""
    home = Path(home or core.HOME)
    tmp = Path(tmp or core.real(os.environ.get("CLAUDE_CODE_TMPDIR", "/tmp")))
    claude, codex = home / ".claude", (core.CODEX_HOME if home == core.HOME else home / ".codex")
    rows = [
        ("brew", "Homebrew downloads", _env_path("HOMEBREW_CACHE", home / "Library" / "Caches" / "Homebrew"),
         "safe", "downloaded again when needed", ["brew", "cleanup", "--prune=all"],
         "Downloaded again if you reinstall an old version."),
        ("claude-temp", "Claude Code temp files", tmp / f"claude-{os.getuid()}", "safe",
         "macOS empties it at restart", None, None),
        ("playwright", "Playwright browsers",
         _env_path("PLAYWRIGHT_BROWSERS_PATH", home / "Library" / "Caches" / "ms-playwright"), "safe",
         "browser tests download them again", ["npx", "--yes", "playwright", "uninstall", "--all"],
         "Browser tests download them again ({size})."),
        ("claude-chats", "Claude Code chats", claude / "projects", "keep", "your chat history, used to resume",
         None, None),
        ("codex-chats", "Codex chats", codex / "sessions", "keep", "your Codex chat history, used to resume",
         None, None),
        ("codex", "Codex app data", codex, "keep", "Codex's settings and tools", None, None),
        ("npm", "npm cache", home / ".npm", "safe", "downloaded again when needed",
         ["npm", "cache", "clean", "--force"], "npm downloads packages again when needed."),
        ("pnpm", "pnpm store", _env_path("PNPM_STORE_DIR", home / "Library" / "pnpm" / "store"), "safe",
         "packages no project uses are downloaded again when needed", ["pnpm", "store", "prune"],
         "Removes the packages no project uses; pnpm downloads them again when needed."),
        ("uv", "uv cache", _env_path("UV_CACHE_DIR", home / ".cache" / "uv"), "safe", "downloaded again when needed",
         ["uv", "cache", "clean"], "uv downloads packages again when needed."),
        ("devkit-tmp", "devkit scratch files", Path(dev_tmp or core.TMP_ROOT), "safe",
         "when no agent session is running", None, None),
    ]
    rows = [r for r in rows if r[2].exists()]

    def size(r):
        if r[0] == "codex":  # its chats and worktrees are counted on their own rows
            return core.du_kb(r[2], timeout=300, exclude="sessions") or 0
        return core.du_kb(r[2], timeout=300) or 0

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
        sizes = list(ex.map(size, rows))
    out = []
    for (key, label, path, safety, why, cmd, risk), kb in zip(rows, sizes):
        if key == "codex":
            kb = max(0, kb - (core.du_kb(path / "worktrees", timeout=120) or 0 if (path / "worktrees").exists() else 0))
            part = _largest_part(path, {"sessions", "worktrees"})
            if part and part[1] >= kb * 0.3:
                why = f"{ui.size_text(part[1])} of it is {CODEX_PARTS.get(part[0], 'its ' + part[0] + ' folder')}"
        if key == "devkit-tmp":
            copies = [(n, k) for n, k in _parts(path) if n.startswith("devkit-prove-")]
            if copies:
                why = (f"{ui.size_text(sum(k for _, k in copies))} of it is {len(copies)} "
                       f"cop{'y' if len(copies) == 1 else 'ies'} dev test prove left (devkit-prove-*): the next "
                       "dev test prove removes those older than a day whose run has ended")
        out.append({"key": key, "label": label, "path": str(path), "kb": kb, "safety": safety, "why": why,
                    "cmd": cmd, "risk": risk})
    return sorted(out, key=lambda r: -r["kb"])


def _parts(path: Path) -> list:
    """The folders right under `path` with their sizes -> [(name, kb)]."""
    _, text, _ = core.sh(["du", "-k", "-d", "1", str(path)], timeout=120)
    parts = []
    for ln in text.splitlines():
        kb, _, p = ln.partition("\t")
        if kb.isdigit() and p != str(path):
            parts.append((os.path.basename(p), int(kb)))
    return parts


def _largest_part(path: Path, leave_out: set):
    parts = [(name, kb) for name, kb in _parts(path) if name not in leave_out]
    return max(parts, key=lambda x: x[1]) if parts else None


# --------------------------------------------------------------------------- the plan


def _plural(n: int, word: str, many: str = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def _changed(c: dict) -> int:
    return (c.get("modified") or 0) + (c.get("untracked") or 0)


def blocker_from(c: dict):
    """Why a checkout may hold work (measured), or None: a program in it, changed files, commits not pushed, ignored
    files gc.remove_worktree would keep it for."""
    n = _changed(c)
    if c.get("active"):
        return f"a program is working in {c['name']}. Close it first."
    if n:
        return f"{c['name']} has {_plural(n, 'changed file')}. Commit or discard {'it' if n == 1 else 'them'} first."
    if c.get("unpushed"):
        k = c["unpushed"]
        return (f"{c['name']} has {_plural(k, 'commit')} that {'is' if k == 1 else 'are'} not pushed. "
                f"Push {'it' if k == 1 else 'them'} first.")
    if c.get("held"):
        return f"{c['name']} stays: {c['held']}."
    return None


def _rebuilt_what(kinds: set) -> str:
    """The words for the folders a tool fills again, by their kinds: "Dependencies and caches", "Regenerable build
    output"."""
    words = [w for k, w in (("deps", "dependencies"), ("cache", "caches"), ("build", "regenerable build output"))
             if k in kinds] or ["regenerable build output"]
    text = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    return text[:1].upper() + text[1:]


def _build_items(p: dict, c: dict) -> list:
    """A checkout's build output, dependencies and caches as plan items. What a tool fills again (gc.tool_owned:
    node_modules, .venv, __pycache__, .next, DerivedData, …) is safe. Generic output names (dist, build, target, out,
    .output) can hold files no build step wrote, so they are their own item, check first, naming each folder with its
    size: only its number frees it, never dev free --safe."""
    folders = [f for f in c["folders"]
               if f["kind"] == "build" or gc.tool_owned(os.path.join(c["path"], f["rel"]))]
    where = {"main": f"{p['alias']}'s main checkout", "copy": f"the {c['name']} copy",
             "claude": f"the Claude Code worktree {c['name']}", "codex": f"the Codex worktree {c['name']}"}.get(
        c["kind"], f"the {c['name']} worktree")
    n = _changed(c)
    stay = f" Your {_plural(n, 'changed file')} stay." if n else ""
    busy = f"a program is working in {c['name']}. Close it first." if c["active"] else ""
    rebuilt = [f for f in folders if gc.tool_owned(os.path.join(c["path"], f["rel"]))]
    other = [f for f in folders if f not in rebuilt]
    shown = ", ".join(f"{ui.short_path(f['rel'], 40)} ({ui.size_text(f['kb'])})" for f in other[:5]) + (
        f" and {len(other) - 5} more" if len(other) > 5 else "")
    rust = " Cargo builds the Rust part again in a few minutes." if any(f.get("rust") for f in other) else ""
    check = f"No tool is known to fill {shown} again, and people keep files there too: look inside first."
    kinds = {f["kind"] for f in rebuilt}
    again = "Rebuilt by the next build." if kinds == {"build"} else \
        "A tool fills them again when it next runs (an install or a build)."
    items = []
    for key, what, fs, safety, risk in (
            ("build", f"Build output in {where}", other, "check first", f"{check}{rust}{stay}"),
            ("build-rebuilt", f"{_rebuilt_what(kinds)} in {where}", rebuilt, "safe", f"{again}{stay}")):
        if fs:
            kb = sum(f["kb"] for f in fs)
            items.append({"key": f"{key}:{c['path']}", "kind": "build", "kb": kb, "what": what,
                          "safety": "check first" if busy else safety, "risk": busy or risk, "runs": None,
                          "project": p["alias"],
                          "targets": [{"path": c["path"], "name": c["name"], "folders": [f["rel"] for f in fs],
                                       "kb": kb}]})
    return items


def _removal(p: dict, c: dict) -> dict:
    return {"path": c["path"], "name": c["name"], "kb": c["kb"], "main": p["path"], "branch": c.get("branch"),
            "github": p.get("github"), "pr": c.get("pr"), "default": p.get("default_branch")}


def _project_items(p: dict) -> list:
    items, groups = [], {}
    for c in p["checkouts"]:
        if c["kind"] == "main":
            if not c["active"]:
                items += _build_items(p, c)
            continue
        removable = c["merged"] and c["kind"] not in ("codex",) and not c["locked"]
        if not removable:
            if c["kind"] != "codex":
                items += _build_items(p, c)
            continue
        if c["kind"] == "copy":
            why = blocker_from(c)
            pr = c.get("pr")
            risk = (f"PR {pr['number']} is {pr['state'].lower()}; its branch stays on GitHub." if pr and p.get("github")
                    else f"PR {pr['number']} is {pr['state'].lower()}; its branch stays on the remote." if pr
                    else f"PR {c['merged_pr']} merged it into {p['default_branch']}." if c.get("how") == "pr"
                    else f"Its commits have an equivalent in {p['default_branch']} (merged by content)."
                    if c.get("how") == "content" else f"Its branch has no commits beyond {p['default_branch']}.")
            items.append({"key": f"copy:{c['path']}", "kind": "copy", "kb": c["kb"], "what": f"The {c['name']} copy",
                          "safety": "check first" if why else "safe", "risk": why or risk, "runs": None,
                          "project": p["alias"], "targets": [_removal(p, c)]})
            continue
        groups.setdefault((c["kind"], bool(blocker_from(c))), []).append(c)
    for (kind, blocked), cs in sorted(groups.items()):
        label = {"claude": "Claude Code worktree", "temp": "temporary worktree"}.get(kind, "worktree")
        what = f"{_plural(len(cs), label)} of {p['alias']}"
        if blocked:
            reasons = [blocker_from(c) for c in cs]
            risk = reasons[0] + (f" {_plural(len(reasons) - 1, 'other has', 'others have')} work too."
                                 if len(reasons) > 1 else "")
        else:
            risk = ("All merged into main, no changes." if len(cs) > 1 else "Merged into main, no changes.").replace(
                "main", p["default_branch"])
            risk += (" Their chats stay, but those sessions can't continue in these folders." if kind == "claude"
                     else " " + _branch_words(cs, p["default_branch"]))
        items.append({"key": f"worktrees:{kind}:{int(blocked)}:{p['path']}", "kind": "worktrees",
                      "kb": sum(c["kb"] for c in cs), "what": what, "safety": "check first" if blocked else "safe",
                      "risk": risk, "runs": None, "project": p["alias"], "targets": [_removal(p, c) for c in cs]})
    return items


def _branch_words(cs: list, default: str) -> str:
    """What happens to the branches of merged worktrees that go: one on origin stays there; one on no remote goes
    with its worktree (gc.remove_worktree deletes it, since the default branch has its changes)."""
    kept = sum(1 for c in cs if c.get("on_remote"))
    gone = len(cs) - kept
    if not gone:
        return "Its branch stays on the remote." if kept == 1 else "Their branches stay on the remote."
    goes = f"main has {'its' if gone == 1 else 'their'} changes.".replace("main", default)
    if not kept:
        return f"Its branch goes too: {goes}" if gone == 1 else f"Their branches go too: {goes}"
    return (f"{kept} of their branches {'stays' if kept == 1 else 'stay'} on the remote; "
            f"{'the other goes' if gone == 1 else f'the other {gone} go'} too: {goes}")


def profile_returnable_kb(p: dict, colima: dict, docker: dict):
    """Space freed inside a running profile's virtual machine that macOS has not got back: that profile's own disk
    on the Mac minus what its virtual machine uses (or, for the profile Docker talks to when devkit cannot look
    inside, minus what Docker reports). None for a stopped profile: its disk holds its own containers, images and
    volumes, not free space."""
    if p.get("status") != "running":
        return None
    used = p.get("vm_used_kb")
    if used is None and p.get("name") == colima.get("docker_profile") and (docker or {}).get("reachable"):
        used = docker.get("total_kb")
    return None if used is None else max(0, (p.get("on_mac_kb") or 0) - used)


def returnable_kb(colima: dict, docker: dict) -> int:
    """The space every running profile can return to macOS (the trim), in all."""
    if not colima:
        return 0
    return sum(profile_returnable_kb(p, colima, docker) or 0 for p in colima.get("by_profile") or [])


def settle_colima(colima: dict, docker: dict):
    """Each profile's space to return, or why it was not measured, then the sum: once Docker is measured too."""
    for p in colima.get("by_profile") or []:
        p["returnable_kb"] = profile_returnable_kb(p, colima, docker)
        p["not_measured"] = None if p["returnable_kb"] is not None else \
            p["status"] if p["status"] != "running" else "devkit could not look inside"
    colima["returnable_kb"] = returnable_kb(colima, docker)


def _names(names: list) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def plan(report: dict) -> list:
    """The reclaim plan: actions ranked by the space they free, numbered from 1, each with its safety, its risk and
    the command devkit runs. Items under MIN_ITEM_KB are left out; volumes and chats never appear."""
    items = []
    for p in report.get("projects") or []:
        items += _project_items(p)
    col, dock = report.get("colima"), report.get("docker") or {}
    profiles = (col or {}).get("by_profile") or []
    returning = [p for p in profiles if p.get("returnable_kb") is not None]
    if returning:
        names = [p["name"] for p in returning]
        where = "" if len(profiles) == 1 else \
            f" in Colima's {names[0]} profile" if len(names) == 1 else f" in Colima's {_names(names)} profiles"
        items.append({"key": "trim", "kind": "trim", "kb": col.get("returnable_kb") or 0,
                      "what": f"Return the free space{where} to macOS" if where else
                      "Return Colima's free space to macOS", "safety": "safe",
                      "risk": "Deletes nothing; Docker keeps running.", "runs": "dev docker trim", "project": None,
                      "targets": [{"path": col["home"], "profile": p["name"], "kb": p["returnable_kb"]}
                                  for p in returning]})
    for p in profiles:  # the default profile is the one dev docker up starts: it is never offered for deletion
        if p["status"] != "running" and p["name"] != "default":
            inst = colima_instance(p["name"])
            items.append({"key": f"profile:{p['name']}", "kind": "profile", "kb": p["on_mac_kb"],
                          "what": f"Colima profile {p['name']}, {p['status']}", "safety": "check first",
                          "risk": "Deleting it removes its virtual machine and every container, image and volume in "
                                  f"it, for good. To look first: colima start -p {p['name']}, then docker --context "
                                  f"{inst} ps -a and docker --context {inst} volume ls.",
                          "runs": None, "manual": f"colima delete -p {p['name']} --data", "project": None,
                          "targets": [{"path": col["home"], "profile": p["name"], "kb": p["on_mac_kb"]}]})
    if dock.get("reachable"):
        unused = [im for im in dock.get("images") or [] if not im["in_use"]]
        kb = sum(im["kb"] for im in unused)
        if unused:
            items.append({"key": "images", "kind": "images", "kb": kb,
                          "what": f"{_plural(len(unused), 'Docker image')}, "
                                  f"{'none' if len(unused) == len(dock['images']) else 'not'} in use",
                          "safety": "safe", "risk": f"A tool that uses them downloads them again ({ui.size_text(kb)}).",
                          "runs": "docker image prune -a -f, then the trim" if col else "docker image prune -a -f",
                          "project": None, "targets": [{"images": [im["repo"] for im in unused], "kb": kb}]})
        bc = (dock.get("df") or {}).get("build_cache") or {}
        if bc.get("reclaimable_kb"):
            items.append({"key": "builder", "kind": "builder", "kb": bc["reclaimable_kb"], "what": "Docker build cache",
                          "safety": "safe", "risk": "The next image build takes longer.",
                          "runs": "docker builder prune -a -f, then the trim" if col else "docker builder prune -a -f",
                          "project": None, "targets": [{"kb": bc["reclaimable_kb"]}]})
    for r in report.get("agent_data") or []:
        if r.get("cmd") and r["safety"] == "safe" and core.have(r["cmd"][0]):
            items.append({"key": f"cache:{r['key']}", "kind": "cache", "kb": r["kb"], "what": r["label"],
                          "safety": "safe", "risk": (r.get("risk") or "").replace("{size}", f"about {_approx(r['kb'])}"),
                          "runs": " ".join(r["cmd"]), "project": None,
                          "targets": [{"path": r["path"], "key": r["key"], "cmd": r["cmd"], "kb": r["kb"]}]})
    items = sorted((i for i in items if i["kb"] >= MIN_ITEM_KB), key=lambda i: -i["kb"])
    for n, i in enumerate(items, 1):
        i["n"] = n
    return items


def measure(reg: dict, home=None, tmp=None, now=None) -> dict:
    """Measure everything `dev du` shows and build the plan. -> the report (not saved)."""
    with concurrent.futures.ThreadPoolExecutor(3) as ex:
        projects = ex.submit(measure_projects, reg)
        colima = ex.submit(colima_info, home)
        docker = ex.submit(docker_info)
        agents = ex.submit(agent_data, home, tmp)
        (projs, away), col, dock, data = projects.result(), colima.result(), docker.result(), agents.result()
    if col:
        settle_colima(col, dock)
    report = {"version": 1, "measured": now or time.time(), "projects": projs, "portfolio_only": away,
              "colima": col, "docker": dock, "agent_data": data, "freed": {}}
    report["plan"] = plan(report)
    return report


def _write(path: Path, text: str) -> str:
    """Write one of dev du's records in one step (core.replace_text) -> "" when written, else why not, such as "No
    space left on device"."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        core.replace_text(path, text)
        return ""
    except OSError as e:
        return e.strerror or str(e)


def _forget(path: Path) -> bool:
    """Remove a record that is older than what the person sees -> whether it is gone. Removing needs no space."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def save(report: dict) -> str:
    """Save the measurement -> "" when saved, else what to tell the person. When it cannot be saved (a full disk),
    the one saved before goes: dev free then measures again and deletes only when that plan is still the one the
    person saw (mark_seen), so a number never means an item of an older plan."""
    why = _write(cache_file(), json.dumps({k: v for k, v in report.items() if k != "unsaved"}))
    if not why:
        return ""
    tail = ("dev free measures again before it deletes anything." if _forget(cache_file()) else
            "The measurement it saved before is still there; dev free acts on it only while it is the plan you saw.")
    return (f"devkit could not save this measurement: {why}. {tail} Free a few MB by hand (empty the Trash, for "
            "example), then measure again: dev du --refresh")


def load():
    """The saved report, or None. A report saved before Colima was measured profile by profile counts as missing,
    so it is measured again rather than shown with one profile's numbers for all of them."""
    rep = core.read_json(cache_file(), None)
    if not (isinstance(rep, dict) and rep.get("version") == 1 and "plan" in rep):
        return None
    col = rep.get("colima")
    return None if isinstance(col, dict) and "by_profile" not in col else rep


def measure_now(refresh_prs: bool = False) -> dict:
    """Measure this Mac now and save it (the slow path: `--refresh`, the first run, or a stale cache). A measurement
    that could not be saved carries why in "unsaved", for the caller to say after the report."""
    if sys.stderr.isatty():
        print(ui.dim("  Measuring disk use on this Mac (a minute or two the first time)…"), file=sys.stderr)
    rep = measure(registry.build(with_prs=True, refresh_prs=refresh_prs, with_sizes=False))
    why = save(rep)
    if why:
        rep["unsaved"] = why
    return rep


# --------------------------------------------------------------------------- the plan the developer saw


def _signature(report: dict) -> list:
    return [[i["n"], i["key"], i["kb"]] for i in report.get("plan") or []]


def mark_seen(report: dict) -> str:
    """Remember the plan as the developer saw it: `dev free <n>` acts only on that plan. -> "" when remembered, else
    what to tell the person: dev free then deletes nothing until a plan is remembered."""
    why = _write(seen_file(), json.dumps({"measured": report.get("measured"), "shown": time.time(),
                                          "plan": _signature(report)}))
    if not why:
        return ""
    tail = ("dev free deletes nothing until it can." if _forget(seen_file()) else
            "It still remembers the plan you saw before, and dev free acts on that one: give it no numbers until "
            "devkit can remember this one.")
    return (f"devkit could not remember the plan you saw: {why}. {tail} Free a few MB by hand (empty the Trash, for "
            "example), then run dev du again")


def same_plan(seen, report: dict) -> bool:
    """The plan the developer saw is the current one: the same items in the same order, each about the same size."""
    if not isinstance(seen, dict):
        return False
    a, b = seen.get("plan") or [], _signature(report)
    if len(a) != len(b):
        return False
    for (n1, k1, kb1), (n2, k2, kb2) in zip(a, b):
        if n1 != n2 or k1 != k2 or abs((kb1 or 0) - (kb2 or 0)) > SAME_SIZE * max(kb1 or 0, kb2 or 0, 1):
            return False
    return True


# --------------------------------------------------------------------------- rendering (Sati's design)

LABEL_W, SIZE_W = 30, 7


def _approx(kb) -> str:
    """Whole numbers from 10 GB up (about 33 GB, 798 GB), else the usual size."""
    if kb and kb >= 10 * 1024 * 1024:
        return f"{int(round(kb / 1024 / 1024))} GB"
    return ui.size_text(kb or 0)


def _cmd(s: str) -> str:
    return ui.cyan(s)


def _row(label: str, kb, state: str, cols: int, indent: int = 2, flag: bool = False) -> list:
    """`  Label                    915 MB  state…` with the state wrapped under its own column."""
    text = ui.fit_cell(("! " if flag else "") + label, LABEL_W - indent - 1)
    head = " " * indent + text + " " * (LABEL_W - indent - len(text))
    if flag:  # the needs-you glyph, amber; it reads the same without color
        head = " " * indent + ui.amber("!") + head[indent + 1:]
    size = ui.size_text(kb).rjust(SIZE_W)
    lead = " " * (LABEL_W + SIZE_W + 2)
    pieces = ui.wrap(state, ui.text_width(cols) - len(lead) - 1) if state else [""]
    return [(head + size + "  " + pieces[0]).rstrip()] + [lead + x for x in pieces[1:]]


def _folders_text(folders: list, kinds: int = 2) -> str:
    by = {}
    for f in folders:
        by.setdefault(f["kind"], []).append(f)
    ranked = sorted(by.items(), key=lambda kv: -sum(f["kb"] for f in kv[1]))
    parts = []
    for kind, fs in ranked:
        total = sum(f["kb"] for f in fs)
        if total < MIN_FOLDER_KB or len(parts) >= kinds:
            continue
        big = [f for f in fs if f["kb"] >= MIN_FOLDER_KB][:3]
        inner = len(big) > 1 and big[0]["kb"] >= 1024 * 1024
        names = ", ".join(ui.short_path(f["rel"], 40) + (f" {ui.size_text(f['kb'])}" if inner else "") for f in big)
        parts.append(f"{KIND[kind]} {ui.size_text(total)}" + (f" ({names})" if names else ""))
    return " · ".join(parts)


def _activity(c: dict, now) -> str:
    return "in use" if c.get("active") else ui.rel_time(c.get("last_activity"), now)


def _changes_text(c: dict, always: bool) -> str:
    m, u = c.get("modified") or 0, c.get("untracked") or 0
    if m or u:
        return ", ".join(x for x in (_plural(m, "changed file") if m else "", _plural(u, "new file") if u else "") if x)
    return "no changes" if always else ""


def state_text(c: dict, p: dict, now=None) -> str:
    """The state of a checkout in plain words: branch or PR, what is not pushed, changes, last activity."""
    default = p.get("default_branch") or "main"
    pr = c.get("pr")
    parts = []
    if c["kind"] != "main" and pr and pr["state"] in ("MERGED", "CLOSED"):
        parts.append(f"PR {pr['number']} {pr['state'].lower()}")
    elif c["kind"] != "main" and c.get("merged"):
        parts.append(f"merged into {default}" + (" by content" if c.get("how") == "content" else
                                                 f" by PR {c['merged_pr']}" if c.get("how") == "pr" else ""))
    else:
        parts.append(ui.fit_cell(c["branch"], 32) if c.get("branch") else "not on a branch")
        if pr:
            parts.append(f"PR {pr['number']} {pr['state'].lower()}")
        elif c["kind"] != "main" and p.get("github"):
            parts.append("no PR")
    if c.get("unpushed"):
        parts.append(f"{c['unpushed']} to push")
    ch = _changes_text(c, always=c["kind"] != "main")
    if ch:
        parts.append(ch)
    parts.append(_activity(c, now))
    return ", ".join(parts)


def _group_where(kind: str, cs: list) -> str:
    if kind == "claude":
        return "in .claude/worktrees"
    if kind == "codex":
        return "in ~/.codex/worktrees, managed by the Codex app"
    if kind == "copy":
        parents = {os.path.dirname(c["path"]) for c in cs}
        return f"next to the project in {ui.short_path(parents.pop(), 32)}" if len(parents) == 1 \
            else "outside the layout"
    if kind == "worktree":
        return "in " + ui.tilde_path(core.WT_ROOT)
    return "in temporary folders"


def _project_lines(p: dict, cols: int, now) -> list:
    out = ["", ui.rule_title(f"{p['alias']} · {ui.size_text(p['kb'])}", cols)]
    small = p["kb"] < SMALL_PROJECT_KB
    main = next((c for c in p["checkouts"] if c["kind"] == "main"), None)
    if main:
        out += _with_folders(_row("Main checkout", main["kb"], state_text(main, p, now), cols), main, small, 4, cols)
    groups = {}
    for c in p["checkouts"]:
        if c["kind"] != "main":
            groups.setdefault(c["kind"], []).append(c)
    for kind in ("worktree", "claude", "codex", "temp", "copy"):
        cs = groups.get(kind)
        if not cs:
            continue
        total = sum(c["kb"] for c in cs)
        if small:
            names = ", ".join(c.get("branch") or c["name"] for c in cs)
            out += _row(GROUP[kind], total, names, cols, flag=kind == "copy")
            continue
        out += _row(GROUP[kind], total, _group_where(kind, cs), cols, flag=kind == "copy")
        for c in cs:
            out += _with_folders(_row(c["name"], c["kb"], state_text(c, p, now), cols, indent=4), c, False, 6, cols)
    copies = sum(c["kb"] for c in p["checkouts"] if c["kind"] != "main")
    if main and copies > 2 * max(main["kb"], 1) and not small:
        why = "Why so big: each worktree and copy is a full checkout with its own build output and dependencies."
        seen = {}
        for c in p["checkouts"]:
            for f in c["folders"]:
                if f["kind"] == "build" and f["kb"] >= MIN_FOLDER_KB:
                    seen.setdefault(f["rel"], []).append(f["kb"])
        repeated = sorted(((max(v), k) for k, v in seen.items() if len(v) > 1), reverse=True)
        if repeated:
            why += f" Its {repeated[0][1]} folder alone takes up to {ui.size_text(repeated[0][0])} in each " \
                   f"checkout that built it."
        layout = not p.get("canonical_ok", True) or any(c["kind"] == "copy" for c in p["checkouts"])
        if layout and p.get("path"):
            why += " Fix the layout, copies included:"
        out += ui.para(why, cols)
        if layout and p.get("path"):
            out.append("  " + _cmd(f"dev adopt {ui.tilde_path(p['path'])}"))
    return out


def _with_folders(lines: list, c: dict, small: bool, indent: int, cols: int) -> list:
    if small:
        return lines
    ft = _folders_text(c["folders"])
    if not ft:
        return lines
    width = ui.text_width(cols) - 1
    if len(lines) == 1 and ui.visible_len(lines[0]) + 3 + len(ft) <= width and cols >= 100:
        return [lines[0] + "  " + ui.dim(ft)]
    return lines + [ui.dim(x) for x in ui.para(ft, cols, indent=indent)]


def _profile_state(p: dict) -> str:
    """A profile's row: its status, how big its disk can grow, and what devkit measured inside it."""
    s = p["status"] + (f", can grow to {_approx(p['logical_kb'])}" if p.get("logical_kb") else "")
    if p.get("returnable_kb") is None:
        return s + f" · not measured: {p.get('not_measured') or p['status']}"
    if p.get("vm_used_kb") is not None:
        s += f" · {ui.size_text(p['vm_used_kb'])} used inside"
    return s + f" · {ui.size_text(p['returnable_kb'])} to return to macOS"


def _items_text(ns: list) -> str:
    return f"plan item {ns[0]}" if len(ns) == 1 else f"plan items {_names([str(n) for n in ns])}"


def _colima_lines(rep: dict, cols: int, plan_n: dict, now=None) -> list:
    """Colima's section. `plan_n`: the number of each plan item the plan shows, by key; a freed item is not in it."""
    col, dock = rep.get("colima"), rep.get("docker") or {}
    if not col:
        return []
    profiles = col.get("by_profile") or []
    by_name = {p["name"]: p for p in profiles}
    out = ["", ui.rule_title(f"Colima, the program that runs Docker · {ui.size_text(col['on_mac_kb'])}", cols)]
    if len(profiles) > 1:
        text = (f"Colima keeps Docker in small Linux virtual machines, one for each of its {len(profiles)} profiles. "
                f"Each profile's disk is a file that grows up to its own limit; together they take "
                f"{ui.size_text(col['on_mac_kb'])} on your Mac.")
    else:
        text = "Colima keeps Docker in a small Linux virtual machine. Its disk is one file"
        text += (f" that can grow to {_approx(col['logical_kb'])}; today it takes {ui.size_text(col['on_mac_kb'])} "
                 f"on your Mac." if col.get("logical_kb") else
                 f"; today it takes {ui.size_text(col['on_mac_kb'])} on your Mac.")
    rel = ui.rel_time(col.get("measured") or rep.get("measured"), now)
    if rel != "now":
        text += f" Measured {rel}: dev du --refresh measures every profile and Docker again."
    out += ui.para(text, cols)
    if len(profiles) > 1:
        for p in profiles:
            out += _row(p["name"], p["on_mac_kb"], _profile_state(p), cols, indent=4)
    stopped = [p for p in profiles if p["status"] != "running"]
    deletable = sorted(plan_n[k] for k in (f"profile:{p['name']}" for p in stopped) if k in plan_n)
    stopped_text = ""
    if stopped and len(profiles) > 1:
        stopped_text = (("Stopped profiles were not" if len(stopped) > 1 else
                         f"The {stopped[0]['name']} profile was not") +
                        " measured inside: a stopped profile's disk holds its own containers, images and volumes, "
                        "not free space.")
        if deletable:
            stopped_text += f" If you no longer need one, deleting it frees its disk ({_items_text(deletable)})."
    if not col.get("running"):
        out += ui.para(("No Colima profile is running, so devkit can't look inside any of them." if len(profiles) > 1
                        else "Colima is not running, so devkit can't look inside it.") + " Start it to measure:", cols)
        out.append("  " + _cmd("dev docker up"))
        return out + (ui.para(stopped_text, cols) if stopped_text else [])
    lines = []
    if dock.get("reachable"):
        df = dock.get("df") or {}
        imgs = dock.get("images") or []
        busy = sum(1 for im in imgs if im["in_use"])
        own = by_name.get(col.get("docker_profile") or "") or {}
        only = " only" if dock["total_kb"] < (own.get("on_mac_kb") or col["on_mac_kb"]) / 2 else ""
        who = "Docker" if len(profiles) < 2 else f"Docker in the {own['name']} profile" if own else \
            "Docker, in the profile the docker command talks to,"
        s = f"{who} holds{only} {ui.size_text(dock['total_kb'])}" + (" in it" if len(profiles) < 2 else "") + \
            f": {_plural(len(imgs), 'image')}"
        s += ", none in use" if imgs and not busy else f", {busy} in use" if imgs else ""
        empty = [w for k, w in (("containers", "containers"), ("volumes", "volumes"), ("build_cache", "build cache"))
                 if not (df.get(k) or {}).get("count") and not (df.get(k) or {}).get("kb")]
        full = [f"{_plural(df[k]['count'], w[:-1] if w.endswith('s') else w, w)} ({ui.size_text(df[k]['kb'])})"
                for k, w in (("containers", "containers"), ("volumes", "volumes"), ("build_cache", "build cache"))
                if (df.get(k) or {}).get("count") or (df.get(k) or {}).get("kb")]
        if full:
            s += ", " + ", ".join(full)
        if empty:
            s += ", and no " + (" or ".join([", ".join(empty[:-1]), empty[-1]]) if len(empty) > 1 else empty[0])
        lines.append(s + ".")
        vol = df.get("volumes") or {}
        if vol.get("count"):
            lines.append(f"Volumes hold your containers' data ({ui.size_text(vol['kb'])}); devkit never deletes them.")
    ret = col.get("returnable_kb") or 0
    returning = [p["name"] for p in profiles if p.get("returnable_kb")]
    if ret >= MIN_ITEM_KB:
        where = "" if len(profiles) < 2 else f" in the {returning[0]} profile" if len(returning) == 1 else \
            f" in the {_names(returning)} profiles"
        s = (f"About {_approx(ret)} more{where} is space Docker already freed in the virtual machine, which macOS "
             f"has not got back. ")
        trim = next((i for i in rep.get("plan") or [] if i["key"] == "trim"), None)
        done = trim and (rep.get("freed") or {}).get(str(trim["n"]))
        if done:
            s += (f"dev free ran the trim after this measurement and macOS got back {ui.size_text(done.get('kb'))}: "
                  f"dev du --refresh measures again.")
        else:
            s += "Returning it deletes nothing" + (f" ({_items_text([plan_n['trim']])})." if "trim" in plan_n else ".")
        lines.append(s)
    if stopped_text:
        lines.append(stopped_text)
    out += ui.para(" ".join(lines), cols) if lines else []
    out += _image_lines(dock.get("images") or [], cols)
    return out


def _image_lines(images: list, cols: int) -> list:
    out, small = [], []
    for im in images:
        if im["kb"] < MIN_FOLDER_KB:
            small.append(im)
            continue
        kind = next((v for k, v in IMAGES.items() if k in im["repo"]), "image")
        out += _row(im["repo"], im["kb"], f"{kind}, {'in use' if im['in_use'] else 'not in use'}", cols, indent=4)
    if small:
        names = ", ".join(dict.fromkeys(im["repo"] for im in small))
        use = "in use" if all(im["in_use"] for im in small) else "not in use" if not any(
            im["in_use"] for im in small) else "some in use"
        out += _row(names, sum(im["kb"] for im in small), f"small images, {use}", cols, indent=4)
    return out


def _agent_lines(rep: dict, cols: int) -> list:
    rows = [r for r in rep.get("agent_data") or [] if r["kb"] >= MIN_FOLDER_KB // 5]  # from 10 MB
    if not rows:
        return []
    out = ["", ui.rule_title(f"Agent data and caches · {ui.size_text(sum(r['kb'] for r in rows))}", cols)]
    for r in rows:
        why = r["why"]
        out += _row(r["label"], r["kb"], f"{r['safety']} {why}" if why.startswith("when ") else
                    f"{r['safety']}: {why}", cols)
    return out


def _where_lines(rep: dict, cols: int) -> list:
    rows = []
    if rep.get("colima"):
        rows.append(("Colima (runs Docker)", rep["colima"]["on_mac_kb"]))
    rows += [(p["alias"], p["kb"]) for p in rep.get("projects") or []]
    agents = sum(r["kb"] for r in rep.get("agent_data") or [])
    if agents:
        rows.append(("Agent data and caches", agents))
    rows.sort(key=lambda r: -r[1])
    if not rows:
        return []
    top = max(r[1] for r in rows) or 1
    cells = max(12, min(40, 24 + (cols - 80) * 16 // 40))
    out = ["", "  " + ui.bold("Where the space goes")]
    for label, kb in rows:
        out.append("  " + ui.fit_cell(label, 23).ljust(23) + ui.size_text(kb).rjust(SIZE_W) + "  " +
                   ui.bar(kb / top, cells))
    return out


def _plan_lines(rep: dict, cols: int, only=None) -> list:
    items = [i for i in rep.get("plan") or [] if str(i["n"]) not in (rep.get("freed") or {})]
    if only is not None:
        items = [i for i in items if i.get("project") == only]
    total = sum(i["kb"] for i in items)
    safe = sum(i["kb"] for i in items if i["safety"] == "safe")
    if not items:
        return ["", ui.rule_title("Plan to free space", cols)] + ui.para(
            "Nothing is safe to free right now. Measure again later:", cols) + ["  " + _cmd("dev du --refresh")]
    note = "all safe" if safe == total else f"{_approx(safe)} of it safe now"
    w = ui.text_width(cols)
    s_col = w - 16
    out = ["", ui.rule_title(f"Plan to free space · about {_approx(total)}, {note}", cols),
           ui.dim("     FREES    WHAT".ljust(s_col) + "SAFETY")]
    lead = " " * 14
    for i in items:
        what = ui.wrap(i["what"], s_col - 14 - 1)
        safety = ui.green(i["safety"]) if i["safety"] == "safe" else ui.amber(i["safety"])
        out.append(f"  {str(i['n']):<3}{ui.size_text(i['kb']):<9}" + what[0].ljust(s_col - 14) + safety)
        out += [lead + x for x in what[1:]]
        cmd = i.get("manual") or f"dev free {i['n']}"
        runs = "(run it yourself; dev free never does)" if i.get("manual") else \
            f"(runs {i['runs']})" if i.get("runs") else ""
        risk = ui.wrap(i["risk"][:1].upper() + i["risk"][1:], w - 14 - 1)
        tail = _cmd(cmd) + ("  " + ui.dim(runs) if runs else "")
        tail_len = len(cmd) + (2 + len(runs) if runs else 0)
        if cols >= 100 and len(risk) == 1 and 14 + len(risk[0]) + 3 + tail_len <= w - 1:
            out.append(lead + risk[0] + "   " + tail)
            continue
        out += [lead + x for x in risk]
        if runs and 14 + len(cmd) + 2 + len(runs) <= w - 1:
            gap = max(2, (w - 5) - 14 - len(cmd) - len(runs))
            out.append(lead + _cmd(cmd) + " " * gap + ui.dim(runs))
        else:
            out.append(lead + _cmd(cmd))
            if runs:
                out.append(lead + ui.dim(runs))
    out.append("")
    out += ui.para("Nothing has been deleted. dev free asks before it deletes anything and refuses folders with "
                   "changes that are not committed or not pushed. Free every safe item at once: dev free --safe. "
                   "Measure again: dev du --refresh", cols)
    return out


def _header(rep: dict, cols: int, now, disk) -> list:
    total, free_kb = disk or _disk_usage()
    rel = ui.rel_time(rep.get("measured"), now)
    out = ["", ui.rule_title(f"Disk use on this Mac · measured {'just now' if rel == 'now' else rel}", cols)]
    items = [i for i in rep.get("plan") or [] if str(i["n"]) not in (rep.get("freed") or {})]
    safe = sum(i["kb"] for i in items if i["safety"] == "safe")
    used = 1 - free_kb / max(total, 1)
    tail = (f"about {_approx(safe)} is safe to free: the plan at the end says how." if safe
            else "nothing is safe to free right now.")
    if used > 0.85:
        out.append("  " + ui.amber(f"Your Mac is almost full: {_approx(free_kb)} free of {_approx(total)}."))
        out += ui.para(tail[0].upper() + tail[1:], cols)
    elif used < 0.7:
        out += ui.para(f"Your Mac has {_approx(free_kb)} free of {_approx(total)}, so there is no rush. "
                       + (f"If you want space back, {tail}" if safe else tail[0].upper() + tail[1:]), cols)
    else:
        out += ui.para(f"Your Mac has {_approx(free_kb)} free of {_approx(total)}. {tail[0].upper() + tail[1:]}",
                       cols)
    freed = sum((v or {}).get("kb") or 0 for v in (rep.get("freed") or {}).values())
    if freed:
        out += [ui.dim(x) for x in ui.para(f"Since then dev free freed {ui.size_text(freed)}; dev du --refresh "
                                           f"measures again.", cols)]
    return out


def render(rep: dict, cols: int = None, now=None, project: str = None, plan_only: bool = False, disk=None) -> list:
    """The `dev du` screen as lines: the answer, where the space goes, each project, Colima, agent data and caches,
    then the plan (Sati's order). `project`: one project's section and its plan items; `plan_only`: the plan."""
    cols = cols or ui.width()
    now = now or time.time()
    if plan_only:
        return _plan_lines(rep, cols) + [""]
    plan_n = {i["key"]: i["n"] for i in rep.get("plan") or [] if str(i["n"]) not in (rep.get("freed") or {})}
    projects = rep.get("projects") or []
    if project is not None:
        p = next((x for x in projects if x["alias"] == project), None)
        return (_project_lines(p, cols, now) + _plan_lines(rep, cols, only=project) + [""]) if p else []
    out = _header(rep, cols, now, disk) + _where_lines(rep, cols)
    for p in projects:
        out += _project_lines(p, cols, now)
    if not projects:
        out += ["", "  No projects on this Mac yet. Get one:", ui.command("dev clone <name>", 4)]
    out += _colima_lines(rep, cols, plan_n, now) + _agent_lines(rep, cols) + _plan_lines(rep, cols)
    away = rep.get("portfolio_only") or 0
    if away:
        out += ["", f"  {_plural(away, 'more project')} in your portfolio {'is' if away == 1 else 'are'} not on this "
                    f"Mac: {_cmd('dev ls --all')}"]
    return out + [""]


# --------------------------------------------------------------------------- dev du


def _pick(rep: dict, query: str):
    """The project of the report a query names: an alias or id, then a name that starts with it, then one that
    contains it. -> (alias, every match of the deciding level)."""
    q = (query or "").strip().lower()
    ps = rep.get("projects") or []
    for test in (lambda p: q in (p["alias"].lower(), p["id"].lower(), (p.get("name") or "").lower()),
                 lambda p: p["alias"].lower().startswith(q) or (p.get("name") or "").lower().startswith(q),
                 lambda p: q in p["alias"].lower() or q in (p.get("name") or "").lower()):
        hits = [p for p in ps if test(p)]
        if hits:
            return (hits[0]["alias"] if len(hits) == 1 else None), hits
    return None, []


def cmd_du(a) -> int:
    rep = None if a.refresh else load()
    if rep is None or time.time() - (rep.get("measured") or 0) > AUTO_REFRESH_S:
        rep = measure_now(refresh_prs=bool(a.refresh))
    if a.json:
        print(json.dumps(rep, indent=2))
        if rep.get("unsaved"):
            ui.warn(rep["unsaved"])
        return 0
    project = None
    if getattr(a, "query", None):
        project, hits = _pick(rep, a.query)
        if not project:
            if hits:
                ui.err(f"“{a.query}” matches {len(hits)} projects. Pick one:")
                for p in hits:
                    print(ui.command(f"dev du {p['alias']}", 4), file=sys.stderr)
            else:
                ui.err(f"no project on this Mac matches “{a.query}”: dev ls lists them")
            return 2
    print("\n".join(render(rep, project=project, plan_only=bool(getattr(a, "plan", False)))))
    for why in (rep.get("unsaved"), mark_seen(rep)):
        if why:
            ui.warn(why)
    return 0


# --------------------------------------------------------------------------- dev free


def _busy(path: str) -> bool:
    core._CWDS = None  # read the processes again: the check happens at the moment of deleting
    return core.is_active(path)


def merge_now(t: dict):
    """The merge test (branches.merge_test, on the registry's cached pull requests: no GitHub call) on a worktree's
    HEAD right before removing it: {base, sha, prs} when its branch is merged into origin/<default>, as an ancestor,
    by its own pull request or by content, for gc.remove_worktree to test again; else None. The plan read the same
    cache (registry.merge_states), so the plan and the removal agree."""
    from . import branches
    branch = t.get("branch")
    if not branch or not os.path.isdir(t["path"]):
        return None
    base = f"origin/{t.get('default') or registry.default_branch(Path(t['main']))}"
    prs = branches.cached_prs(t["github"]) if t.get("github") else None
    m = branches.merge_test(t["path"], branch, base, ref="HEAD", prs=prs)
    return {"base": base, "sha": m["sha"], "prs": prs} if m["merged"] else None


def blocker_now(path: str, name: str, merged: dict = None):
    """Why a checkout may hold work right now, or None (checked again just before removing it). `merged`: merge_now
    found its branch merged just now, so its commits on no remote have an equivalent in the default branch."""
    if not os.path.isdir(path):
        return f"{name} is no longer there. Measure again: dev du --refresh"
    if _busy(path):
        return f"a program is working in {name}. Close it first."
    rc, out, _ = core.git(path, "status", "--porcelain")
    if rc != 0:
        return f"git can't read {name}. Look at it first: git -C {ui.tilde_path(path)} status"
    n = len([x for x in out.splitlines() if x.strip()])
    if n:
        return f"{name} has {_plural(n, 'changed file')}. Commit or discard {'it' if n == 1 else 'them'} first."
    k = int(core.gitout(path, "rev-list", "--count", "HEAD", "--not", "--remotes") or 0)
    if k and not merged:
        return (f"{name} has {_plural(k, 'commit')} that {'is' if k == 1 else 'are'} not pushed. "
                f"Push {'it' if k == 1 else 'them'} first.")
    return None


def _names_are(rels: list, what: str) -> str:
    """"dist is no longer there", "dist and out are no longer there"."""
    return f"{_names(rels)} {'is' if len(rels) == 1 else 'are'} {what}"


def _free_build(it: dict):
    """Delete the folders of a build, dependency or cache item, each only while git still ignores it and tracks no
    file in it. -> (ok, KB freed, message): ok only when every folder that is still there went; a folder that went
    only in part (a file the account may not delete) counts what went and names what stayed."""
    t = it["targets"][0]
    if not os.path.isdir(t["path"]):
        return False, 0, f"{t['name']} is no longer there. Measure again: dev du --refresh"
    if _busy(t["path"]):
        return False, 0, f"a program is working in {t['name']}. Close it first."
    freed, gone, kept, missing, unignored, stuck = 0, [], [], [], [], []
    for rel in t["folders"]:
        full = os.path.join(t["path"], rel)
        if os.path.islink(full) or not os.path.isdir(full):
            missing.append(rel)
            continue
        rc, tracked, _ = core.git(t["path"], "ls-files", "--", rel)
        if rc != 0 or tracked.strip():
            kept.append(rel)  # git tracks files in it (git add -f), so it is work, whatever check-ignore says
            continue
        if core.git(t["path"], "check-ignore", "-q", rel)[0] != 0:
            unignored.append(rel)  # git no longer ignores it, so it may be work
            continue
        kb = core.du_kb(full, timeout=600) or 0
        why = gc.remove_tree(full)
        freed += max(0, kb - ((core.du_kb(full, timeout=600) or 0) if why else 0))
        if why:
            stuck.append(f"{rel} ({why})")
        else:
            gone.append(rel)
    notes = ([f"could not delete all of {', '.join(stuck)}"] if stuck else []) + (
        [f"{_names(kept)} {'holds' if len(kept) == 1 else 'hold'} files git tracks, so "
         f"{'it stays' if len(kept) == 1 else 'they stay'}"] if kept else []) + (
        [_names_are(missing, "no longer there")] if missing else []) + (
        [f"git no longer ignores {_names(unignored)}"] if unignored else [])
    if stuck:
        return False, freed, (f"in {t['name']}, {'; '.join(notes)}" + (f"; deleted {_names(gone)}" if gone else "") +
                              f". Fix what stops it, then run dev free {it['n']} again.")
    if not gone:
        return False, 0, (f"in {t['name']}, {'; '.join(notes)}; nothing was deleted." +
                          (" Measure again: dev du --refresh" if missing or unignored else ""))
    return True, freed, f"deleted {_names(gone)} in {ui.tilde_path(t['path'])}" + (
        f" ({'; '.join(notes)})" if notes else "")


def _sentence(s: str) -> str:
    s = s.strip()
    return s if s.endswith((".", "!", "?")) else s + "."


def _free_worktrees(it: dict):
    """Remove the worktrees or copy of an item with gc.remove_worktree, each checked again first. Each removal goes
    to the activity log at once, with what went with it (its local branch), whatever happens to the others. -> (ok,
    KB freed, message): ok only when every one went."""
    freed, done, refused = 0, [], []
    for t in it["targets"]:
        merged = merge_now(t)
        why = blocker_now(t["path"], t["name"], merged)
        if why:
            refused.append(why)
            continue
        pr = t.get("pr")
        ok, msg = gc.remove_worktree(t["main"], t["path"], t.get("branch") or "detached", t.get("github"),
                                     require_pr=pr if pr and pr.get("state") in ("MERGED", "CLOSED") else None,
                                     log=False, merged=merged)
        if ok:
            freed += t.get("kb") or 0
            done.append(ui.tilde_path(t["path"]))
            gc._log(f"free · {msg}")
        else:
            refused.append(msg)
    if refused:
        return False, freed, " ".join(map(_sentence, refused)) + (f" Removed {', '.join(done)}." if done else "")
    return True, freed, "removed " + ", ".join(done)


def _free_cache(it: dict):
    t = it["targets"][0]
    cmd = t["cmd"]
    if not core.have(cmd[0]):
        return False, 0, f"{cmd[0]} is not installed, so devkit can't run {' '.join(cmd)}."
    probe = {"brew": r"Homebrew/brew\.rb|(^|/)brew(\s|$)", "playwright": r"ms-playwright|(^|/)playwright(\s|$)",
             "npm": r"(^|/)npm(\s|$)|npm-cli\.js", "pnpm": r"(^|/)pnpm(\s|$)|pnpm\.c?js", "uv": r"(^|/)uv(\s|$)"}
    needle = probe.get(t["key"])
    users = [p.strip() for p in _processes() if re.search(needle, p)] if needle else []
    if users:
        more = f" and {_plural(len(users) - 1, 'other program')}" if len(users) > 1 else ""
        return False, 0, (f"{it['what']} is in use by {ui.fit_cell(users[0], 80)}{more}. Close "
                          f"{'it' if len(users) == 1 else 'them'}, then run dev free {it['n']} again.")
    before = core.du_kb(t["path"], timeout=300) or 0
    print(ui.dim(f"  Running {' '.join(cmd)}…"))
    rc, out, err = core.sh(cmd, timeout=1800)
    after = (core.du_kb(t["path"], timeout=300) or 0) if os.path.exists(t["path"]) else 0
    if rc != 0:
        return False, max(0, before - after), f"{' '.join(cmd)} failed: {(err or out)[-200:]}"
    return True, max(0, before - after), f"ran {' '.join(cmd)}"


def _free_docker(it: dict):
    cmd = ["docker", "image", "prune", "-a", "-f"] if it["kind"] == "images" else \
        ["docker", "builder", "prune", "-a", "-f"]
    if core.sh(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=15)[0] != 0:
        return False, 0, "Docker is not running. Start it first: dev docker up"
    rc, out, err = core.sh(cmd, timeout=900)
    if rc != 0:
        return False, 0, f"{' '.join(cmd)} failed: {(err or out)[-200:]}"
    m = re.search(r"Total reclaimed space:\s*(\S+)", out)
    return True, docker_kb(m.group(1)) if m else it["kb"], f"ran {' '.join(cmd)}"


def trim(home=None):
    """Return the space freed inside Colima's virtual machine to macOS (fstrim in each running profile).
    -> (ok, KB macOS got back, message)."""
    if not core.have("colima"):
        return False, 0, "Colima is not installed, so there is nothing to return."
    running = running_profiles()
    if not running:
        return False, 0, "Colima is not running. Start it first: dev docker up"
    ch = colima_home(home)
    before = core.du_kb(ch, timeout=300) or 0
    errors = []
    for name in running:
        rc, out, err = core.sh(["colima", "ssh", "-p", name, "--", "sudo", "fstrim", "-av"], timeout=1800)
        if rc != 0:
            errors.append(f"{name}: {(err or out)[-200:]}")
    after = core.du_kb(ch, timeout=300) or 0
    got = max(0, before - after)
    if errors:
        return False, got, "fstrim failed inside Colima: " + "; ".join(errors)
    return True, got, f"ran fstrim in {', '.join(running)}"


def cmd_trim(a=None) -> int:
    print(ui.dim("  Returning Colima's free space to macOS (deletes nothing)…"))
    ok, got, msg = trim()
    if not ok:
        print(f"  {ui.red(ui.glyph('fail'))} Not returned: {msg}")
        return 1
    gc._log(f"free · docker trim: {msg}; macOS got back {ui.size_text(got)}")
    if got >= 1024:
        print(f"  {ui.green(ui.glyph('ok'))} Returned {ui.size_text(got)} to macOS.")
    else:
        print(f"  {ui.green(ui.glyph('ok'))} fstrim ran, but macOS got almost nothing back: the virtual machine's "
              f"disk had no free space to return, or it does not pass it on.")
    return 0


def _describe(it: dict) -> list:
    out = [f"  {str(it['n']):<3}{ui.size_text(it['kb']):<9}{it['what']}"]
    for t in it["targets"]:
        if t.get("folders"):
            for rel in t["folders"][:8]:
                out.append(" " * 14 + ui.dim(ui.tilde_path(os.path.join(t["path"], rel))))
            if len(t["folders"]) > 8:
                out.append(" " * 14 + ui.dim(f"and {len(t['folders']) - 8} more build folders"))
        elif t.get("main"):
            out.append(" " * 14 + ui.dim(f"{ui.tilde_path(t['path'])} ({ui.size_text(t.get('kb'))})"))
        elif t.get("images"):
            out.append(" " * 14 + ui.dim(", ".join(t["images"])))
        elif t.get("cmd"):
            out.append(" " * 14 + ui.dim(f"{ui.tilde_path(t['path'])} ({ui.size_text(t.get('kb'))})"))
    if it.get("runs"):
        out.append(" " * 14 + ui.dim(f"runs {it['runs']}"))
    return out


def free(numbers, safe_all: bool = False, yes: bool = False, ask=None, cols: int = None) -> int:
    """`dev free [<n>…] [--safe]`: without numbers, print the plan; with them, delete those items of the plan the
    developer saw (Hamann's (b)). -> exit code: 0 freed or printed, 1 refused or nothing deleted, 2 usage."""
    rep = load()
    if rep is None:
        rep = measure_now()
    if not numbers and not safe_all:
        print("\n".join(render(rep, cols=cols, plan_only=True)))
        _say_unsaved(rep.get("unsaved"), mark_seen(rep))
        return 0
    seen = core.read_json(seen_file(), None)
    if not same_plan(seen, rep):
        print("\n".join(render(rep, cols=cols, plan_only=True)))
        _say_unsaved(rep.get("unsaved"), mark_seen(rep))
        first = seen is None
        print("\n".join(ui.para(("dev free acts on the plan you saw last, and this is the first time you see it, so "
                                 if first else "The plan changed since you saw it, so ") +
                                "nothing was deleted. Check the plan above, then run dev free again with its numbers.",
                                cols)))
        return 1
    try:
        wanted = sorted({int(x) for x in numbers or []})
    except ValueError:
        ui.err("dev free takes plan item numbers, for example: dev free 2 3")
        return 2
    by_n = {i["n"]: i for i in rep["plan"]}
    bad = [n for n in wanted if n not in by_n]
    if bad:
        ui.err(f"there is no item {bad[0]} in the plan (it has {len(by_n)}): dev du --plan lists them")
        return 2
    freed = rep.setdefault("freed", {})
    if safe_all:
        wanted = sorted(set(wanted) | {i["n"] for i in rep["plan"] if i["safety"] == "safe"})
        if not wanted:
            print(f"  {ui.glyph('none')} No item of the plan is marked safe, so nothing was deleted. Each item says "
                  f"what it needs first: dev du --plan")
            return 0
    chosen = [by_n[n] for n in wanted if str(n) not in freed]
    if not chosen:
        print(f"  {ui.glyph('none')} Nothing to free: {'those items were' if len(wanted) != 1 else 'that item was'} "
              f"freed already. Measure again: dev du --refresh")
        return 0
    manual = [i for i in chosen if i.get("manual")]
    for it in manual:  # a Colima profile: only the developer deletes it, with its own command
        print("\n".join(ui.para(f"Not freed: {it['what']}. devkit never deletes a Colima profile, because its "
                                f"containers, images and volumes go with it. If you no longer need it, run it "
                                f"yourself: {it['manual']}", cols, first=f"  {ui.red(ui.glyph('fail'))} {it['n']}  ")))
    chosen = [i for i in chosen if not i.get("manual")]
    if not chosen:
        return 1
    print("\n" + ui.rule_title("What dev free deletes", cols))
    for it in chosen:
        print("\n".join(_describe(it)))
    if len(chosen) > 1:
        print(f"  In all, about {_approx(sum(i['kb'] for i in chosen))}.")
    if not yes:
        if ask is None and not sys.stdin.isatty():
            ui.err("dev free asks before it deletes anything: run it in a terminal, or pass --yes")
            return 2
        only_trim = all(i["kind"] == "trim" for i in chosen)
        prompt = "\n  Go ahead? [y/N] " if only_trim else f"\n  Delete {'it' if len(chosen) == 1 else 'them'}? [y/N] "
        if (ask or input)(prompt).strip().lower() not in ("y", "yes"):
            print("  Nothing was deleted.")
            return 1
    order = [i for i in chosen if i["kind"] != "trim"]
    trimmed = any(i["kind"] in ("trim", "images", "builder") for i in chosen) and rep.get("colima")
    results = []
    for it in order:
        fn = {"build": _free_build, "worktrees": _free_worktrees, "copy": _free_worktrees, "cache": _free_cache,
              "images": _free_docker, "builder": _free_docker}.get(it["kind"])
        results.append((it,) + (fn(it) if fn else (False, 0, "devkit does not know how to free this item.")))
    if trimmed:
        trim_item = next((i for i in chosen if i["kind"] == "trim"), None)
        ok, got, msg = trim()
        if trim_item or ok:
            results.append((trim_item or {"n": None, "what": "Return Colima's free space to macOS", "kind": "trim"},
                            ok, got, msg))
    total, failed = 0, 0
    for it, ok, kb, msg in results:
        tag = f"{it['n']}  " if len(results) > 1 and it.get("n") else ""
        logged = it["kind"] in ("worktrees", "copy")  # each removal went to the log when it happened
        if ok:
            total += kb
            if it.get("n"):
                freed[str(it["n"])] = {"at": time.time(), "kb": kb}
            if not logged:
                gc._log(f"free · {it['what']}: {msg}; freed {ui.size_text(kb)}")
            print(f"  {ui.green(ui.glyph('ok'))} {tag}Freed {ui.size_text(kb)}." if it["kind"] != "trim" else
                  f"  {ui.green(ui.glyph('ok'))} {tag}macOS got back {ui.size_text(kb)}.")
        else:
            failed += 1
            if kb:  # part of the item went: it counts, and the log has it
                total += kb
                if not logged:
                    gc._log(f"free · {it['what']}, in part: {msg}; freed {ui.size_text(kb)}")
                print(f"  {ui.green(ui.glyph('ok'))} {tag}Freed {ui.size_text(kb)} of it.")
            from . import audit
            audit.record("ops", "free", f"refused {it['what']}: {msg}", "refused")
            print("\n".join(ui.para(f"Not freed: {msg}", cols, first=f"  {ui.red(ui.glyph('fail'))} {tag}")))
    if len(results) > 1:
        print(f"  Freed {ui.size_text(total)} in all.")
    _say_unsaved(save(rep))
    return 1 if failed or manual else 0


def _say_unsaved(*whys):
    for why in whys:
        if why:
            print("\n".join(ui.para(why, first=f"  {ui.WARN} ")), file=sys.stderr)


LOCK_WAIT = 5  # seconds dev free waits for another dev free or the unattended cleanup to end


def cmd_free(a) -> int:
    with core.Lock("free", wait=LOCK_WAIT) as ok:  # the lock gc.apply holds too: they never delete at once
        if not ok:
            ui.err("another dev free or dev gc --apply is running (the nightly gc job and the scheduled dev sync run "
                   "it too); wait for it to finish, then run dev free again")
            return 1
        return free(getattr(a, "items", None) or [], safe_all=bool(getattr(a, "safe", False)),
                    yes=bool(getattr(a, "yes", False)))


def add_free_arguments(p):
    p.add_argument("items", nargs="*", metavar="n", help="plan item numbers, as dev du showed them")
    p.add_argument("--safe", action="store_true", help="every item of the plan marked safe")
    p.add_argument("-y", "--yes", action="store_true", help="do not ask first (for scripts)")
    return p


def add_du_arguments(p):
    p.add_argument("query", nargs="?", help="one project: an alias or part of its name")
    p.add_argument("--refresh", action="store_true", help="measure again now instead of reading the cache")
    p.add_argument("--plan", action="store_true", help="only the plan to free space")
    p.add_argument("--json", action="store_true", help="the measurement and the plan as JSON (the dashboard)")
    return p
