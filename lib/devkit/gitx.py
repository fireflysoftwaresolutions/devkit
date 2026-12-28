# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Git and GitHub through `dev`, with the delivery rules built in and compact output.

  dev branch new|rename|ls|clean      branches from an up-to-date origin/<default>, named by the standard
  dev commit -m "type(scope): …"      Conventional Commits, no AI attribution, staged-secret scan; --wip/--unwip
  dev rebase                          fetch and rebase on origin/<default>, with a conflict report
  dev push                            one push: name, default-branch, WIP, freshness, embargo and local-CI checks
  dev pr create|view|ls|checks|merge|ready|comment|review|diff
  dev run ls|view|rerun               CI runs; failing logs trimmed; rerun only with --flaky "reason"
  dev release                         tag + GitHub release from a verified default branch (CalVer by default)
  dev issue ls|view|create
  dev git … · dev gh …                escape hatches that apply the same policy checks

Local CI evidence: `dev ci --run` (or `dev ci --mark-passed`) writes STATE/ci/<repo>@<HEAD sha>.json with the git
tree it verified, including uncommitted files. `dev push`, `dev pr create` and `dev release` accept a commit whose
tree matches, so committing exactly what was tested keeps the evidence and anything else invalidates it.

Output is one line or a short table, plain text when stdout is not a TTY; read commands take --json. Every `gh`
call goes through the module-level GH runner and every foreground command through EXEC, so tests replace them.
Python 3.9 compatible, stdlib only.
"""
from __future__ import annotations

import argparse
import contextlib
import glob as _glob
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from . import core, gitrules, lanescope, shellparse, ui

# --------------------------------------------------------------------------- runners (tests replace these)


def _gh_env() -> dict:
    env = dict(core.GIT_ENV)
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", GH_PAGER="cat", NO_COLOR="1", CLICOLOR="0")
    return env


def _gh_run(args, cwd=None, timeout=60):
    """Captured `gh` call -> (rc, stdout, stderr); never raises."""
    return core.sh(["gh", *args], cwd=cwd, timeout=timeout, env=_gh_env())


def _exec(argv, cwd=None, env=None) -> int:
    """Foreground command with the terminal attached (passthroughs, the editor)."""
    try:
        return subprocess.call([str(x) for x in argv], cwd=cwd, env=env)
    except OSError as e:
        ui.err(f"{argv[0]}: {e}")
        return 127


GH = _gh_run
EXEC = _exec
SLEEP = time.sleep
TEMPLATE_DIR = core.DEVKIT_HOME / "templates" / "github"

# --------------------------------------------------------------------------- output


def ok(msg: str):
    print(f"{ui.OK} {msg}")


def info(msg: str):
    print(f"  {ui.dim(msg)}")


def refuse(reason: str, fix: str = None, code: int = 2) -> int:
    """A policy refusal: what is wrong and the one command that fixes it. Exit 2."""
    print(f"{ui.FAIL} {reason}", file=sys.stderr)
    if fix:
        print(f"  {ui.ARROW} {fix}", file=sys.stderr)
    return code


def fail(reason: str, detail: str = None, code: int = 1) -> int:
    """An operation that ran and failed (git, gh, a check). Exit 1."""
    print(f"{ui.FAIL} {reason}", file=sys.stderr)
    for ln in (detail or "").splitlines()[-12:]:
        if ln.strip():
            print(f"  {ui.dim(ln.rstrip()[:200])}", file=sys.stderr)
    return code


def emit(obj) -> int:
    print(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    return 0


def _first_line(text: str) -> str:
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if ln and not ln.lower().startswith(("hint:", "usage:")):
            return ln[:240]
    return ""


def _age(value) -> str:
    """ISO timestamp or epoch -> '3h', '2d', 'now'."""
    ts = value
    if isinstance(value, str):
        import datetime as dt
        try:
            ts = dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return "-"
    return core.ago(ts) if ts else "-"  # "3 min ago", "just now"


# --------------------------------------------------------------------------- repository context


def ctx(cwd=None):
    """The repository around `cwd`, or None outside one."""
    cwd = str(cwd or os.getcwd())
    top = core.gitout(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return None
    from .registry import default_branch, main_of
    main = main_of(Path(top)) or Path(top)
    remotes = core.gitout(top, "remote").split()
    has_origin = "origin" in remotes
    remote = core.gitout(top, "config", "--get", "remote.origin.url") if has_origin else ""
    parsed = core.parse_remote(remote) if remote else None
    host, owner, repo = parsed if parsed else (None, None, None)
    branch = core.gitout(top, "branch", "--show-current")
    if has_origin:
        default = default_branch(Path(top))
    else:
        default = next((b for b in ("main", "master", "trunk", "develop")
                        if core.git(top, "rev-parse", "--verify", "-q", f"refs/heads/{b}")[0] == 0), "main")
    gh_hosts = {h.lower() for h in ((core.CFG.get("gitx") or {}).get("github_hosts") or [])}
    provider = None
    if host and (host == "github.com" or host in gh_hosts):
        provider = "github"
    elif host and "gitlab" in host:
        provider = "gitlab"
    slug = None
    if provider == "github":
        slug = f"{owner}/{repo}" if host == "github.com" else f"{host}/{owner}/{repo}"
        if (default == branch
                and not core.gitout(top, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
                and not core.gitout(top, "for-each-ref", "--format=%(refname)", "refs/remotes/origin/")):
            # An empty origin has no refs. The registry's local-branch fallback is not evidence that this
            # branch is protected. REST retains the declared default even when defaultBranchRef is null.
            rc, out, _ = GH(["api", f"repos/{owner}/{repo}", "--hostname", host], cwd=top, timeout=10)
            try:
                metadata = json.loads(out) if rc == 0 else None
            except (ValueError, TypeError):
                metadata = None
            if (isinstance(metadata, dict)
                    and str(metadata.get("full_name", "")).lower() == f"{owner}/{repo}".lower()):
                declared = metadata.get("default_branch")
                if (isinstance(declared, str) and declared and not declared.startswith("-")
                        and core.git(top, "check-ref-format", f"refs/heads/{declared}")[0] == 0):
                    default = declared
    pid = core.project_identity(main, remote)[0]
    return SimpleNamespace(top=top, main=str(main), remote=remote, has_origin=has_origin, host=host, owner=owner,
                           repo=repo, slug=slug, provider=provider, pid=pid, branch=branch, default=default)


def _need_repo(c):
    return refuse("not inside a git repository") if c is None else None


def need_github(c, what: str):
    """None when `dev <what>` can talk to GitHub for this repository, else the refusal exit code."""
    if c.provider == "github":
        if GH is _gh_run and not core.have("gh"):
            return refuse("gh (GitHub CLI) is not installed", "brew install gh && gh auth login")
        return None
    if not c.has_origin:
        return refuse(f"`dev {what}` needs an `origin` remote; this repository has none")
    if c.provider == "gitlab":
        hint = ("this is GitLab: use `glab` directly for now (for example `glab mr list`)" if core.have("glab")
                else "this is GitLab: install `glab` (brew install glab) and use it directly for now")
    else:
        hint = "plain git works here: dev branch · dev commit · dev rebase · dev push"
    return refuse(f"`dev {what}` supports GitHub only; {c.host or 'this remote'} is not supported yet", hint)


def _ref_sha(top, ref) -> str:
    return core.gitout(top, "rev-parse", "--verify", "-q", ref + "^{commit}")


def _count(top, spec) -> int:
    out = core.gitout(top, "rev-list", "--count", spec)
    return int(out) if out.isdigit() else 0


def _is_ancestor(top, a, b) -> bool:
    return core.git(top, "merge-base", "--is-ancestor", a, b)[0] == 0


def _dirty(top, untracked=True) -> int:
    args = ["status", "--porcelain"] + ([] if untracked else ["--untracked-files=no"])
    return len([ln for ln in core.gitout(top, *args).splitlines() if ln.strip()])


def _fetch(c, *refs):
    """git fetch --prune origin -> (ok, error)."""
    if not c.has_origin:
        return True, ""
    rc, _, err = core.git(c.top, "fetch", "--prune", "-q", "origin", *refs, timeout=180)
    return rc == 0, _first_line(err)


def _base_ref(c) -> str:
    ref = f"origin/{c.default}"
    return ref if c.has_origin and _ref_sha(c.top, f"refs/remotes/{ref}") else c.default


def _me_email(top) -> str:
    ident = core.gitout(top, "var", "GIT_AUTHOR_IDENT")
    m = re.search(r"<([^>]*)>", ident)
    return (m.group(1) if m else "").lower()


def _me() -> str:
    return core.github_user()


def _worktree_branches(top) -> dict:
    """branch -> worktree path, for every checkout of the repository."""
    from .registry import list_worktrees
    return {w["branch"]: w["path"] for w in list_worktrees(Path(top)) if w.get("branch")}


# --------------------------------------------------------------------------- naming and message rules

CC_TYPES = ("feat", "fix", "docs", "style", "refactor", "perf", "test", "build", "ci", "chore", "revert", "deps")
CC_RE = re.compile(r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()\s]+)\))?(?P<bang>!)?: (?P<desc>\S.*)$")
MAX_HEADER = 72
_VERBS = set("""
add adjust align allow apply avoid block bring build bump cache call change check clean clear close collapse
combine compute configure convert copy correct cover create declare default define delete deny deprecate
detect disable display document downgrade drop emit enable enforce ensure exclude expand explain export expose
extend extract fetch fill filter finish fix flag format generate get guard handle hide hook ignore implement import
improve include increase inline install introduce keep limit link list load lock log lower make map mark merge
migrate mock move name normalize open optimize parse pass pin polish post prefer prevent print process protect prune
publish pull push put raise read rebase record reduce refactor refuse register reject release reload remove rename
render reorder replace report require reset resolve restore restrict retry return reuse revert rewrite run save
scope send separate set show simplify skip sort speed split start stop store strip support switch sync test tidy
track trim tune tweak unify unlock unpin update upgrade use validate verify warn wrap write
""".split())
_ATTRIBUTION_EXTRA = ("co-authored-by: copilot", "co-authored-by: github copilot", "co-authored-by: gemini",
                      "co-authored-by: cursor", "co-authored-by: devin", "generated with copilot",
                      "generated by copilot", "generated with chatgpt", "generated by chatgpt", "generated with gemini")


def _cc_types() -> tuple:
    return tuple((core.CFG.get("commits") or {}).get("types") or CC_TYPES)


def _non_imperative(desc: str):
    """The first word when it is clearly not imperative ('added', 'adds', 'adding'), else None."""
    w = re.split(r"[\s:,;(]", desc.strip(), maxsplit=1)[0].lower()
    if not w.isalpha():
        return None
    if w.endswith("ed") and (w[:-2] in _VERBS or w[:-1] in _VERBS or (len(w) > 4 and w[:-3] in _VERBS)):
        return w
    if w.endswith("ing") and (w[:-3] in _VERBS or w[:-3] + "e" in _VERBS or (len(w) > 5 and w[:-4] in _VERBS)):
        return w
    if w.endswith("es") and w[:-2] in _VERBS:
        return w
    if w.endswith("s") and not w.endswith("ss") and w[:-1] in _VERBS:
        return w
    return None


def message_violation(header: str, what: str = "Commit message"):
    """Reason when `header` is not a Conventional Commit header (type list, ≤ 72, imperative, no period)."""
    h = (header or "").strip()
    types = _cc_types()
    shape = f"`type(scope): summary` with type in {'|'.join(types)}"
    if not h:
        return f"{what} is empty: use {shape}."
    if re.match(r"(?i)^wip\b", h):
        return f"{what} `{h}` is a WIP marker: use `dev commit --wip` for work in progress, or a real {shape}."
    m = CC_RE.match(h)
    if not m:
        return f"{what} `{h}` is not a Conventional Commit: use {shape} (for example `fix(auth): handle expired tokens`)."
    if m.group("type") not in types:
        low = m.group("type").lower()
        if low in types:
            return f"{what} `{h}`: write the type in lowercase (`{low}`)."
        return f"{what} `{h}`: unknown type `{m.group('type')}`; use one of {'|'.join(types)}."
    if len(h) > MAX_HEADER:
        return f"{what} is {len(h)} characters (max {MAX_HEADER}): shorten the summary; details go in the body."
    desc = m.group("desc").strip()
    if desc.endswith("."):
        return f"{what} `{h}` ends with a period: drop it."
    w = _non_imperative(desc)
    if w:
        return f"{what} `{h}` starts with `{w}`: use the imperative mood (`add`, not `added`, `adds` or `adding`)."
    return None


TITLE_SAMPLE = 20  # the merged pull requests, or default-branch commits, a title convention is read from
TITLE_MIN_SEEN = 5  # fewer titles than this show no convention: Conventional Commits stay the default
TITLE_PLAIN_SHARE = 0.8  # plain sentences in at least this share of the titles are the repository's convention


def _conventional(title: str) -> bool:
    m = CC_RE.match((title or "").strip())
    return bool(m) and m.group("type").lower() in _cc_types()


def _sentence_of(desc: str) -> str:
    d = (desc or "").strip().rstrip(".")
    return d[:1].upper() + d[1:]


def title_convention(c, prs: bool = True) -> dict:
    """How this repository titles its pull requests, read from its own history: the titles of its last merged pull
    requests on GitHub (bots left out: their prefix is their own configuration), or, when GitHub lists fewer than
    five, the subjects of the default branch's last commits (merges, reverts, WIP and bots left out). Plain sentences
    in at least 80% of five or more titles are the repository's convention, `sentence` (firefly-weave); anything else
    keeps devkit's default, `conventional` (Conventional Commits, as devkit's own repository uses). `prs` False reads
    the default branch's commits only, with no call to GitHub: how the repository writes its commit messages.
    -> {"style", "seen": titles read, "plain": plain sentences among them, "source": where they come from}"""
    titles, source = [], "merged PRs"
    if prs and c.provider == "github" and c.slug:
        prs, _ = gh_json(["pr", "list", "-R", c.slug, "--state", "merged", "--limit", str(TITLE_SAMPLE),
                          "--json", "title,author"], c)
        for p in prs if isinstance(prs, list) else []:
            who = p.get("author") or {}
            login = str(who.get("login") or "")
            if not (who.get("is_bot") or login.endswith("[bot]") or login.startswith("app/")):
                titles.append(str(p.get("title") or "").strip())
    titles = [t for t in titles if t]
    if len(titles) < TITLE_MIN_SEEN:
        ref = f"origin/{c.default}" if _ref_sha(c.top, f"refs/remotes/origin/{c.default}") else c.default
        out = core.gitout(c.top, "log", "--no-merges", f"-{TITLE_SAMPLE * 2}", "--format=%s%x1f%an%x1f%ae", ref)
        titles, source = [], f"commits on {c.default}"
        for line in out.splitlines():
            subject, _, who = line.partition("\x1f")
            if subject.strip() and "[bot]" not in who and not re.match(r"(Merge |Revert \")", subject) and \
                    not _WIP_RE.match(subject):
                titles.append(subject.strip())
        titles = titles[:TITLE_SAMPLE]
    plain = sum(1 for t in titles if not _conventional(t))
    style = "sentence" if len(titles) >= TITLE_MIN_SEEN and plain >= TITLE_PLAIN_SHARE * len(titles) else "conventional"
    return {"style": style, "seen": len(titles), "plain": plain, "source": source}


def _sentence_violation(title: str, conv=None, what: str = "PR title"):
    """Reason when `title` is not a plain imperative sentence (a capital first letter, no Conventional Commit prefix,
    no period, no WIP marker), the convention `conv` found; None when it is one. No length rule: such a repository's
    own titles run past 72 characters."""
    h = (title or "").strip()
    rule = ("this repository titles its pull requests" if what == "PR title" else
            "this repository writes its commit messages") + " as plain imperative sentences" + (
        f" ({conv['plain']} of the last {conv['seen']} {conv['source']})" if conv else "")
    if not h:
        return f"{what} is empty: {rule}, for example `Handle expired tokens`."
    if _WIP_RE.match(h):
        return f"{what} `{h}` is a WIP marker: {rule}; say what the change does."
    m = CC_RE.match(h)
    if m and m.group("type").lower() in _cc_types():
        return f"{what} `{h}` is a Conventional Commit, but {rule}: write `{_sentence_of(m.group('desc'))}`."
    if h[0].isalpha() and h[0].islower():
        return f"{what} `{h}`: start with a capital letter (`{_sentence_of(h)}`), as {rule}."
    if h.endswith("."):
        return f"{what} `{h}` ends with a period: drop it."
    w = _non_imperative(h)
    if w:
        return f"{what} `{h}` starts with `{w}`: use the imperative mood (`Add`, not `Added`, `Adds` or `Adding`)."
    return None


def pr_title_violation(c, title: str, conv=None):
    """Reason when a pull request title breaks this repository's title convention (title_convention), else None."""
    conv = conv or title_convention(c)
    if conv["style"] == "sentence":
        return _sentence_violation(title, conv)
    return message_violation(title, "PR title")


def commit_violation(c, header: str):
    """Reason when a commit header breaks this repository's convention, else None: plain imperative sentences where
    its default branch's commits use them (title_convention, read from git alone), Conventional Commits otherwise."""
    conv = title_convention(c, prs=False)
    if conv["style"] == "sentence":
        return _sentence_violation(header, conv, "Commit message")
    return message_violation(header)


def _title_hint(conv) -> str:
    return '"<an imperative sentence>"' if conv and conv.get("style") == "sentence" else '"type(scope): summary"'


def strip_attribution(text: str):
    """-> (text without AI-attribution lines, number of lines removed)."""
    pats = [p.lower() for p in gitrules.ATTRIBUTION] + list(_ATTRIBUTION_EXTRA)
    lines = (text or "").split("\n")
    keep = [ln for ln in lines if not any(p in ln.lower() for p in pats)]
    clean = re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip("\n")
    return clean, len(lines) - len(keep)


def _slug(s: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9._-]+", "-", s.lower())).strip("-.")


def branch_name(spec: str, ticket: str = None) -> str:
    """'feat/Invoice Export' + PROJ-142 -> 'feat/PROJ-142-invoice-export' (validated separately)."""
    head, sep, rest = (spec or "").strip().partition("/")
    if not sep:
        return spec.strip()
    key = ""
    m = re.match(r"^([A-Z][A-Z0-9]+-\d+)[-_ ]*(.*)$", rest)
    if m:
        key, rest = m.group(1), m.group(2)
    if ticket:
        t = ticket.strip()
        key = t.upper() if re.match(r"^[A-Za-z][A-Za-z0-9]+-\d+$", t) else _slug(t)
    topic = _slug(rest)
    if head.lower() in ("release", "hotfix") and re.match(r"^v?\d+\.\d+", rest):
        topic = rest.strip()
    return f"{head.lower()}/{key + '-' if key and topic else key}{topic}"


# --------------------------------------------------------------------------- local CI evidence


def _ci_dir() -> Path:
    return core.STATE / "ci"


def _key(c) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "__", c.pid)


def _checkout_key(c) -> str:
    """The project's key and a short hash of this checkout's real path (`acme__widget@3f9c0a1b2d4e`): the main
    checkout and each worktree of a project keep their own dev ci --run logs and step records, which the evidence
    markers, named by commit and tree, need not."""
    import hashlib
    return f"{_key(c)}@{hashlib.sha256(os.path.realpath(c.top).encode()).hexdigest()[:12]}"


def work_tree(top):
    """Tree id of the working tree as it is now (tracked and untracked, not ignored); the real index is untouched."""
    import shutil
    import tempfile
    idx = core.gitout(top, "rev-parse", "--git-path", "index")
    idx_path = Path(idx) if os.path.isabs(idx) else Path(top) / idx
    with tempfile.TemporaryDirectory() as d:
        tmp = os.path.join(d, "index")
        if idx and idx_path.exists():
            shutil.copyfile(idx_path, tmp)
        env = dict(core.GIT_ENV, GIT_INDEX_FILE=tmp)
        rc, _, _ = core.sh(["git", "-C", top, "add", "-A"], env=env, timeout=300)
        if rc != 0:
            return None
        rc, out, _ = core.sh(["git", "-C", top, "write-tree"], env=env, timeout=120)
        return out.strip() if rc == 0 and out.strip() else None


def _head(top, rev="HEAD"):
    return _ref_sha(top, rev), core.gitout(top, "rev-parse", "--verify", "-q", f"{rev}^{{tree}}")


def record_evidence(c, how: str, tree: str, **extra) -> dict:
    """Write STATE/ci/<repo>@<HEAD sha>.json (a `-<tree>` suffix when the tested tree had uncommitted changes)."""
    sha, head_tree = _head(c.top)
    clean = bool(sha) and tree == head_tree
    d = _ci_dir()
    d.mkdir(parents=True, exist_ok=True)
    name = f"{_key(c)}@{sha or 'unborn'}" + ("" if clean else f"-{tree[:12]}") + ".json"
    data = {"repo": c.pid, "sha": sha, "tree": tree, "clean": clean, "branch": c.branch, "how": how,
            "ts": int(time.time()), "user": os.environ.get("USER", ""), "host": os.uname().nodename.split(".")[0]}
    data.update(extra)
    (d / name).write_text(json.dumps(data, indent=1))
    cutoff = time.time() - CI_KEEP_DAYS * 86400
    for f in d.glob("*.json"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass
    return data


def _markers(c) -> list:
    out = []
    for f in _glob.glob(str(_ci_dir() / (_glob.escape(_key(c)) + "@*.json"))):
        data = core.read_json(f)
        if isinstance(data, dict) and data.get("tree"):
            out.append(data)
    return sorted(out, key=lambda x: -(x.get("ts") or 0))


def evidence(c, rev="HEAD", host_only=False):
    """The newest local-CI marker whose tree is the tree of `rev`, or None. `host_only`: when `rev` is HEAD and no
    marker has its tree, the evidence of an earlier tree carries over if only CI host settings changed since
    (HOST_RULE); it is recorded as a `host-only` marker that names its base and what was checked."""
    sha, tree = _head(c.top, rev)
    if not sha:
        return None
    exact = core.read_json(_ci_dir() / f"{_key(c)}@{sha}.json")
    if isinstance(exact, dict) and exact.get("tree") == tree:
        return exact
    found = next((m for m in _markers(c) if m.get("tree") == tree), None)
    if found or not host_only or sha != _ref_sha(c.top, "HEAD"):
        return found
    return _carry_over(c, tree)


# --------------------------------------------------------------------------- CI host settings
#
# A local run cannot exercise what only the CI host acts on: how long a job may run and which runs cancel each other.
# When every file changed since a tree with local evidence is a GitHub workflow that differs only in those keys or in
# comments, the evidence of that tree holds for the new one, once actionlint and the devkit workflow audit pass on the
# new workflows. The runner is not one of them: another machine (a self-hosted runner) runs the job differently.
# GitHub reads workflows with another YAML parser than devkit's, so three conditions must all hold, and two of them
# read the text alone: devkit's parse is the same once the host keys are left out; every line `git diff` shows is
# blank, a comment or a host-setting line; and neither version uses YAML anchors, aliases, merge keys, tags or
# directives, where two parsers are most likely to disagree. A change to anything else (a run command, a step, a
# trigger, the permissions, the runner, the matrix, any other file) still needs a local run.

HOST_KEYS = {"workflow": ("concurrency",), "job": ("concurrency", "timeout-minutes"), "step": ("timeout-minutes",)}
HOST_RULE = ("When only CI host settings changed since a tree with local CI evidence, that evidence carries over. "
             "Every changed file must be a GitHub workflow (.github/workflows/*.yml) that reads the same once "
             "timeout-minutes (job and step) and concurrency (group, cancel-in-progress) are left out; every line its "
             "text diff adds or removes must be blank, a comment, or a timeout-minutes, concurrency, group or "
             "cancel-in-progress line; neither version may use YAML anchors, aliases, merge keys, tags or "
             "directives; and actionlint and the devkit workflow audit (dev ci audit) must pass on it. Any other "
             "change (a run command, a step, a trigger, the permissions, the runner (runs-on), the matrix, another "
             "file) needs a local run.")
_WORKFLOW_PATH = re.compile(r"\.github/workflows/[^/]+\.ya?ml")
_HOST_WHY = {}  # (top, tree) -> why the evidence of an earlier tree did not carry over to `tree`, for no_evidence
_ABSENT = object()
# A changed line that may carry over: blank, a comment, or a host-setting key with an optional value and comment. Only
# spaces indent it, and none of its characters is a line break or a control character in any YAML version (a CRLF
# ending aside), so it is one line to every parser.
_LINE_CHAR = r"[^\x00-\x1f\x7f\x85  ]"
_HOST_LINE = re.compile(rf" *(?:#{_LINE_CHAR}*|(?:timeout-minutes|concurrency|group|cancel-in-progress):"
                        rf"(?: {_LINE_CHAR}*)?)?\r?")
_YAML_PROPS = {"&": "an anchor (&name)", "*": "an alias (*name)", "!": "a tag (!)"}
_MERGE_KEY = re.compile(r"""(?:<<|'<<'|"<<")[ \t]*:""")
_BLOCK_HEADER = re.compile(r"[|>][+-]?(?:[ \t]+#.*)?[ \t]*")  # no indentation digit: with one, the scan reads on
_SPACE = ("", " ", "\t")


def _quote_end(line, i):
    """The index of the quote that closes the quoted scalar opening at line[i], or -1 when it does not close here."""
    q, j = line[i], i + 1
    while j < len(line):
        c = line[j]
        if (q == '"' and c == "\\") or (q == "'" and c == "'" and line[j + 1:j + 2] == "'"):
            j += 2  # an escaped character, or '' inside single quotes
        elif c == q:
            return j
        else:
            j += 1
    return -1


def _yaml_feature(text):
    """-> (line, what) of the first YAML anchor, alias, merge key, tag or directive in `text`, or None. It reads the
    text alone, not devkit's parser, and errs toward finding one: &, * or ! counts wherever a node can start, in a
    comment too, and only the content of a plain block scalar (`run: |`) is passed over. Inside a flow collection
    whose quoted string spans lines it loses track, and from there on checks after every [ { , : and ?."""
    flow, lost, block = 0, False, None  # block: [the owner's column, the content's indentation once known]
    for no, line in enumerate(text.splitlines(), 1):
        if block:
            lead = len(line) - len(line.lstrip(" "))
            if not line.strip(" "):
                continue
            if block[1] is None and lead > block[0]:
                block[1] = lead
            if block[1] is not None and lead >= block[1]:
                continue
            block = None
        if line.startswith("%"):
            return no, "a directive (%)"
        i, start, owner = 0, True, None
        if line.startswith(("---", "...")) and line[3:4] in _SPACE:
            i = 3
        while i < len(line):
            ch, nxt, inflow = line[i], line[i + 1:i + 2], flow > 0 or lost
            if start:
                if ch in " \t" or (ch in "-?:" and nxt in _SPACE):
                    i += 1
                    continue
                if ch in _YAML_PROPS:
                    return no, _YAML_PROPS[ch]
                if _MERGE_KEY.match(line, i):
                    return no, "a merge key (<<:)"
                owner = i if owner is None else owner
                if ch in "[{":
                    flow, i = flow + 1, i + 1
                    continue
                if ch in "'\"":
                    end = _quote_end(line, i)
                    if end < 0:
                        lost = True
                        break
                    i, start = end + 1, False
                    continue
                if not inflow and ch in "|>" and _BLOCK_HEADER.fullmatch(line, i):
                    block = [owner, None]
                    break
                start = False
            if ch == ":" and (inflow or nxt in _SPACE):
                start = True
            elif inflow and ch in ",[{?":
                start, flow = True, flow + (ch in "[{")
            elif ch in "]}" and flow and not lost:
                flow -= 1
            i += 1
    return None


def _diff_rows(top, blob_a, blob_b):
    """The lines `git diff` removes from blob_a and adds in blob_b -> [(removed, line number, text)], or None when git
    cannot show them. Read as bytes and split on newlines only, so a carriage return stays inside its line."""
    try:
        p = subprocess.run(["git", "-C", top, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--text",
                            "--unified=0", "--inter-hunk-context=0", blob_a, blob_b],
                           capture_output=True, env=core.GIT_ENV, timeout=60)
        out = p.stdout.decode("utf-8")
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return None
    if p.returncode != 0:
        return None
    rows, old_no, new_no, hunk = [], 0, 0, False
    for ln in out.split("\n"):
        if ln.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", ln)
            if not m:
                return None
            old_no, new_no, hunk = int(m[1]), int(m[2]), True
        elif not hunk or not ln or ln.startswith("\\"):
            continue
        elif ln[0] == "-":
            rows.append((True, old_no, ln[1:]))
            old_no += 1
        elif ln[0] == "+":
            rows.append((False, new_no, ln[1:]))
            new_no += 1
        elif ln[0] == " ":
            old_no, new_no = old_no + 1, new_no + 1
        else:
            return None
    return rows


def _host_split(doc):
    """A parsed workflow (plain dicts and lists) -> (the workflow without its host keys, {path: value} of them)."""
    host = {}
    if not isinstance(doc, dict):
        return doc, host
    rest = {}
    for k, v in doc.items():
        if k in HOST_KEYS["workflow"]:
            host[str(k)] = v
        else:
            rest[k] = v
    if not isinstance(rest.get("jobs"), dict):
        return rest, host
    jobs = {}
    for jid, job in rest["jobs"].items():
        if isinstance(job, dict):
            job = dict(job)
            for k in HOST_KEYS["job"]:
                if k in job:
                    host[f"jobs.{jid}.{k}"] = job.pop(k)
            if isinstance(job.get("steps"), list):
                steps = []
                for i, st in enumerate(job["steps"]):
                    if isinstance(st, dict):
                        st = dict(st)
                        for k in HOST_KEYS["step"]:
                            if k in st:
                                host[f"jobs.{jid}.steps[{i}].{k}"] = st.pop(k)
                    steps.append(st)
                job["steps"] = steps
        jobs[jid] = job
    rest["jobs"] = jobs
    return rest, host


def _first_diff(a, b, path=""):
    """The path of the first difference between two parsed documents, such as `jobs.test.steps[1].run`."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in list(a) + [k for k in b if k not in a]:
            sub = f"{path}.{k}" if path else str(k)
            if k not in a or k not in b:
                return sub
            if a[k] != b[k]:
                return _first_diff(a[k], b[k], sub)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return _first_diff(x, y, f"{path}[{i}]")
    return path or "the whole file"


def host_only_change(top, old, new):
    """-> (["<workflow>: <host keys changed, or 'comments'>", …], "") when trees `old` and `new` differ only in CI host
    settings (HOST_RULE), else (None, why). It reads the two trees from git, nothing on disk. Three checks must all
    pass for each workflow: the text has no YAML anchor, alias, merge key, tag or directive; devkit's parse is the
    same without the host keys; and every line of the text diff is blank, a comment or a host-setting line."""
    from . import pipelines
    if old == new:
        return None, "nothing changed"
    rc, out, _ = core.sh(["git", "-C", top, "diff-tree", "-r", "--no-renames", "-z", old, new], timeout=120,
                         env=core.GIT_ENV)
    if rc != 0:
        return None, "the tree of the last local run is gone"
    parts, entries = out.split("\0"), []
    for meta, path in zip(parts[0::2], parts[1::2]):
        fields = meta.lstrip(":").split()
        if len(fields) == 5:
            entries.append((path, *fields))
    if not entries:
        return None, "nothing changed"
    for path, mode_a, mode_b, _, _, status in entries:
        if not _WORKFLOW_PATH.fullmatch(path):
            return None, f"{path} changed, and it is not a GitHub workflow"
        if status != "M":
            return None, f"{path} was {'added' if status == 'A' else 'deleted' if status == 'D' else 'replaced'}"
        if {mode_a, mode_b} - {"100644", "100755"}:
            return None, f"{path} is not a regular file"
    changes = []
    for path, _, _, blob_a, blob_b, _ in entries:
        texts = []
        for blob in (blob_a, blob_b):
            rc, text, _ = core.sh(["git", "-C", top, "cat-file", "blob", blob], timeout=60, env=core.GIT_ENV)
            if rc != 0:
                return None, f"git cannot read {path}"
            texts.append(text)
        for which, text in zip(("the earlier version", "the new version"), texts):
            found = _yaml_feature(text)
            if found:
                return None, (f"{path} uses {found[1]} on line {found[0]} of {which}, which GitHub's YAML parser "
                              "may read differently from devkit's")
        docs = []
        for text in texts:
            try:
                docs.append([pipelines.plain(d) for d in pipelines.load_yaml_all(text)])
            except pipelines.YamlError as e:
                return None, f"devkit cannot read {path}: {e}"
        if len(docs[0]) != 1 or len(docs[1]) != 1:
            return None, f"{path} is not one YAML document"
        (rest_a, host_a), (rest_b, host_b) = _host_split(docs[0][0]), _host_split(docs[1][0])
        if rest_a != rest_b:
            return None, f"{path} changed {_first_diff(rest_a, rest_b)}, which a local run exercises"
        rows = _diff_rows(top, blob_a, blob_b)
        if rows is None:
            return None, f"git cannot show the text diff of {path}"
        for removed, no, line in rows:
            if not _HOST_LINE.fullmatch(line):
                shown = "".join(ch if ch.isprintable() else repr(ch)[1:-1] for ch in line.strip(" "))[:80]
                where = f"line {no} of the earlier version" if removed else f"line {no}"
                return None, (f"{path} changed {where} ({shown}): only blank, comment, timeout-minutes, concurrency, "
                              "group and cancel-in-progress lines may change without a local run")
        keys = [k for k in list(host_a) + [k for k in host_b if k not in host_a]
                if host_a.get(k, _ABSENT) != host_b.get(k, _ABSENT)]
        changes.append(f"{path}: {', '.join(keys) or 'comments'}")
    return changes, ""


def _workflow_checks(top, files):
    """actionlint on the changed workflows, then the devkit workflow audit as `dev ci audit` runs it (zizmor too when
    it is installed), on the files on disk -> (passed, what was checked or why it failed)."""
    from . import pipelines
    if not shutil.which("actionlint"):
        return False, "actionlint is not installed (brew install actionlint), so nothing checked the workflows"
    rc, out, err = core.sh(["actionlint", "-no-color", "-oneline", *files], cwd=top, timeout=120)
    if rc != 0:
        first = next((ln.strip() for ln in (out + "\n" + err).splitlines() if ln.strip()), f"exit {rc}")
        return False, f"actionlint: {first[:240]}"
    root = Path(top)
    rep = pipelines.audit(root, policy=pipelines._policy(root), visibility=lambda: pipelines._visibility(root))
    if pipelines.exit_code(rep):
        bad = [f for f in rep["findings"] if pipelines.RANK.get(f["severity"], 9) <= pipelines.RANK["high"]]
        f = bad[0]
        return False, (f"dev ci audit: {len(bad)} high or critical finding(s), first {f['id']} at "
                       f"{f['file']}:{f['line']}: {f['message'][:160]}")
    return True, "actionlint: no findings · dev ci audit: no high or critical finding"


WORKFLOW_CHECKS = _workflow_checks  # tests replace it
# What the workflow checks read from disk besides the workflows: actionlint's configuration
# (.github/actionlint.yaml) and zizmor's (zizmor.yml or zizmor.yaml at the root or in .github), either of which can
# turn findings off. An uncommitted change there keeps the host-only shortcut off.
CHECKS_READ = (".github", "zizmor.yml", "zizmor.yaml")


def _changed_workflows(changes) -> list:
    return sorted({x.split(": ", 1)[0] for x in changes})


_EVIDENCE_LABEL = {"run": "`dev ci --run`", "resumed": "`dev ci --run --resume`", "marked": "`dev ci --mark-passed`",
                   "attested": "an attested local run (--ci-passed)"}


def _carry_over(c, tree):
    """The evidence of an earlier tree, recorded for HEAD's `tree` as a `host-only` marker, when only CI host settings
    changed since (HOST_RULE) and the workflow checks pass; else None, with the reason in _HOST_WHY."""
    first_why = ""
    for m in [m for m in _markers(c) if m.get("how") != "host-only" and m.get("tree") != tree][:10]:
        names = _tree_diff(c.top, m["tree"], tree)
        if not names or not all(_WORKFLOW_PATH.fullmatch(n) for n in names):
            continue  # code changed too: the usual "changed since" says enough
        changes, why = host_only_change(c.top, m["tree"], tree)
        if changes is None:
            first_why = first_why or why
            continue
        dirty = core.gitout(c.top, "status", "--porcelain", "--untracked-files=all", "--", *CHECKS_READ)
        if dirty:
            first = dirty.splitlines()[0].split(None, 1)[-1]
            _HOST_WHY[(c.top, tree)] = (f"only CI host settings changed in HEAD, but {first} has uncommitted changes, "
                                        "so the workflow checks would not read HEAD's files")
            return None
        passed, said = WORKFLOW_CHECKS(c.top, _changed_workflows(changes))
        if not passed:
            _HOST_WHY[(c.top, tree)] = f"only CI host settings changed, but {said}"
            return None
        base = {"sha": m.get("sha"), "tree": m.get("tree"), "how": m.get("how"), "ts": m.get("ts")}
        since = "; ".join(changes)
        note = (f"{_EVIDENCE_LABEL.get(base['how'], base['how'])} passed on {(base['sha'] or '')[:7]}; since then "
                f"only CI host settings changed ({since}), checked: {said}")
        ev = record_evidence(c, "host-only", tree, base=base, changes=changes, checked=said, note=note)
        msg = (f"local CI evidence carried over: only CI host settings changed since the local run on "
               f"{(base['sha'] or '')[:7]} ({since}), which a local run cannot exercise · {said}")
        print(f"  {ui.dim(msg)}", file=sys.stderr)
        return ev
    if first_why:
        _HOST_WHY[(c.top, tree)] = first_why
    return None


def _resume_host(c, old, new, changed, cache) -> str:
    """Why a passed step needs no re-run on `new` (only CI host settings changed since its run on `old`, and the
    workflow checks pass), or '' when it may need one. Checked once per recorded tree."""
    key = ("host", old)
    if key not in cache:
        said = ""
        if changed and all(_WORKFLOW_PATH.fullmatch(f) for f in changed):
            changes, why = host_only_change(c.top, old, new)
            if changes is None:
                info(f"not only CI host settings since {old[:7]}: {why}")
            else:
                passed, checked = WORKFLOW_CHECKS(c.top, _changed_workflows(changes))
                if passed:
                    said = f"only CI host settings changed since ({'; '.join(changes)}) · {checked}"
                else:
                    info(f"only CI host settings changed since {old[:7]}, but {checked}: the steps run again")
        cache[key] = said
    return cache[key]


def _evidence_or_attest(c, ci_passed: bool, action: str):
    """-> (marker or None). `--ci-passed` records an attestation for HEAD. dev never takes it from its own
    environment: a variable there may have been set by anything that started dev."""
    ev = evidence(c, host_only=True)
    if ev or not ci_passed:
        return ev
    _, tree = _head(c.top)
    return record_evidence(c, "attested", tree, note=f"dev {action} --ci-passed") if tree else None


def no_evidence(c, action: str, rev="HEAD", draft_ci: str = "") -> int:
    """Refuse `action` for lack of local CI evidence. `draft_ci`: why opening a draft PR would start CI here."""
    sha, tree = _head(c.top, rev)
    detail = _since_last_run(c, tree)
    if _HOST_WHY.get((c.top, tree)):
        detail += f"; {_HOST_WHY[(c.top, tree)]}"
    if draft_ci:
        detail += f"; a draft is no exception here: {draft_ci}"
    return refuse(f"no local CI evidence for {sha[:7] or 'HEAD'}{detail}",
                  f"run what CI runs: `dev ci --run` (or run your suite, then `dev ci --mark-passed --note "
                  f"\"<command>: <result>\"`). If it passed in this session already: `dev {action} --ci-passed`."
                  + (" To open drafts without it, gate the jobs on drafts: `dev ci audit --fix`." if draft_ci else ""))


def draft_ci(c, branch: str, head: str) -> str:
    """Why opening a draft PR of `head` would start CI, or '' when the CI configuration says it starts no run: a draft
    then needs no local CI evidence, and `dev pr ready`, which starts the one run, asks for it.
    The branch is already on the remote, so only the pull request's own runs count."""
    from . import pipelines
    try:
        r = pipelines.push_ci(c.top, branch, head, remote_sha=head, pr={"number": "new", "draft": True})
    except Exception as e:  # unreadable configuration: count it as a run
        return f"devkit could not read the CI configuration ({e})"
    if r.get("starts") is False:
        return ""
    why = (r.get("why") or "").replace("draft PR #new", "a new draft PR")
    return why if r.get("starts") else f"devkit cannot tell whether it starts CI ({why or 'unknown CI'})"


def describe_evidence(ev) -> str:
    if not ev:
        return "none"
    how = {"run": "dev ci --run", "attested": "attested", "marked": "dev ci --mark-passed",
           "resumed": "dev ci --run --resume"}.get(ev.get("how"), ev.get("how"))
    if ev.get("how") == "host-only":
        base = ev.get("base") or {}
        return (f"{(_EVIDENCE_LABEL.get(base.get('how'), base.get('how') or '?')).strip('`')} on "
                f"{(base.get('sha') or '')[:7]}, then CI host settings only ({'; '.join(ev.get('changes') or [])}), "
                f"{_age(ev.get('ts'))}")
    steps = f", {len(ev.get('steps') or [])} steps" if ev.get("steps") else ""
    if ev.get("how") == "resumed":
        st = ev.get("steps") or []
        part = [x for x in st if x.get("how") == "partial"]
        steps += f" ({len(part)} partial, {sum(x.get('tests') or 0 for x in part)} tests; " \
                 f"{sum(1 for x in st if x.get('how') == 'kept')} kept)"
    return f"{how}{steps}, {_age(ev.get('ts'))}"


# --------------------------------------------------------------------------- dev branch


def cmd_branch(a) -> int:
    if a.branch_cmd == "ls":  # the branch map, as the CLI routes it (cli.cmd_branch)
        from . import branches
        return branches.cmd_ls(a)
    c = ctx()
    if c is None:
        return _need_repo(c)
    return {"new": _branch_new, "rename": _branch_rename, "clean": _branch_clean}[a.branch_cmd](c, a)


def _branch_new(c, a) -> int:
    name = branch_name(a.name, a.ticket)
    v = gitrules.branch_violation(name)
    if v:
        return refuse(v.split(" Rename it:")[0])
    if _ref_sha(c.top, f"refs/heads/{name}"):
        return refuse(f"branch `{name}` already exists", f"git switch {name}")
    fetched, err = _fetch(c)
    if not fetched:
        ui.warn(f"git fetch failed ({err}); branching from the last known origin/{c.default}")
    if c.has_origin and _ref_sha(c.top, f"refs/remotes/origin/{name}"):
        return refuse(f"`{name}` already exists on origin", f"git switch {name} (tracks origin/{name})")
    base = a.base or _base_ref(c)
    if not _ref_sha(c.top, base):
        return refuse(f"start point `{base}` does not exist")
    dirty = _dirty(c.top, untracked=False)
    rc, _, err = core.git(c.top, "switch", "--no-track", "-c", name, base)
    if rc != 0:
        return fail(f"could not create `{name}` from {base}", err)
    sha = core.gitout(c.top, "rev-parse", "--short", "HEAD")
    ok(f"{name} from {base} @ {sha}" + (f" · carried {dirty} uncommitted change(s)" if dirty else ""))
    linked = _link_new_branch(c.pid, name)
    if linked:
        ok(linked)
    return 0


def _link_new_branch(pid: str, branch: str) -> str:
    """Link the claimed item of `pid` that has no branch to the new `branch` (work.link_new_branch). A problem with
    the handoff repository only warns: the branch exists either way."""
    if not pid:
        return ""
    from . import work
    try:
        return work.link_new_branch(pid, branch, a=work.actor(user=_me() or None))
    except Exception as e:
        ui.warn(f"work items not linked to {branch}: {e} (dev task start <id> on the branch links one)")
        return ""


def _branch_rename(c, a) -> int:
    new = branch_name(a.name, a.ticket)
    v = gitrules.branch_violation(new)
    if v:
        return refuse(v.split(" Rename it:")[0])
    if _ref_sha(c.top, f"refs/heads/{new}"):
        return refuse(f"branch `{new}` already exists")
    old = c.branch
    if not old:
        rc, _, err = core.git(c.top, "switch", "-c", new)
        if rc != 0:
            return fail("could not create a branch at the detached HEAD", err)
        ok(f"created {new} at the detached HEAD ({core.gitout(c.top, 'rev-parse', '--short', 'HEAD')})")
        return 0
    if old == new:
        ok(f"already on {new}")
        return 0
    if old == c.default or old in gitrules.PERMANENT_BRANCHES:
        return refuse(f"`{old}` is a permanent branch; do not rename it",
                      "dev branch new <type>/<topic> (your uncommitted changes come along)")
    upstream = core.gitout(c.top, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if upstream or (c.has_origin and _ref_sha(c.top, f"refs/remotes/origin/{old}")):
        return refuse(f"`{old}` is already on origin: renaming now leaves the remote branch (and any PR) behind",
                      "keep the name, or ask the user before replacing the remote branch")
    rc, _, err = core.git(c.top, "branch", "-m", old, new)
    if rc != 0:
        return fail(f"git branch -m {old} {new} failed", err)
    ok(f"renamed {old} → {new}")
    return 0


def _prs(c, limit=100):
    """Recent PRs of the repository (any state), or None when GitHub is not reachable."""
    if c.provider != "github":
        return None
    data, _ = gh_json(["pr", "list", "-R", c.slug, "--state", "all", "--limit", str(limit), "--json",
                       "number,state,headRefName,headRefOid,updatedAt,title,url,isCrossRepository,mergeCommit"], c)
    return data if isinstance(data, list) else None


def _pr_by_branch(prs) -> dict:
    out = {}
    for p in sorted(prs or [], key=lambda p: (p.get("state") == "OPEN", p.get("updatedAt") or "")):
        out[p.get("headRefName")] = p  # the open one (or the most recent) wins
    return out


def branch_rows(c, offline=False, prs=None) -> list:
    """The local branches as `dev branch clean` weighs them (whether one is merged is _clean_reason's merge test).
    prs: the repository's pull requests, already read (None: read them here, unless offline)."""
    fmt = "%(refname:short)%00%(upstream:short)%00%(upstream:track,nobracket)%00%(committerdate:unix)%00%(objectname)"
    base = _base_ref(c)
    wts = _worktree_branches(c.top)
    prs = _pr_by_branch(prs if prs is not None else None if offline else _prs(c))
    rows = []
    for ln in core.gitout(c.top, "for-each-ref", "--format=" + fmt, "refs/heads").splitlines():
        parts = (ln.split("\x00") + [""] * 5)[:5]
        name, upstream, track, ts, sha = parts
        ahead = behind = 0
        for part in track.split(","):
            part = part.strip()
            if part.startswith("ahead "):
                ahead = int(part[6:])
            elif part.startswith("behind "):
                behind = int(part[7:])
        lr = core.gitout(c.top, "rev-list", "--left-right", "--count", f"{base}...{name}").split()
        b_behind, b_ahead = (int(lr[0]), int(lr[1])) if len(lr) == 2 else (0, 0)
        pr = prs.get(name)
        rows.append({"name": name, "current": name == c.branch, "sha": sha[:7], "upstream": upstream or None,
                     "gone": track.strip() == "gone", "ahead": ahead, "behind": behind, "base": base,
                     "base_ahead": b_ahead, "base_behind": b_behind,
                     "pr": {"number": pr["number"], "state": pr["state"].lower(), "head": pr.get("headRefOid")}
                     if pr else None,
                     "worktree": wts.get(name), "last_commit": int(ts) if ts.isdigit() else 0})
    return rows


def _clean_reason(c, r, default, prs=None, named=None):
    """(why branch `r` may be deleted, None, True) or (None, why it is kept, merged). Merged is the merge test of
    `dev branch prune` (branches.merge_test): its tip is in the base, its merged pull request from this repository had
    its tip, or every commit has an equivalent in the base. prs: the repository's pull requests (None: no PR test).
    named: the branches the delivery policy names (branches.policy_branches), which are long-lived."""
    from . import branches
    m = branches.merge_test(c.top, r["name"], r["base"], prs=prs) if r["name"] != default else {"merged": False}
    if r["current"]:
        return None, "current branch", m["merged"]
    if r["name"] in (default,) or r["name"] in gitrules.PERMANENT_BRANCHES:
        return None, "permanent branch", m["merged"]
    if r["name"] in (named or {}):
        return None, branches.policy_reason(named[r["name"]]), m["merged"]
    if r["worktree"]:
        return None, f"checked out in {core.tilde(r['worktree'])}", m["merged"]
    if m["merged"]:
        return branches.merge_words(m, r["base"]), None, True
    pr = r.get("pr")
    if pr and pr["state"] == "merged":  # from a fork, merged elsewhere, or the branch moved on since
        return None, f"PR #{pr['number']} merged, but " + branches.merge_words(m, r["base"]).split(": ", 1)[-1], False
    if r["gone"]:
        unique = int(core.gitout(c.top, "rev-list", "--count", f"refs/heads/{r['name']}", "--not", "--remotes") or 0)
        if unique == 0:
            return "gone upstream, all commits are on the remote", None, False
        return None, f"gone upstream but {unique} commit(s) exist only here", False
    return None, "", False


def _branch_clean(c, a) -> int:
    if not a.offline:
        _fetch(c)
    prs = None if a.offline else _prs(c)  # read once: the rows and the merge test share them
    rows = branch_rows(c, prs=prs or [])
    from . import branches
    named = branches.policy_branches(c.top)
    drop, keep = [], []
    for r in rows:
        why, kept, merged = _clean_reason(c, r, c.default, prs, named)
        if why:
            drop.append((r["name"], why))
        elif kept and (r["gone"] or merged or (r.get("pr") or {}).get("state") == "merged"):
            keep.append((r["name"], kept))
    if a.json:
        return emit({"delete": [{"branch": b, "why": w} for b, w in drop],
                     "keep": [{"branch": b, "why": w} for b, w in keep], "applied": bool(a.apply)})
    for b, w in drop:
        print(f"  {'deleted' if a.apply else 'delete '}  {b}  {ui.dim(w)}")
    for b, w in keep:
        print(f"  kept     {b}  {ui.dim(w)}")
    if not drop:
        ok("no merged or gone branches to delete")
        return 0
    if not a.apply:
        print(f"{ui.INFO} dry run: {len(drop)} branch(es) can go · dev branch clean --apply")
        return 0
    failed = []
    for b, _ in drop:
        rc, _, err = core.git(c.top, "branch", "-D", b)
        if rc != 0:
            failed.append(f"{b}: {_first_line(err)}")
    if failed:
        return fail(f"could not delete {len(failed)} branch(es)", "\n".join(failed))
    ok(f"deleted {len(drop)} local branch(es)")
    return 0


# --------------------------------------------------------------------------- dev commit


def _shortstat(top, rev="HEAD"):
    out = core.gitout(top, "show", "--shortstat", "--format=", rev)
    nums = {k: int(v) for v, k in re.findall(r"(\d+) (file|insertion|deletion)", out)}
    return nums.get("file", 0), nums.get("insertion", 0), nums.get("deletion", 0)


def _branch_gate(c):
    """Refusal for committing on the default branch or on a non-conforming branch name, else None."""
    if c.branch and c.has_origin and (c.branch == c.default or c.branch in ("main", "master")):
        return refuse(f"you are on `{c.branch}`: changes go through a branch and a PR",
                      "dev branch new <type>/<topic> (your uncommitted changes come along), then commit")
    v = gitrules.branch_violation(c.branch) if c.branch else None
    if v:
        return refuse(v.split(" Rename it:")[0], "dev branch rename <type>/<topic> before the first commit")
    return None


def _commit_problem(c, message: str):
    """devkit's own rules for a commit it runs itself: no AI attribution in the message and no secret in what it
    commits (gitrules.commit_problem) -> the refusal's text, or None."""
    from . import gitrules
    return gitrules.commit_problem(c.top, message)


# The commit template (config/git/commit-template.txt): the header; the why, what changed and
# `Verified:` paragraphs; then the `Refs:` and `BREAKING CHANGE:` trailers. devkit's task ids stay in the private
# handoff, whose session log links commits to tasks: `Refs:` names only what the repository's host or tracker knows.
TICKET_LINKS = ("ticket", "issue", "jira", "ref", "refs")
_REF_ISSUE = re.compile(r"^(?:[\w.-]+/[\w.-]+)?#\d+$")
_REF_URL = re.compile(r"^https?://\S+$")


def ticket_ref(value: str):
    """A `Refs:` value from a task link (`ticket:PROJ-142`, `issue:#12`, a URL) or from `--refs`: an issue (`#12`,
    `owner/repo#12`), a URL or a ticket key; None for anything else, devkit's own task ids and links included."""
    v = (value or "").strip()
    kind, sep, rest = v.partition(":")
    if sep and kind.lower() in TICKET_LINKS:
        v = rest.strip()
    if not v or _WORK_ID.search(v):
        return None
    if v.isdigit():
        v = "#" + v
    return v if _REF_ISSUE.match(v) or _REF_URL.match(v) or _JIRA.fullmatch(v) else None


def task_tickets(c) -> list:
    """The tickets of the tasks started on this branch and not finished: `dev task start` links the branch
    (`branch:<name>`) and keeps the lock holder in `claimed_by`; `dev task release|done` clears them."""
    if not (c and c.branch and c.pid):
        return []
    try:
        from . import work
        items = work.all_items(c.pid)
    except Exception:
        return []
    out = []
    for it in items:
        m = it.get("meta") or {}
        links = m.get("links") or []
        if isinstance(links, str):
            links = [x.strip() for x in links.strip("[]").split(",")]
        if (not m.get("claimed_by") or m.get("status") in ("done", "cancelled")
                or f"branch:{c.branch}" not in links):
            continue
        for ref in filter(None, map(ticket_ref, links)):
            if ref not in out:
                out.append(ref)
    return out


CAUSE_TYPES = ("fix", "revert")  # the commits that must name their root cause (--cause)
CAUSE_MIN = 15  # characters: a cause is a sentence about what made it fail, not a word
# the words a root cause may not be (a list, not unfinished work)
CAUSE_PLACEHOLDERS = frozenset({"unknown", "n/a", "na", "tbd", "todo", "none", "-", "?"})  # devkit: allow-stub list
_CAUSE_LABEL = re.compile(r"(?i)^root cause:\s*")


def cause_text(cause) -> str:
    """The root cause as one line, without a `Root cause:` label the caller already wrote."""
    return _CAUSE_LABEL.sub("", " ".join(str(cause or "").split()))


def cause_violation(header: str, cause):
    """Why a commit's root cause is refused, or None. A fix or revert commit names one (`--cause`); a cause is a
    sentence of at least CAUSE_MIN characters, never a placeholder. `cause` is None when the flag was not given."""
    m = CC_RE.match((header or "").strip())
    kind = m.group("type") if m else ""
    if cause is None:
        return f"a `{kind}` commit names its root cause: add --cause" if kind in CAUSE_TYPES else None
    text = cause_text(cause)
    if not text:
        return "--cause is empty: say what caused the problem"
    if text.lower().rstrip(".!") in CAUSE_PLACEHOLDERS:
        return f"--cause `{text}` is a placeholder, not a cause: say what caused the problem"
    if len(text) < CAUSE_MIN:
        return (f"--cause `{text}` has {len(text)} characters; a root cause takes at least {CAUSE_MIN} characters: "
                "say what caused the problem")
    return None


def commit_message(header: str, why: str = "", paragraphs=(), verified: str = "", refs=(), breaking: str = "",
                   cause: str = "") -> str:
    """The message in the commit template's order. `cause` becomes the `Root cause:` paragraph right after the why;
    `verified` gets its `Verified:` label when it has none."""
    c = cause_text(cause)
    body = [p.strip() for p in [why, f"Root cause: {c}" if c else "", *paragraphs] if p and p.strip()]
    v = (verified or "").strip()
    if v:
        body.append(v if v.lower().startswith("verified:") else f"Verified: {v}")
    trailers = [f"Refs: {', '.join(refs)}"] if refs else []
    if breaking and breaking.strip():
        trailers.append(f"BREAKING CHANGE: {breaking.strip()}")
    return "\n\n".join([header] + body + (["\n".join(trailers)] if trailers else []))


def _task_id_refusal(ids) -> int:
    return refuse(f"the message names devkit task id {', '.join(ids)}: task ids stay in the private handoff, whose "
                  "session log links each commit to its task", 'name the issue or ticket instead (--refs "#12", '
                  "--refs PROJ-142 or a URL), or leave the id out")


def _commit_refs(c, a, text: str):
    """-> (refs, refusal exit code or None, what the output says about them)."""
    refs = []
    for r in getattr(a, "refs", None) or []:
        ids = _WORK_ID.findall(r)
        if ids:
            return [], _task_id_refusal(ids), ""
        t = ticket_ref(r)
        if not t:
            return [], refuse(f"Refs takes an issue number (#12 or owner/repo#12), a URL or a ticket key (PROJ-142), "
                              f"not `{r}`"), ""
        refs.append(t)
    if refs or re.search(r"(?mi)^refs:", text):
        return refs, None, ""
    found = task_tickets(c)
    if len(found) == 1:
        return found, None, f"Refs: {found[0]} from the task on {c.branch}"
    if found:
        return [], None, f"no Refs: the tasks on {c.branch} name {', '.join(found)}; name one with --refs"
    return [], None, ""


# Crew members who work in one checkout share one git index. In a crew lane `dev commit` commits
# from a temporary index that holds HEAD plus the lane's own staged entries, so the shared index keeps every other
# staged entry exactly as it was, for its owner. The main session, a developer's shell and `dev commit <paths>` commit
# as before.


def _commit_lane(c):
    """The crew lane that runs this `dev commit` -> (lane id, scope layers, the folder its globs count from), or None
    in the main session and a developer's shell. The lane is DEVKIT_FROM_AGENT when the hooks set it, else the member
    the call ledger names (progress._as_lane); its scope is the one its edits are advised against: its own globs
    and those of the open steps it owns that count in this checkout, inside its parents' (progress.lane_scope with
    the checkout), counted from the checkout their scope was given in (progress.lane_home with the checkout: this
    one when a step counts here, else the one its steps count in), as `dev crew owner` counts it, else from
    lanescope.scope_base."""
    from . import progress
    aid = progress._as_lane(os.environ.get("DEVKIT_FROM_AGENT") or None, c.top)
    if not aid:
        return None
    agent, sid = progress.current_session(c.top)
    run, lane = progress.lane_of(agent, sid, aid)
    layers = progress.lane_scope(run, aid, c.top) if lane else []
    home = progress.lane_home(run, aid, c.top) if lane else ""
    return aid, layers, home or lanescope.scope_base((run or {}).get("project"), c.top)


def _held_by_lanes(c, paths) -> list:
    """The paths a crew member at work holds, as `dev crew owner` reads them (progress.scope_holder: a lane that
    ended or went stale holds none) -> [(path, who)]."""
    if not paths:
        return []
    from . import progress
    agent, sid = progress.current_session(c.top)
    runs = [r for r in progress.active_runs() if isinstance(r, dict)] + [progress.load_run(agent, sid) or {}]
    if not any(isinstance(lane, dict) and lane.get("state") == "running"
               for r in runs for lane in (r.get("agents") or {}).values()):
        return []  # no lane at work anywhere: nothing to ask about each path
    out = []
    for p in paths:
        h = progress.scope_holder(p, agent, sid, cwd=c.top, me="main")
        if h:
            out.append((p, h["who"]))
    return out


def _own(path: str, top, layers, base) -> bool:
    """Is a repository-relative path inside every layer of the lane's scope? Without a scope, nothing is."""
    return bool(layers) and all(lanescope.scope_holds(path, top, layer, base=base) for layer in layers)


def _git_z(top, *args, env=None, input=None):
    """A git call that reads or writes NUL-separated paths, kept byte for byte (surrogate escapes) -> (rc, out, err)."""
    try:
        p = subprocess.run(["git", "-C", str(top), *args], capture_output=True, encoding="utf-8",
                           errors="surrogateescape", env=env or core.GIT_ENV, input=input, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr.strip()


def _zsplit(out: str) -> list:
    return [x for x in (out or "").split("\0") if x]


def _staged_deletions(top, paths) -> set:
    """The named paths whose deletion is staged already (git rm): gone from the working tree and the index, still in
    HEAD. git add refuses such a path ("pathspec did not match any files"), and has nothing to stage for it;
    `git commit -- <paths>` commits its deletion. A path git knows nowhere stays out, so git add still names a typo."""
    out = set()
    for p in dict.fromkeys(paths):
        if os.path.lexists(os.path.join(str(top), p)):
            continue
        if _zsplit(_git_z(top, "--literal-pathspecs", "ls-files", "-z", "--", p)[1]):
            continue  # still in the index: git add stages its removal
        if _zsplit(_git_z(top, "--literal-pathspecs", "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", p)[1]):
            out.add(p)
    return out


# The secret scan's rules and ignore list, which it reads from the top of the repository as HEAD holds them
# (security.committed_scan), and the attributes that make git show a file's diff as binary or through a driver, so
# gitleaks no longer reads it: what a commit changes there changes what the scan sees in the commits after it
_SCAN_FILES = (".gitleaks.toml", ".gitleaksignore")
_HIDES_A_DIFF = re.compile(r"-diff|binary|diff=.*")


def _scan_rule_changes(top, paths=()) -> list:
    """The staged files (of `paths` when given, as `git commit -- <paths>` commits only those) that change what the
    secret scan sees: .gitleaks.toml or .gitleaksignore at the top of the repository, and any .gitattributes that
    gains a line whose attributes hide a diff (_HIDES_A_DIFF). The diff is read as text, so a .gitattributes that
    hides its own diff is read too."""
    rc, out, _ = _git_z(top, "diff", "--cached", "--name-only", "--no-renames", "-z", "--", *paths)
    found = []
    for name in _zsplit(out) if rc == 0 else []:
        if name in _SCAN_FILES:
            found.append(name)
        elif name == ".gitattributes" or name.endswith("/.gitattributes"):
            rc, diff, _ = _git_z(top, "diff", "--cached", "--text", "--no-textconv", "--no-ext-diff", "--no-color",
                                 "-U0", "--", name)
            added = [ln[1:].split() for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
            if any(not words[0].startswith("#") and any(_HIDES_A_DIFF.fullmatch(w) for w in words[1:])
                   for words in added if words):
                found.append(name)
    return found


def _few(paths, n: int = 6) -> str:
    return ", ".join(paths[:n]) + (f" and {len(paths) - n} more" if len(paths) > n else "")


def _lane_index(top, head: str, paths):
    """A temporary index of HEAD plus the shared index's entries for `paths`: their staged content, and their removal
    when the shared index no longer has them. A commit from it carries those paths and nothing else; the shared index
    is only read. -> (folder to delete, index file, error)."""
    folder = tempfile.mkdtemp(prefix="devkit-index-")
    index = os.path.join(folder, "index")
    env = dict(core.GIT_ENV, GIT_INDEX_FILE=index)
    rc, out, err = _git_z(top, "read-tree", head or "--empty", env=env)
    if rc == 0:
        rc, out, err = _git_z(top, "ls-files", "-s", "-z")
    if rc == 0:
        entries = {}
        for rec in _zsplit(out):  # "mode blob stage\tpath", one per stage of a path
            entries.setdefault(rec.split("\t", 1)[-1], []).append(rec)
        lines = []
        for p in paths:
            if head:
                lines.append(f"0 {'0' * len(head)}\t{p}")  # mode 0 drops HEAD's entry, before the staged ones
            lines.extend(entries.get(p, []))
        rc, out, err = _git_z(top, "update-index", "-z", "--index-info", env=env,
                              input="".join(x + "\0" for x in lines))
    if rc != 0:
        shutil.rmtree(folder, ignore_errors=True)
        return None, None, err or out
    return folder, index, ""


@contextlib.contextmanager
def _index_file(index):
    """While it runs, core's git calls use `index` as the index, so the staged-secret scan and the commit see
    the lane's index and not the shared one. Without an index nothing changes."""
    old = core.GIT_ENV.get("GIT_INDEX_FILE")
    if index:
        core.GIT_ENV["GIT_INDEX_FILE"] = index
    try:
        yield
    finally:
        if index and old is None:
            core.GIT_ENV.pop("GIT_INDEX_FILE", None)
        elif index:
            core.GIT_ENV["GIT_INDEX_FILE"] = old


def _sync_shared_index(top, before: str, left) -> str:
    """After a lane's commit, the shared index takes the commit's version of every path the commit changed, except the
    paths another lane keeps staged there. A pre-commit hook that fixed and re-staged a file changed only the lane's
    own index: without this the shared index would still hold the old version, a staged revert of the hook's fix that
    the next commit would carry. -> "" or the error."""
    if before:
        rc, out, err = _git_z(top, "diff-tree", "-r", "--name-only", "--no-renames", "-z", before, "HEAD")
    else:
        rc, out, err = _git_z(top, "diff-tree", "-r", "--root", "--no-commit-id", "--name-only", "--no-renames", "-z",
                              "HEAD")
    if rc != 0:
        return err or out
    keep = set(left)
    paths = [p for p in _zsplit(out) if p not in keep]
    if not paths:
        return ""
    rc, out, err = _git_z(top, "--literal-pathspecs", "reset", "-q", "HEAD", "--pathspec-from-file=-",
                          "--pathspec-file-nul", input="".join(p + "\0" for p in paths))
    return "" if rc == 0 else (err or out or "git reset failed")


def _lane_refusal(layers, left, top=None, base=None) -> int:
    """No staged file of the lane's own: what stays staged, and why. An empty layer is a crew lane that runs no step
    (progress.lane_scope): it holds no file. A scope that counts in another checkout (`base`, not `top`) holds no file
    of this one."""
    if layers and all(layers) and top and base and core.real(str(base)) != core.real(str(top)):
        return refuse(f"your step's scope ({'; '.join(', '.join(layer) for layer in layers)}) counts in "
                      f"{core.tilde(str(base))}, so none of the {len(left)} staged file(s) of this checkout is yours; "
                      f"they stay staged for their owner: {_few(left)}",
                      f"commit in your checkout: cd {shlex.quote(str(base))} && dev commit -m \"…\"")
    if not layers:
        return refuse(f"your crew lane has no file scope, so devkit cannot tell which of the {len(left)} staged "
                      f"file(s) are yours; they stay staged: {_few(left)}",
                      'name your files: dev commit -m "type(scope): summary" <paths>')
    if not all(layers):
        return refuse(f"your crew lane runs no step, so it holds no file: none of the {len(left)} staged file(s) is "
                      f"yours to commit, and they stay staged for their owner: {_few(left)}",
                      'ask the tech lead to assign you a step: dev crew ask "which step is mine? I need to commit …"')
    where = "; ".join(", ".join(layer) for layer in layers)
    return refuse(f"none of the {len(left)} staged file(s) is in your step's scope ({where}); they stay staged for "
                  f"their owner: {_few(left)}",
                  'stage and commit your files in one step: dev commit -m "type(scope): summary" <paths>')


# git's marks of an operation that stopped half way, in the checkout's own git folder (a worktree has its own): the
# next commit finishes it (git drops REVERT_HEAD and CHERRY_PICK_HEAD after any commit), turns into its merge commit
# (MERGE_HEAD), or lands inside it (a rebase). -> (mark, operation, how the one who started it finishes it)
_STOPPED_OPERATIONS = (
    ("rebase-merge", "rebase", "dev rebase --continue (or dev rebase --abort)"),
    ("rebase-apply", "rebase", "dev rebase --continue (or dev rebase --abort)"),
    ("MERGE_HEAD", "merge", "git merge --continue (or git merge --abort)"),
    ("CHERRY_PICK_HEAD", "cherry-pick", "git cherry-pick --continue (or git cherry-pick --abort)"),
    ("REVERT_HEAD", "revert", "git revert --continue (or git revert --abort)"),
)


def operation_in_progress(top):
    """The revert, cherry-pick, merge, rebase or `git am` this checkout is in the middle of -> (operation, its mark,
    how to finish it), or None."""
    out = core.gitout(top, "rev-parse", *[w for m, _, _ in _STOPPED_OPERATIONS for w in ("--git-path", m)])
    paths = out.splitlines()
    if len(paths) != len(_STOPPED_OPERATIONS):
        return None
    for (mark, op, how), p in zip(_STOPPED_OPERATIONS, paths):
        p = os.path.join(str(top), p)
        if not os.path.exists(p):
            continue
        if mark == "rebase-apply" and os.path.exists(os.path.join(p, "applying")):
            return "git am", mark, "git am --continue (or git am --abort)"
        return op, mark, how
    return None


def _operation_refusal(top):
    """dev commit never finishes or ends an operation that stopped half way: in a shared checkout another lane may own
    it, and devkit cannot tell who started it."""
    got = operation_in_progress(top)
    if not got:
        return None
    op, mark, how = got
    return refuse(f"a {op} in progress in this checkout ({mark}): a commit now would finish it or end it with your "
                  f"files, and devkit cannot tell who started it; nothing was staged or committed",
                  f"if you started it: {how}; if another lane did, wait until it is done, then run the same "
                  f"dev commit")


def cmd_commit(a) -> int:
    c = ctx()
    if c is None:
        return _need_repo(c)
    stopped = _operation_refusal(c.top)
    if stopped is not None:
        return stopped
    if a.unwip:
        return _unwip(c)
    if a.wip:
        return _wip(c, a)
    msgs = list(a.message or [])
    template = [f"--{k}" for k in ("why", "cause", "verified", "refs", "breaking") if getattr(a, k, None)]
    if template and not msgs:
        return refuse(f"{', '.join(template)} {'writes' if len(template) == 1 else 'write'} the message around its "
                      f"header", 'dev commit -m "type(scope): summary" --why "…" --verified "…"')
    if not msgs and not a.amend:
        return refuse("give a message", 'dev commit -m "type(scope): summary" [--why "…"] [--verified "…"]')
    g = _branch_gate(c)
    if g:
        return g
    message, removed, said = "", 0, ""
    if msgs:
        first, _, rest = msgs[0].partition("\n")
        header = first.strip()
        what = [x for x in ([rest.strip()] + msgs[1:] + list(a.body or [])) if x and x.strip()]
        v = commit_violation(c, header)
        if v:
            return refuse(v)
        cause = getattr(a, "cause", None)
        v = cause_violation(header, cause)
        if v:
            return refuse(v, f'dev commit -m {shlex.quote(header)} --why "…" --cause "<what caused it, as your '
                             f'reproduction proved>" --verified "…" (the root-cause skill)')
        refs, refused, said = _commit_refs(c, a, "\n".join(what))
        if refused is not None:
            return refused
        message, removed = strip_attribution(commit_message(header, getattr(a, "why", None) or "", what,
                                                            getattr(a, "verified", None) or "", refs,
                                                            getattr(a, "breaking", None) or "", cause or ""))
        ids = list(dict.fromkeys(_WORK_ID.findall(message)))
        if ids:
            return _task_id_refusal(ids)
    from . import identity
    try:
        lane = None if a.paths else _commit_lane(c)
    except identity.IdentityError as e:  # devkit cannot tell whose lane commits, so it commits for none of them
        # never the <paths> form, which checks no lane's scope: devkit commits for nobody until it knows who calls
        return refuse(str(e), "run dev commit again on its own, in your own call, so devkit can tell whose lane "
                              "commits; dev crew owner <path> names who holds each file")
    if lane is None and not a.paths:  # the main session: what a working lane staged stays staged for it
        names = _zsplit(_git_z(c.top, "diff", "--cached", "--name-only", "--no-renames", "-z")[1])
        if a.all:
            names += _zsplit(_git_z(c.top, "diff", "--name-only", "--no-renames", "-z")[1])
        held = _held_by_lanes(c, list(dict.fromkeys(names)))
        if held:
            return refuse(f"{len(held)} staged file(s) belong to crew members at work, and stay staged for them: " +
                          _few([f"{p} ({who})" for p, who in held]),
                          'commit only your files: dev commit -m "type(scope): summary" <paths> (naming theirs '
                          'commits them too), or wait until they finish (dev crew owner <path>)')
    if a.paths:
        gone = _staged_deletions(c.top, a.paths)
        add = [p for p in a.paths if p not in gone]
        rc, _, err = core.git(c.top, "add", "--", *add) if add else (0, "", "")
        if rc != 0:
            return fail("git add failed", err)
    elif a.all and lane:  # only the lane's tracked changes: the others' work stays unstaged
        mine = [p for p in _zsplit(_git_z(c.top, "diff", "--name-only", "--no-renames", "-z")[1])
                if _own(p, c.top, lane[1], lane[2])]
        rc, _, err = core.git(c.top, "--literal-pathspecs", "add", "-u", "--", *mine) if mine else (0, "", "")
        if rc != 0:
            return fail("git add failed", err)
    elif a.all:
        core.git(c.top, "add", "-u")
    staged = core.gitout(c.top, "diff", "--cached", "--name-only").splitlines()
    if not staged and not a.amend:
        return fail("nothing staged to commit",
                    "stage files, list them (dev commit -m … <paths>), or use -a for every tracked change")
    folder = index = None
    head, left = "", []
    if lane:
        rc, out, err = _git_z(c.top, "diff", "--cached", "--name-only", "--no-renames", "-z")
        if rc != 0:
            return fail("git diff failed", err or out)
        names = _zsplit(out)
        own = [p for p in names if _own(p, c.top, lane[1], lane[2])]
        mine = set(own)
        left = [p for p in names if p not in mine]
        if not own and not a.amend:
            return _lane_refusal(lane[1], left, c.top, lane[2])
        head = core.gitout(c.top, "rev-parse", "-q", "--verify", "HEAD")
        folder, index, err = _lane_index(c.top, head, own)
        if not folder:
            return fail("could not prepare the lane's own index", err)
    try:
        with _index_file(index):
            why = _commit_problem(c, message)
            if why:
                return refuse(why)
            scan_rules = _scan_rule_changes(c.top, a.paths or ())
            args = ["commit", "-q"] + (["--amend"] if a.amend else []) + (["-m", message] if message else ["--no-edit"])
            if a.paths:
                args += ["--", *a.paths]
            if lane and core.gitout(c.top, "rev-parse", "-q", "--verify", "HEAD") != head:
                return fail("another commit landed while this one was prepared; nothing was committed and the staged "
                            "files are as they were", "run the same dev commit again")
            pushed_before = a.amend and bool(core.gitout(c.top, "branch", "-r", "--contains", "HEAD"))
            rc, out, err = core.git(c.top, *args, timeout=900)
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
    if rc != 0:
        return fail("git commit failed", err or out)
    synced = _sync_shared_index(c.top, head, left) if lane else ""
    sha = core.gitout(c.top, "rev-parse", "--short", "HEAD")
    subject = core.gitout(c.top, "log", "-1", "--format=%s")
    files, ins, dels = _shortstat(c.top)
    ahead = _count(c.top, f"{_base_ref(c)}..HEAD") if c.has_origin else 0
    extra = [f"{files} file(s) +{ins} −{dels}", c.branch + (f" ↑{ahead}" if ahead else "")]
    if said:
        extra.append(said)
    if left:
        extra.append(f"left {len(left)} staged file(s) outside your scope for their owner: {_few(left)}")
    if removed:
        extra.append(f"removed {removed} AI-attribution line(s)")
    if synced:
        extra.append(f"the shared index still holds the old version of what you committed ({synced}): run "
                     "git reset -q -- <your committed paths>")
    if pushed_before:
        extra.append("amended a pushed commit: the next push needs dev push --force-with-lease")
    ok(f"{sha} {subject} · " + " · ".join(extra))
    if scan_rules:
        ui.warn(f"this commit changes what the secret scan sees ({_few(scan_rules)}): tell the developer")
    if message and cause_text(getattr(a, "cause", None)):  # that the commit names its root cause, never the cause
        from . import audit
        audit.record("dev.commit.cause", sha, "", "ok", commit=core.gitout(c.top, "rev-parse", "HEAD"),
                     check="cause: yes")
    return 0


def _wip(c, a) -> int:
    core.git(c.top, "add", "-A")
    staged = core.gitout(c.top, "diff", "--cached", "--name-only").splitlines()
    if not staged:
        return fail("nothing to save: the working tree is clean")
    what = (a.message[0].strip() if a.message else "") or "work in progress"
    message = (f"wip: {what}\n\nSaved by `dev commit --wip` instead of a stash (the stash is shared by every "
               f"worktree). Restore with `dev commit --unwip`; never push it.")
    why = _commit_problem(c, message)
    if why:
        return refuse(why)
    rc, out, err = core.git(c.top, "commit", "-q", "--no-verify", "-m", message, timeout=300)
    if rc != 0:
        return fail("git commit failed", err or out)
    ok(f"{core.gitout(c.top, 'rev-parse', '--short', 'HEAD')} wip saved ({len(staged)} file(s)) on "
       f"{c.branch or 'detached HEAD'} · restore: dev commit --unwip")
    return 0


def _unwip(c) -> int:
    subject = core.gitout(c.top, "log", "-1", "--format=%s")
    if not subject.lower().startswith("wip:"):
        return refuse(f"HEAD is not a WIP commit (`{subject[:60]}`)")
    if core.gitout(c.top, "branch", "-r", "--contains", "HEAD"):
        return refuse("this WIP commit is already on the remote; undoing it would rewrite pushed history")
    n = len(core.gitout(c.top, "show", "--name-only", "--format=", "HEAD").splitlines())
    if _ref_sha(c.top, "HEAD~1"):
        rc, _, err = core.git(c.top, "reset", "-q", "--mixed", "HEAD~1")
    else:
        rc, _, err = core.git(c.top, "update-ref", "-d", "HEAD")
        if rc == 0:
            core.git(c.top, "rm", "-q", "-r", "--cached", ".")
    if rc != 0:
        return fail("could not undo the WIP commit", err)
    ok(f"restored {n} file(s) from the WIP commit as uncommitted changes")
    return 0


# --------------------------------------------------------------------------- dev rebase


def _rebase_dir(top):
    for d in ("rebase-merge", "rebase-apply"):
        p = core.gitout(top, "rev-parse", "--git-path", d)
        path = Path(p) if os.path.isabs(p) else Path(top) / p
        if p and path.exists():
            return path
    return None


def _conflict_report(c, out: str) -> int:
    files = core.gitout(c.top, "diff", "--name-only", "--diff-filter=U").splitlines()
    m = re.search(r"[Cc]ould not apply ([0-9a-f]{7,})\.\.\.\s*(.*)", out)
    at = f" while applying {m.group(1)[:7]} {m.group(2).strip()[:60]}" if m else ""
    print(f"{ui.FAIL} rebase stopped: conflicts in {len(files)} file(s){at}", file=sys.stderr)
    for f in files[:10]:
        print(f"    {f}", file=sys.stderr)
    if len(files) > 10:
        print(f"    … {len(files) - 10} more", file=sys.stderr)
    print(f"  {ui.ARROW} resolve them, `git add <files>`, then `dev rebase --continue` (or `dev rebase --abort`)",
          file=sys.stderr)
    return 1


def cmd_rebase(a) -> int:
    c = ctx()
    if c is None:
        return _need_repo(c)
    env = dict(core.GIT_ENV, GIT_EDITOR="true", GIT_SEQUENCE_EDITOR="true")
    if a.cont or a.abort or a.skip:
        if not _rebase_dir(c.top):
            return refuse("no rebase in progress")
        op = "--continue" if a.cont else "--abort" if a.abort else "--skip"
        rc, out, err = core.sh(["git", "-C", c.top, "rebase", op], env=env, timeout=600)
        if rc != 0:
            if _rebase_dir(c.top):
                return _conflict_report(c, out + "\n" + err)
            return fail(f"git rebase {op} failed", err or out)
        done = {"--continue": "finished", "--abort": "aborted", "--skip": "continued after the skip"}[op]
        ok(f"rebase {done} · {core.gitout(c.top, 'branch', '--show-current') or 'detached'}"
           f" @ {core.gitout(c.top, 'rev-parse', '--short', 'HEAD')}")
        return 0
    if _rebase_dir(c.top):
        return refuse("a rebase is already in progress", "dev rebase --continue | --abort")
    if not c.branch:
        return refuse("detached HEAD: nothing to rebase", "dev branch rename <type>/<topic> creates a branch here")
    if not c.has_origin:
        return refuse("no `origin` remote to sync with")
    n = _dirty(c.top, untracked=False)
    if n:
        return refuse(f"{n} uncommitted change(s): a rebase needs a clean tree",
                      "dev commit --wip (and dev commit --unwip after the rebase)")
    fetched, err = _fetch(c)
    if not fetched:
        return fail("git fetch failed", err)
    onto = a.base or f"origin/{c.default}"
    if not _ref_sha(c.top, onto):
        return refuse(f"`{onto}` does not exist")
    if c.branch == c.default:
        ahead = _count(c.top, f"{onto}..HEAD")
        if ahead:
            return refuse(f"local `{c.branch}` has {ahead} commit(s) that are not on {onto}",
                          "move them to a branch: dev branch new <type>/<topic> --base HEAD")
        behind = _count(c.top, f"HEAD..{onto}")
        if not behind:
            ok(f"{c.branch} is up to date with {onto}")
            return 0
        rc, _, err = core.git(c.top, "merge", "--ff-only", "-q", onto)
        if rc != 0:
            return fail(f"fast-forward to {onto} failed", err)
        ok(f"{c.branch} fast-forwarded to {onto} @ {core.gitout(c.top, 'rev-parse', '--short', 'HEAD')} "
           f"({behind} new commit(s))")
        return 0
    behind = _count(c.top, f"HEAD..{onto}")
    if not behind:
        ok(f"{c.branch} is up to date with {onto}")
        return 0
    mine = _count(c.top, f"{onto}..HEAD")
    pushed = bool(_ref_sha(c.top, f"refs/remotes/origin/{c.branch}"))
    rc, out, err = core.sh(["git", "-C", c.top, "rebase", onto], env=env, timeout=600)
    if rc != 0:
        if _rebase_dir(c.top):
            return _conflict_report(c, out + "\n" + err)
        return fail(f"git rebase {onto} failed", err or out)
    tail = ["re-run the local suite: dev ci --run"]
    if pushed and mine:
        tail.insert(0, "next push: dev push --force-with-lease")
    ok(f"{c.branch} rebased on {onto} · {behind} new upstream commit(s), {mine} of yours replayed · " + " · ".join(tail))
    return 0


# --------------------------------------------------------------------------- dev push

_WIP_RE = re.compile(r"(?i)^(wip\b|fixup!|squash!|amend!)")


def _push_url(c, err: str):
    for m in re.finditer(r"remote:\s+(https?://\S+)", err or ""):
        return m.group(1)
    return None


def _pr_for(c, branch):
    if c.provider != "github":
        return None
    data, _ = gh_json(["pr", "view", branch, "-R", c.slug, "--json", "number,url,state,isDraft"], c)
    return data if isinstance(data, dict) and data.get("state") == "OPEN" else None


def _push_embargoes(c, remote: str = "origin") -> tuple:
    """What _embargo_refusal holds a push to `remote` against, read once for several refs: (every project's
    embargoes, the projects devkit cannot read, the projects whose embargoes hold a branch by its name: this
    checkout's and the one the push target's URL names)."""
    from . import backup, branches
    named = {p for p in (c.pid, backup.remote_pid(c.top, remote)) if p}
    held, unreadable = branches.every_embargo(also=named)
    return held, unreadable, named


def _target_has(c, remote: str) -> list:
    """rev-list arguments for the commits the push target has: its remote-tracking branches (another remote's
    commits are not public there); none when the target is a URL no remote here names, since nothing here says what
    it has: every embargoed commit stays held."""
    names = core.gitout(c.top, "remote").split()
    if remote not in names:
        remote = next((n for n in names if core.gitout(c.top, "config", "--get", f"remote.{n}.url") == remote), None)
    return [f"--remotes={remote}"] if remote else []


def _embargo_refusal(c, b, head, embargoes=None, remote: str = "origin"):
    """`dev push` holds the embargoes (`dev branch embargo`) of every project, whatever folder it runs in: a branch
    under embargo in this project or in the one the push target names, or one that carries any project's embargoed
    commits (also after that branch was merged elsewhere and deleted, and in a copy under another project's remote or
    none), stays on this Mac. Only the commits `remote` has count as public: one on another remote is not. A handoff
    note or audit trail devkit cannot read holds every push. `embargoes`: _push_embargoes' result when the caller
    read it once for several refs. -> the refusal's exit code, or None."""
    from . import backup
    held, unreadable, named = embargoes or _push_embargoes(c, remote)
    if unreadable:
        return refuse(backup.unreadable_words(unreadable), "dev sync, then dev push again")
    if not held:
        return None
    has = _target_has(c, remote)
    local = set(core.gitout(c.top, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())
    mine = set(core.gitout(c.top, "rev-list", head, "--not", *has).split())
    hit = backup.held_by(c.top, b, mine, held, named, local, has)
    if not hit:
        return None
    name, until, pid = hit
    when = f' until "{until}"' if until else ""
    if name == b and pid in named:
        return refuse(f"`{b}` is embargoed{when}: {held[pid][b].get('why') or 'no reason recorded'}",
                      f"dev branch embargo --lift {b}   (when it may be public)")
    of = "" if pid == c.pid else f" of {pid}"
    return refuse(f"its commits are in {name}{of}, which is embargoed{when}",
                  f"dev branch embargo --lift {name}   ({'in ' + pid + ', ' if of else ''}when it may be public)")


def cmd_push(a) -> int:
    c = ctx()
    if c is None:
        return _need_repo(c)
    return push_branch(c, lease=a.force_with_lease, ci_passed=a.ci_passed, dry_run=a.dry_run,
                       allow_behind=a.allow_behind)


def push_branch(c, lease=False, ci_passed=False, dry_run=False, allow_behind=False) -> int:
    b = c.branch
    if not b:
        return refuse("detached HEAD: nothing to push", "dev branch rename <type>/<topic> creates a branch here")
    if not c.has_origin:
        return refuse("no `origin` remote")
    if b == c.default or b in gitrules.PERMANENT_BRANCHES:
        return refuse(f"`{b}` is the default branch: changes go through a branch and a PR",
                      "dev branch new <type>/<topic> (only when the user explicitly asks: plain `git push`)")
    v = gitrules.branch_violation(b)
    if v:
        return refuse(v.split(" Rename it:")[0], "dev branch rename <type>/<topic> before pushing")
    fetched, err = _fetch(c)
    if not fetched:
        return fail("git fetch failed; not pushing on stale remote state", err)
    head = _ref_sha(c.top, "HEAD")
    remote = _ref_sha(c.top, f"refs/remotes/origin/{b}")
    if remote == head:
        if not core.gitout(c.top, "rev-parse", "--abbrev-ref", "@{u}"):
            core.git(c.top, "branch", f"--set-upstream-to=origin/{b}")
        ok(f"{b} is already on origin @ {head[:7]} · nothing to push")
        return 0
    if remote and _is_ancestor(c.top, head, remote):
        return refuse(f"origin/{b} has {_count(c.top, f'HEAD..{remote}')} commit(s) you do not have",
                      f"git merge --ff-only origin/{b}")
    diverged = bool(remote) and not _is_ancestor(c.top, remote, head)
    if diverged and not lease:
        return refuse(f"`{b}` has diverged from origin/{b} (rebased or amended)",
                      "dev push --force-with-lease (on your own branch only)")
    if diverged:
        me = _me_email(c.top)
        others = sorted({ln.split("\t", 1)[1] for ln in core.gitout(c.top, "log", "--format=%ae\t%an",
                                                                     f"HEAD..{remote}").splitlines()
                         if "\t" in ln and ln.split("\t", 1)[0].lower() != me})
        if others:
            return refuse(f"the force push would drop commits by {', '.join(others)} on origin/{b}",
                          f"integrate them first: git rebase origin/{b}")
    base = _base_ref(c)
    excl = [base] + ([remote] if remote and not diverged else [])
    log = core.gitout(c.top, "log", "--format=%h\t%s", "HEAD", "--not", *excl).splitlines()
    wip = [ln for ln in log if _WIP_RE.match(ln.split("\t", 1)[-1])]
    if wip:
        return refuse(f"{len(wip)} WIP/fixup commit(s) would be pushed ({wip[0].replace(chr(9), ' ')[:60]})",
                      "dev commit --unwip and commit properly (WIP commits never reach the remote)")
    behind = _count(c.top, f"HEAD..{base}")
    if behind and not remote and not allow_behind:
        return refuse(f"`{b}` is {behind} commit(s) behind {base}: rebase before review",
                      "dev rebase, re-run the local suite, then dev push (or --allow-behind)")
    held = _embargo_refusal(c, b, head)
    if held:
        return held
    ev = evidence(c, host_only=True) if dry_run else _evidence_or_attest(c, ci_passed, "push")
    if not ev and not (dry_run and ci_passed):
        return no_evidence(c, "push")
    args = ["-u", "origin", b] + ([f"--force-with-lease={b}:{remote}"] if diverged else [])
    what = f"{len(log)} commit(s)" + (" · force-with-lease" if diverged else "") + (" · first push" if not remote else "")
    if dry_run:
        ev_text = describe_evidence(ev) if ev else "attested with --ci-passed (recorded on the real push)"
        ok(f"dry run: would push {b} → origin ({what}) · evidence: {ev_text}" +
           (f" · {behind} behind {base}" if behind else ""))
        return 0
    rc, out, err = core.git(c.top, "push", *args, timeout=900)
    if rc != 0:
        return fail(f"git push failed", err or out)
    url = _push_url(c, err)
    pr = _pr_for(c, b)
    tail = []
    if pr:
        tail.append(f"PR #{pr['number']} {pr['url']}")
        tail.append("watch: dev pr checks --watch")
    else:
        if url:
            tail.append(url)
        tail.append("open the PR: dev pr create")
    if behind:
        tail.append(f"{behind} behind {base}: dev rebase before review")
    ok(f"pushed {b} → origin ({what}) @ {head[:7]} · " + " · ".join(tail))
    return 0


# --------------------------------------------------------------------------- dev ci --run | --mark-passed | --evidence
#
# The workflow `run:` steps are executed locally only when that is safe and meaningful: workflows triggered by
# push/PR, bash steps, no `${{ }}` expressions, no secrets, nothing that publishes, deploys, pushes or installs
# system packages, and no dependency reinstall (your local environment is used). Steps that cannot run here are
# listed; when one of them could be a real check, no evidence is recorded and you run it yourself, then
# `dev ci --mark-passed`.

CI_TRIGGERS = {"push", "pull_request", "pull_request_target", "merge_group"}


def _checks_changes(event: str, cfg) -> bool:
    """Whether a workflow's trigger can run on a change: a push of a branch (a tag filter alone runs on tags only), a
    pull request while it is open (`types: [closed]` alone runs after it). A push limited to some branches counts:
    what it checks runs once the change lands there."""
    if event not in CI_TRIGGERS:
        return False
    cfg = cfg if isinstance(cfg, dict) else {}
    if event == "push":
        return not ({"tags", "tags-ignore"} & set(cfg)) or bool({"branches", "branches-ignore"} & set(cfg))
    if event in ("pull_request", "pull_request_target"):
        from . import pipelines
        return set(pipelines._pr_types(cfg)) != {"closed"}
    return True


def runs_on_change(text: str, named=()) -> bool:
    """Whether a workflow file can run on a change (_checks_changes), by its parsed triggers; by `named`, the triggers
    another reader found, when devkit cannot parse the file."""
    from . import pipelines
    try:
        tree = pipelines.load_yaml(text)
    except Exception:  # noqa: BLE001 - as plan_workflow
        tree = None
    events = pipelines._gh_events(tree.get("on", tree.get(True))) if isinstance(tree, dict) else {}
    return any(_checks_changes(e, cfg) for e, cfg in (events or {e: None for e in named}).items())


def _event_words(events: dict) -> str:
    """A workflow's events by name, with the filter that keeps a push or a pull request from being a change."""
    limit = {"push": "push (tags only)", "pull_request": "pull_request (closed only)",
             "pull_request_target": "pull_request_target (closed only)"}
    return ", ".join(limit.get(e, e) for e in sorted(events)) or "?"


_DEPLOY_JOB = re.compile(r"(?i)(deploy|release|publish|pages|upload|docker[-_ ]?push|promote)")
_SIDE_EFFECT = re.compile(r"(?i)("
                          r"\b(npm|pnpm|yarn|bun)\s+publish\b|\bdocker\s+(push|login)\b|\b(twine|flit)\s+upload\b|"
                          r"\b(poetry|cargo|gem|dotnet\s+nuget)\s+(publish|push)\b|\bgh\s+\w+|\bgit\s+(push|tag|commit|config)\b|"
                          r"\b(kubectl|helm|terraform|tofu|pulumi|flyctl|vercel|netlify|firebase|heroku|serverless|sls|"
                          r"ansible-playbook|eksctl)\b|\b(aws|gcloud|gsutil|az)\s|\bsudo\b|\b(apt-get|apt|yum|dnf|apk|choco|"
                          r"brew)\s+(install|update|upgrade|add)\b|\b(curl|wget)\b[^|\n]*\|\s*(ba|z)?sh\b|\b(ssh|scp|rsync)\s|"
                          r"\bcodecov\b|\bcoveralls\b|\bmvnw?\b[^\n]*\bdeploy\b|\bgradlew?\b[^\n]*\bpublish)")
_PLUMBING = re.compile(r"\$\{?GITHUB_(ENV|OUTPUT|PATH|STEP_SUMMARY|STATE)\b")
_INSTALL = re.compile(r"(?i)^\s*(npm\s+(ci|install|i)\b|pnpm\s+(i|install)\b|yarn(\s+install)?\s*($|--)|bun\s+install|"
                      r"pip3?\s+install|python3?\s+-m\s+pip\s+install|uv\s+(sync|(pip|tool)\s+install)|pipx\s+install|poetry\s+install|"
                      r"pipenv\s+install|bundle\s+install|composer\s+install|go\s+mod\s+download|corepack\s+enable)")
_SAFE_EXPR = {"github.workspace": None, "runner.temp": None, "runner.os": "macOS", "github.event_name": "pull_request"}


def _ind(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _scalar(v: str) -> str:
    """A one-line YAML value: a quoted one up to its closing quote, unescaped, so a comment after it (`"1" # note`)
    is not part of it; a plain one without its trailing comment."""
    v = v.strip()
    if v[:1] in ("'", '"'):
        from . import pipelines
        end = pipelines._qend(v, 0)
        if end is not None and v[end + 1:].strip()[:1] in ("", "#"):
            return pipelines._unquote(v[:end + 1])
    return re.sub(r"\s+#.*$", "", v)


def _mapping(lines, start, end) -> dict:
    """Block mapping in lines[start:end] -> {key: (value, body_start, body_end)} at its first indentation."""
    items, i, base = {}, start, None
    while i < end:
        s = lines[i].strip()
        if not s or s.startswith("#"):
            i += 1
            continue
        ind = _ind(lines[i])
        if base is None:
            base = ind
        if ind < base:
            break
        if ind == base and not s.startswith("- ") and ":" in s:
            key, _, val = s.partition(":")
            j = i + 1
            while j < end and (not lines[j].strip() or _ind(lines[j]) > base):
                j += 1
            items[key.strip().strip("'\"")] = (val.strip(), i + 1, j)
            i = j
        else:
            i += 1
    return items


def _sequence(lines, start, end) -> list:
    """Block sequence -> list of item line lists, each re-indented as a mapping."""
    out, i, base = [], start, None
    while i < end:
        s = lines[i].strip()
        if not s or s.startswith("#"):
            i += 1
            continue
        ind = _ind(lines[i])
        if base is None:
            base = ind
        if ind < base:
            break
        if ind == base and s.startswith("-"):
            j = i + 1
            while j < end and (not lines[j].strip() or _ind(lines[j]) > base):
                j += 1
            first = " " * (base + 2) + s[1:].lstrip()
            out.append([first] + lines[i + 1:j])
            i = j
        else:
            i += 1
    return out


def _value(lines, entry) -> str:
    """The text of a _mapping entry's value as YAML reads it, on one line (_scalar) or on several: a block scalar
    (`|`, `>-`, …), a quoted or a plain value that goes on below its key. A mapping, a list, or a value devkit's YAML
    reader refuses keeps its first line."""
    val, start, end = entry
    if any(ln.strip() for ln in lines[start:end]) and val[:1] not in ("[", "{"):
        from . import pipelines
        try:
            node, _ = pipelines._Parser(lines[:end]).value(start - 1, _ind(lines[start - 1]), val, False)
        except (pipelines.YamlError, IndexError, RecursionError):
            node = None
        if isinstance(node, str):
            return node
    return _scalar(val)


def _env(lines, entry) -> dict:
    if not entry:
        return {}
    val, s, e = entry
    if val and val.startswith("{"):
        return {}
    return {k: _value(lines, v) for k, v in _mapping(lines, s, e).items()}


def _defaults_wd(lines, entry):
    if not entry:
        return None
    run = _mapping(lines, entry[1], entry[2]).get("run")
    wd = _mapping(lines, run[1], run[2]).get("working-directory") if run else None
    return _value(lines, wd).strip() if wd else None


# Values the local run produces itself, which later jobs and steps read: needs.<job>.outputs.<name> and
# needs.<job>.result, steps.<id>.outputs.<name>, .outcome and .conclusion, and matrix.<key> in a matrix that an
# expression gives (fromJSON(needs.plan.outputs.…)). run_local_ci evaluates them as the run gets there; an expression
# on any other context keeps its old treatment, and a fixed matrix still runs once.
_RUN_VALUES = re.compile(r"(?<![\w.-])(?:needs|steps|matrix)\.")
_NEEDS_OR_STEPS = re.compile(r"(?<![\w.-])(?:needs|steps)\.")
_RUN_NAME = re.compile(r"(?<![\w.-])(?:needs|steps|matrix)(?:\.[\w-]+)+")
_EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.S)


def _reads(text, which=_RUN_VALUES) -> bool:
    """Does an expression in `text` (inside `${{ }}`) read one of the run's own values?"""
    return any(which.search(m.group(1)) for m in _EXPR.finditer(text or ""))


def plan_workflow(text: str, fname: str, root: str) -> list:
    """-> jobs [{workflow, file, job, id, needs, cond, decide, outputs, matrix, title, never, steps: [{name, run, cwd,
    env, skip, blocking, id, dynamic, never, outputs_read}], skip, blocking}] for one workflow. A job whose `if:` reads
    needs (decide) or whose matrix is an expression, and a step whose script, variables, `if:` or folder read needs,
    steps or such a matrix (dynamic), are settled by run_local_ci when the run gets there."""
    from . import ci, pipelines
    wf = ci.parse_workflow(text)
    lines = text.splitlines()
    top = _mapping(lines, 0, len(lines))
    try:
        tree = pipelines.load_yaml(text)
    except Exception:  # noqa: BLE001 - a file the reader cannot parse keeps the line reading below
        tree = None
    trees = tree.get("jobs") if isinstance(tree, dict) and isinstance(tree.get("jobs"), dict) else {}
    name = wf.get("name") or fname
    # the parsed events, with their filters; the line reader's names when devkit cannot parse the file
    events = pipelines._gh_events(tree.get("on", tree.get(True))) if isinstance(tree, dict) else {}
    events = events or {e: None for e in wf.get("on") or []}
    wf_env = _env(lines, top.get("env"))
    wf_wd = _defaults_wd(lines, top.get("defaults"))
    jobs_entry = top.get("jobs")
    if not jobs_entry:
        return []
    jobs = []
    for jid, (_, js, je) in _mapping(lines, jobs_entry[1], jobs_entry[2]).items():
        jm = _mapping(lines, js, je)
        jt = trees.get(jid) if isinstance(trees.get(jid), dict) else {}
        title = _value(lines, jm["name"]).strip() if "name" in jm else ""
        jname = re.sub(r"\$\{\{[^}]*\}\}", "", re.sub(r"\s*\([^()]*\$\{\{[^}]*\}\}[^()]*\)", "", title or jid)).strip()
        jname = jname or jid
        strategy = jt.get("strategy") if isinstance(jt.get("strategy"), dict) else {}
        matrix = strategy.get("matrix")
        outputs = jt.get("outputs") if isinstance(jt.get("outputs"), dict) else {}
        cond = _value(lines, jm["if"]).strip() if "if" in jm else ""
        job = {"workflow": name, "file": fname, "job": jname, "steps": [], "skip": None, "blocking": False,
               "id": jid, "needs": [str(n) for n in pipelines._as_list(jt.get("needs"))], "cond": cond,
               "decide": False, "never": False, "outputs": {str(k): str(v) for k, v in outputs.items()},
               "matrix": matrix.strip() if isinstance(matrix, str) and "${{" in matrix else None,
               "title": title if "${{" in title else "",
               "timeout": _minutes(_scalar(jm["timeout-minutes"][0])) if "timeout-minutes" in jm else None}
        jobs.append(job)
        runs_on = _scalar(jm["runs-on"][0]) if "runs-on" in jm else ""
        verdict = _condition(cond) if cond and not _NEEDS_OR_STEPS.search(cond) else ""
        # its own `if:` is false on a pull request: skipped on GitHub too, whatever else keeps it from running here,
        # so the jobs that need it are skipped as well (_skip_dependents)
        job["never"] = verdict == "never"
        if not any(_checks_changes(e, cfg) for e, cfg in events.items()):
            job["skip"] = f"workflow runs on {_event_words(events)}, not on push or pull requests"
        elif "uses" in jm and not job["never"]:
            job.update(skip=f"calls the reusable workflow {_scalar(jm['uses'][0])}", blocking=True)
        elif _DEPLOY_JOB.search(jid + " " + jname):
            job["skip"] = "deploy/publish job"
        elif "windows" in runs_on.lower():
            job["skip"] = "Windows runner (not reproducible on macOS)"
        elif cond and _NEEDS_OR_STEPS.search(cond):
            job["decide"] = True  # it reads what the jobs it needs produced: settled when the run gets there
        elif cond and verdict != "run":
            job.update(skip=f"conditional job (if: {cond[:50]})", blocking=verdict == "unknown")
        if job["skip"]:
            continue
        job_env = dict(wf_env, **_env(lines, jm.get("env")))
        job_wd = _defaults_wd(lines, jm.get("defaults")) or wf_wd
        steps_entry = jm.get("steps")
        if not steps_entry:
            continue
        dynamic = _RUN_VALUES if job["matrix"] else _NEEDS_OR_STEPS
        read = set(re.findall(r"(?<![\w.-])steps\.([\w-]+)\.outputs\b", "\n".join(lines[js:je])))
        for item in _sequence(lines, steps_entry[1], steps_entry[2]):
            sm = _mapping(item, 0, len(item))
            sid = _scalar(sm["id"][0]) if "id" in sm else ""
            st = {"job": jname, "name": "", "run": None, "cwd": root, "env": {}, "skip": None, "blocking": False,
                  "dropped": [], "id": sid, "dynamic": False, "never": False, "outputs_read": sid in read,
                  "timeout": _minutes(_scalar(sm["timeout-minutes"][0])) if "timeout-minutes" in sm else None,
                  "job_timeout": job["timeout"],
                  # a literal matrix runs once here, its values unset: the job's timeout is one leg's, not this run's
                  "one_leg": bool(matrix) and not job["matrix"]}
            if "uses" in sm:
                st.update(name=_scalar(sm["uses"][0]), skip="setup")
                job["steps"].append(st)
                continue
            if "run" not in sm:
                continue
            run = _value(item, sm["run"]).strip("\n")
            st["run"] = run
            st["name"] = _value(item, sm["name"]).strip() if "name" in sm else run.splitlines()[0][:60] if run else "run"
            st["env"] = dict(job_env, **_env(item, sm.get("env")))
            shell = _scalar(sm["shell"][0]) if "shell" in sm else ""
            scond = _value(item, sm["if"]).strip() if "if" in sm else ""
            wd = _value(item, sm["working-directory"]).strip() if "working-directory" in sm else job_wd
            if (scond and dynamic.search(scond)) or any(_reads(v, dynamic) for v in [run, wd, *st["env"].values()]):
                st.update(dynamic=True, raw={"run": run, "shell": shell, "if": scond, "wd": wd})
                job["steps"].append(st)
                continue
            st["skip"], st["blocking"], here, st["dropped"] = _step_plan(run, shell, scond, wd, root, st["env"],
                                                                         outputs_read=st["outputs_read"])
            st["never"] = bool(st["skip"]) and bool(scond) and _condition(scond) == "never"
            if not st["skip"] and wd:
                st["cwd"] = str(Path(root) / wd)
            st["run"] = _expand(here, root)
            job["steps"].append(st)
    return jobs


_DRAFT_GATE = re.compile(r"\s*(&&\s*)?(github\.event\.pull_request\.draft\s*==\s*false|!\s*github\.event\.pull_request"
                         r"\.draft)\b(\s*&&)?\s*")


# What devkit knows of the run a ready pull request starts, for an `if:` that reads no job's or step's result. The
# objects of other events are null there. The runner's OS and the pull request's number, branches and labels are not
# known: an `if:` that depends on them stays unknown.
_PR_CONTEXT = {"github.event_name": "pull_request", "github.event.pull_request.draft": False,
               "github.ref": "refs/pull/0/merge", "github.ref_name": "0/merge", "github.ref_type": "branch",
               "inputs.": None, "github.event.inputs.": None, "github.event.schedule": None,
               "github.event.release.": None, "github.event.workflow_run.": None}


def _condition(cond: str) -> str:
    """'run' | 'never' (only on other events, or only after a failure) | 'unknown'."""
    from . import pipelines
    known = pipelines.eval_if(cond, _PR_CONTEXT, _status_fns(False))
    if known is not None:
        return "run" if known else "never"
    c = cond.replace("${{", "").replace("}}", "").strip()
    # the draft gate (`dev ci init`) holds for a ready PR and a push: judge what is left
    c = re.sub(r"^\((.*)\)$", r"\1", _DRAFT_GATE.sub("", c).strip()).strip()
    if not c or re.fullmatch(r"(always|success)\(\)", c):
        return "run"
    if re.fullmatch(r"(failure|cancelled)\(\)", c):
        return "never"
    if "pull_request" in c and "!=" not in c:
        return "run"
    return "unknown"  # a word such as `release` or `github.ref` in it proves nothing: github.head_ref can hold it


def _expand(run: str, root: str) -> str:
    import tempfile
    vals = dict(_SAFE_EXPR, **{"github.workspace": root, "runner.temp": tempfile.gettempdir()})
    return re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", lambda m: vals.get(m.group(1), m.group(0)), run)


_PRUNABLE = frozenset({"system", "image", "container", "volume", "network", "builder", "buildx"})
_SHELL_VAR = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
_BARE_VAR = re.compile(r"\$([A-Za-z_]\w*)")
# what `${…}` holds that _expand_params resolves: a name, then a default (`-`, `=`) or an alternate (`+`) word, the
# colon form also for an empty value
_PARAM = re.compile(r"([A-Za-z_]\w*)(?:(:?[-=+])(.*))?", re.S)
_UNKNOWN = "$"  # the value of a variable this Mac cannot tell: a path through it stays unknown (_shell_path)


def _home_tilde(word: str) -> str:
    return os.path.expanduser("~") + word[1:] if word == "~" or word.startswith("~/") else word


def _brace_end(text: str, i: int) -> int:
    """The index of the `}` that closes the `${` whose content starts at text[i], or -1 when it does not close."""
    depth = 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text.startswith("${", i):
            depth += 1
            i += 2
            continue
        if text[i] == "}":
            depth -= 1
            if not depth:
                return i
        i += 1
    return -1


def _expand_params(text: str, env: dict) -> str:
    """`text` with its variables expanded as the shell does here, from `env`: `$VAR`, `${VAR}` (unset is empty), the
    defaults `${VAR-word}` and `${VAR=word}` (the word when VAR is unset; with a colon, also when it is empty) and the
    alternates `${VAR+word}` and `${VAR:+word}`, whose word starts with `~` for the home folder. Any other expansion (a
    command's output, `${#VAR}`, `${VAR%…}`, `$1`) keeps its `$`, so a path through it stays one this Mac cannot
    tell."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text[i] != "$":
            out.append(text[i])
            i += 1
            continue
        bare = _BARE_VAR.match(text, i)
        if bare:
            out.append(env.get(bare.group(1)) or "")
            i = bare.end()
            continue
        end = _brace_end(text, i + 2) if text.startswith("${", i) else -1
        param = _PARAM.fullmatch(text, i + 2, end) if end > 0 else None
        if not param:
            out.append("$")
            i += 1
            continue
        name, op, word = param.groups()
        value = env.get(name)
        given = value is not None and (value != "" or not op or not op.startswith(":"))
        if not op:
            out.append(value or "")
        elif op[-1] in "-=":
            out.append(value if given else _expand_params(_home_tilde(word), env))
        else:
            out.append(_expand_params(_home_tilde(word), env) if given else "")
        i = end + 1
    return "".join(out)


def _shell_path(word: str, cwd, env: dict):
    """The absolute path a shell word names, as the shell expands it here: `~`, and the variables _expand_params
    resolves from `env` (an unset variable is empty, so `"$UNSET/"` is `/`; `${TMPDIR:-/tmp}` is TMPDIR, or /tmp
    when it is unset or empty). None when this Mac cannot tell: a command's output (the shell reader leaves a `$`
    for `$(…)`), another expansion, a variable whose value is not known here, or a folder `cd` went to that is not
    known."""
    word = _expand_params(_home_tilde(word), env)
    if "$" in word or "`" in word or word.startswith("~") or (cwd is None and not os.path.isabs(word)):
        return None
    return os.path.realpath(os.path.join(cwd or "/", word))


_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
_OS_PACKAGERS = frozenset({"apt-get", "apt", "aptitude", "yum", "dnf", "microdnf", "apk", "zypper", "snap", "brew",
                           "port", "choco", "winget", "scoop"})
_PACKAGER_VERBS = frozenset({"install", "reinstall", "upgrade", "update", "dist-upgrade", "full-upgrade", "add",
                             "remove", "uninstall", "purge", "autoremove", "del", "tap", "bundle", "link"})
_GIT_CONFIG_READS = frozenset({"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l", "get", "list"})


def _segments(run: str, depth: int = 0):
    """(the words as written, the command they run) for each command of a step's script, read by the shell reader's command
    reader (read-only use: it unwraps env, sudo, nice, npx, uv run, if/then and the like). The script a shell runs
    with `-c` is read too, wherever it sits (`xvfb-run bash -c '…'`, `dbus-run-session -- bash -c '…'`)."""
    for argv, _ in shellparse.split_commands(run) or []:
        argv = list(argv)
        yield argv, shellparse.unwrap(argv)
        if depth < 3:
            for i, w in enumerate(argv[:-2]):
                if os.path.basename(w) in _SHELLS and re.fullmatch(r"-[a-z]*c[a-z]*", argv[i + 1]):
                    yield from _segments(argv[i + 2], depth + 1)
                    break


def _as_root(argv) -> bool:
    """The words run their command with sudo or doas, after any VAR=value assignments and env."""
    for w in argv:
        b = os.path.basename(w)
        if b in ("sudo", "doas"):
            return True
        if not (b == "env" or (re.match(r"[A-Za-z_]\w*=", w))):
            return False
    return False


# what a hosted runner runs as root to set itself up: services, kernel settings, system files and folders
_ROOT_SETUP = frozenset({"systemctl", "service", "sysctl", "chown", "chmod", "chgrp", "chattr", "setfacl", "mkdir", "ln",
                         "tee", "cp", "mv", "install", "touch", "truncate", "sed", "dd", "tar", "unzip", "curl", "wget",
                         "mount", "umount", "swapoff", "swapon", "fallocate", "mkswap", "modprobe", "usermod",
                         "useradd", "groupadd", "update-alternatives", "update-ca-certificates", "xcode-select",
                         "locale-gen", "update-locale", "dpkg", "dpkg-reconfigure", "rpm", "ldconfig", "timedatectl",
                         "hostnamectl", "launchctl", "killall", "pkill", "kill", "add-apt-repository", "apt-key",
                         "debconf-set-selections", "gpg", "snap", "rm", "rmdir", "unlink", "ufw", "iptables",
                         "defaults", "installer", "hdiutil", "spctl", "pmset", "scutil", "dscl", "Xvfb", "psql",
                         "createuser", "createdb", "mysql", "mysqladmin"})
_SETUP_SCRIPT = re.compile(r"(?i)install|setup|set-up|prepare|provision|bootstrap|deps|dependencies|free[-_]?(?:disk|"
                           r"space)|clean|configure|init")
_SERVICE_VERBS = frozenset({"install", "setup", "start", "stop", "restart", "reload", "enable", "disable"})
# commands that only report or steer the shell: next to the runner's setup they do not make a step a check
# (`source` and `.` run a script, so they are checks; a command or process substitution makes its piece one too)
_INFO = frozenset({"echo", "printf", "true", ":", "cd", "pushd", "popd", "export", "set", "unset", "shopt", "alias",
                   "sleep", "pwd", "ls", "df", "du", "free", "uname", "whoami", "id", "date", "env",
                   "printenv", "nproc", "which", "type", "hash", "sw_vers", "lscpu", "ulimit", "umask", "test", "[",
                   "[[", "wait", "exit", "return", "local", "declare", "readonly", "trap", "cat"})
_VERSION_ARGS = (["--version"], ["version"], ["-V"], ["-v"], ["--help"], ["-h"])
# a download piped into a shell: the installer scripts of trivy, syft, grype, gitleaks, rustup and the like
_PIPED_INSTALLER = re.compile(r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:ba|z|da|k)?sh\b")
_LEAD_WORDS = re.compile(r"^(\s*)((?:(?:then|do|else|elif|if|while|until|time|!|\{)\s+)*)")
_TANGLED = "a check and runner setup{} that devkit cannot separate: the check cannot run here without the setup"
# a Linux runner's own system setup, which a Mac has no use for: the caches of fonts, libraries, MIME types and icons,
# its locales, alternatives and certificate store (a desktop app's CI installs fonts, then runs fc-cache)
_LINUX_SETUP = frozenset({"fc-cache", "ldconfig", "update-alternatives", "locale-gen", "update-locale",
                          "update-ca-certificates", "update-mime-database", "update-desktop-database",
                          "gtk-update-icon-cache"})
# commands that write files, and which operands they write: every one, the last (a copy's destination), or the
# file its of= operand names (dd, which writes to its output without one)
_WRITERS = {"mkdir": "all", "touch": "all", "tee": "all", "cp": "last", "mv": "last", "ln": "last", "install": "last",
            "rsync": "last", "dd": "of"}
# the commands that fetch or unpack what the runner's setup writes into a system folder as root (`curl … | gpg
# --dearmor | sudo tee /etc/apt/keyrings/…`): next to them, such a write is still setup, not a check's output
_SETUP_FEEDS = frozenset({"curl", "wget", "gpg"})


def _written(words, how: str) -> list:
    """The operands a writing command (_WRITERS) writes: its -t / --target-directory folder, else every operand
    (`install -d` too), the last of two or more, or the files its of= operands name."""
    if how == "of":
        return [w[3:] for w in words[1:] if w.startswith("of=") and w[3:]]
    ops, flags, target, opts, i = [], [], None, True, 1
    while i < len(words):
        w = words[i]
        if opts and w == "--":
            opts = False
        elif opts and w in ("-t", "--target-directory") and i + 1 < len(words):
            target, i = words[i + 1], i + 1
        elif opts and w.startswith("--target-directory="):
            target = w.split("=", 1)[1]
        elif opts and w.startswith("-") and w != "-":
            flags.append(w)
        else:
            ops.append(w)
        i += 1
    if target is not None:
        return [target]
    if os.path.basename(words[0]) == "install" and {"-d", "--directory"} & set(flags):
        how = "all"
    return ops if how == "all" else ops[-1:] if len(ops) > 1 else []


def _nested_script(argv):
    """The script the words hand to a shell (`bash -c '…'`, `xvfb-run sh -c '…'`), or None."""
    for i, w in enumerate(argv[:-2]):
        if os.path.basename(w) in _SHELLS and re.fullmatch(r"-[a-z]*c[a-z]*", argv[i + 1]):
            return argv[i + 2]
    return None


def _substitutions(code: str) -> list:
    """The scripts that the command and process substitutions in `code` run, nested ones too: `$(…)` and `…` outside
    single quotes, `<(…)` and `>(…)` outside quotes. The shell reader keeps a quoted `$(…)`, backticks and
    `<(…)` inside a word and drops `> >(…)`, so they are read from the text. An arithmetic `$((…))` runs none."""
    out, stack, i, n = [], [], 0, len(code)  # stack: (what is open, where its script starts)
    while i < n:
        ch, top = code[i], (stack[-1][0] if stack else None)
        if top in ("'", "$'"):
            if ch == "\\" and top == "$'":
                i += 1
            elif ch == "'":
                stack.pop()
        elif ch == "\\":
            i += 1
        elif ch == "#" and top in (None, "sub", "(", "`") and (i == 0 or code[i - 1] in " \t\n;&|()"):
            j = code.find("\n", i)  # a comment runs to the end of its line
            i = n if j < 0 else j
            continue
        elif top == "`" and ch == "`":
            out.append(code[stack.pop()[1]:i])
        elif top == '"' and ch == '"':
            stack.pop()
        elif code.startswith("$((", i):
            stack.append(("((", i))
            i += 2
        elif code.startswith("$(", i) or (top != '"' and code[i:i + 2] in ("<(", ">(")):
            stack.append(("sub", i + 2))
            i += 1
        elif ch == "`":
            stack.append(("`", i + 1))
        elif top == '"':
            pass
        elif ch in "'\"":
            stack.append(("$'" if ch == "'" and code[i - 1:i] == "$" else ch, i))
        elif ch == "(":
            stack.append(("(", i))
        elif top == "((" and code.startswith("))", i):
            stack.pop()
            i += 1
        elif ch == ")" and top in ("sub", "("):
            start = stack.pop()[1]
            if top == "sub":
                out.append(code[start:i])
        i += 1
    return out + [code[start:] for what, start in stack if what in ("sub", "`")]  # unclosed: the rest runs


_WRAPPED = "__devkit_wrapped__"  # where a wrapper script runs the command it was given
_RUNS_ITS_ARGUMENTS = re.compile(r'"\$(?:@|\{@\})"|\$(?:@|\{@\})')


def _wrapper_script(words, state):
    """A script of the checkout that the words run with a command as its arguments, and that runs them as a command
    ("$@" first: `timeout 900 "$@"`, `exec "$@"`), as retry wrappers do (`bash .github/scripts/apt-retry.sh npx
    playwright install-deps chromium`) -> (its text with each place it runs them marked, the command), or None. A
    script that only passes its arguments on (`pytest "$@"`, gradlew's `exec "$JAVACMD" "$@"`) is not one."""
    if not state or not words:
        return None
    i = 0
    if os.path.basename(words[0]) in _SHELLS:
        i = 1
        while i < len(words) and words[i].startswith("-") and words[i] != "--":
            if re.fullmatch(r"-[a-z]*c[a-z]*", words[i]):
                return None  # `bash -c '…'`: _nested_script reads it
            i += 1
        i += words[i:i + 1] == ["--"]
    elif "/" not in words[0]:
        return None  # a command on the PATH, not a script of the checkout
    args = words[i + 1:]
    path = _shell_path(words[i], state["here"], state["env"]) if i < len(words) else None
    if not args or not path or not path.startswith(state["top"] + os.sep) or not os.path.isfile(path):
        return None
    try:
        with open(path, errors="replace") as fh:
            text = fh.read(65536)
    except OSError:
        return None
    if not _RUNS_ITS_ARGUMENTS.search(text):
        return None
    pieces = _top_pieces(text)  # without its comments: the command reader takes a quote in a comment for code
    code = "".join(p["code"] + p["sep"] for p in pieces) if pieces is not None else \
        re.sub(r"(?m)^\s*#.*$", "", text)
    code = _RUNS_ITS_ARGUMENTS.sub(_WRAPPED, code)
    cmds = shellparse.split_commands(code)
    if not cmds or not any(shellparse.unwrap(list(argv))[:1] == [_WRAPPED] for argv, _ in cmds):
        return None
    return code, args


def _commands(code: str, as_root: bool = False, depth: int = 0, state=None, wrapped=None):
    """(the words as written, the command they run, whether it runs as root, whether it holds a script of its own, its
    redirects) for each command of `code`, with the commands of the scripts it holds: the one a shell runs with `-c`
    (see _segments), and, with `state` (the step's folder and variables), a wrapper script of the checkout that runs
    the command it is given (see _wrapper_script), with that command where the script runs it (`wrapped`). The
    redirects are (the files `>`, `>>`, `2>`, `&>` write, whether the shell that opens them runs as root): the shell
    opens them, so `sudo pytest > ~/log` writes as the developer, and a `sudo sh -c` script's redirects as root.
    A subshell keeps what it sets: the variables and the folder (`state`) a command inside `$(…)`, `( … )` or one
    element of a pipeline sets hold for the rest of that subshell only, as the shell runs them."""
    levels = []
    kept = []  # `state` where each open subshell started: the shell has it again after the subshell's `)`
    piped, before = False, 0  # the command before ended in a pipe, at subshell level `before`
    for (argv, targets, op, _), level in zip(shellparse.split_commands(code, ops=True, depths=levels) or [], levels):
        if state is not None:
            while len(kept) > level:
                _restore(state, kept.pop())
            while len(kept) < level:
                kept.append(_saved(state))
        pipe = op.strip("()") in ("|", "|&")
        own = _saved(state) if state is not None and (pipe or (piped and level == before)) else None
        piped, before = pipe, level
        argv = list(argv)
        if wrapped and _WRAPPED in argv:
            k = argv.index(_WRAPPED)
            argv = argv[:k] + list(wrapped) + argv[k + 1:]
        root = as_root or _as_root(argv)
        words = shellparse.unwrap(argv)
        script = _nested_script(argv)
        wrapper = _wrapper_script(words, state) if script is None and depth < 3 else None
        yield argv, words, root, script is not None or wrapper is not None, (list(targets), as_root)
        if script is not None and depth < 3:
            yield from _commands(script, root, depth + 1, state, wrapped)
        elif wrapper:  # the command it is given first, so a skip names it; then the script around it
            yield from _commands(" ".join(shlex.quote(w) for w in wrapper[1]), root, depth + 1, state)
            yield from _commands(wrapper[0], root, depth + 1, state, wrapper[1])
        if own is not None:  # a pipeline element runs in a subshell of its own
            _restore(state, own)
    while kept:
        _restore(state, kept.pop())


def _saved(state: dict) -> tuple:
    """What a subshell may change of the step's `state` (_commands): its variables and its folder."""
    return dict(state["env"]), state.get("here")


def _restore(state: dict, saved: tuple) -> None:
    state["env"].clear()
    state["env"].update(saved[0])
    state["here"] = saved[1]


def _informational(argv, words) -> bool:
    """The command only reports or steers the shell (echo, cd, `command -v`, a tool's --version, a test)."""
    if not words or words[0].startswith("#"):
        return True
    plain = shellparse.strip_prefix(list(argv))
    if plain[:1] in (["for"], ["select"]) or (plain[:1] == ["command"] and plain[1:2] in (["-v"], ["-V"])):
        return True  # a loop's header only names its values: its body decides
    return os.path.basename(words[0]) in _INFO or words[1:] in _VERSION_ARGS


_HOME_KINDS = ("home", "home-dot", "home-root")  # a write into the home folder, least to most severe
# a write outside the checkout, or a command run as root: setup with no check beside it; next to one, all but "home"
# block the step instead, and "root-system" (a root write into a system folder) and "root-setup" (any other setup
# command run with sudo, `sudo systemctl start …`) only next to a check that is not a download (_SETUP_FEEDS): a
# check piped into sudo (`pytest | sudo cat`) cannot run here; "unknown" (a redirect, or a file a writing command
# writes, whose path this Mac cannot tell, _unknown_write) may be any file, a dotfile of the home folder as well, so it
# blocks next to a check too
_OUTSIDE_KINDS = _HOME_KINDS + ("root-write", "root-system", "root-setup", "unknown")
_ROOT_SETUP_KINDS = ("root-system", "root-setup")
# the folders a hosted runner's own system setup writes as root (`curl … | sudo tee /etc/apt/keyrings/…`, a tool into
# /usr/local/bin), and the temporary folders under them, which hold a check's log instead (/var/tmp, macOS's
# /var/folders); both are compared resolved, as _shell_path gives a path (on macOS /etc is /private/etc)
_SYSTEM_DIRS = ("/etc", "/usr", "/opt", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/boot", "/srv",
                "/var", "/Library", "/System")
_TEMP_DIRS = ("/tmp", "/var/tmp", "/var/folders")


def _under(path: str, dirs) -> bool:
    """The resolved path is one of the folders, or inside one of them, compared resolved."""
    return any(path == d or path.startswith(d.rstrip(os.sep) + os.sep) for d in {os.path.realpath(x) for x in dirs})


def _system_file(path, top: str) -> bool:
    """The resolved path lies in a system folder (_SYSTEM_DIRS), not in a temporary folder or the checkout."""
    return bool(path) and _under(path, _SYSTEM_DIRS) and not _under(path, _TEMP_DIRS + (tempfile.gettempdir(), top))


def _home_write(targets, as_root: bool, state: dict):
    """("home"|"home-dot"|"home-root", why) for the most severe of the files a command writes into the home folder
    outside the checkout: a dotfile or dot folder holds the developer's own settings, and a write as root cannot run
    here. None when it writes none there. `targets`: the words that name the files, as written."""
    env, top = state["env"], state["top"]
    home = os.path.realpath(env.get("HOME") or os.path.expanduser("~"))
    found = None  # the most severe of its targets: one command can write several (tee ~/log ~/.bashrc)
    for w in targets:
        p = _shell_path(w, state["here"], env)
        if p and (p == home or p.startswith(home + os.sep)) and p != top and not p.startswith(top + os.sep):
            dot = any(part.startswith(".") and part != "." for part in os.path.relpath(p, home).split(os.sep))
            kind = "home-root" if as_root else "home-dot" if dot else "home"
            if found is None or _HOME_KINDS.index(kind) > _HOME_KINDS.index(found[0]):
                found = (kind, f"runner prep (writes {w} into the home folder, outside the checkout)")
    return found


def _unknown_write(targets, state: dict):
    """("unknown", why) for the first file a redirect or a writing command (_WRITERS: tee, cp, mv, dd of=, …) writes
    whose path this Mac cannot tell (_shell_path: a command's output, another expansion, a variable read or set at
    run time, a relative path after a `cd` it could not follow): it may be any file, a dotfile of the home folder as
    well, so devkit cannot rule out a write outside the checkout. None when every target is known; a known one inside
    the checkout or a temporary folder is never in doubt. `targets`: the words that name the files, as written."""
    for w in targets:
        if _shell_path(w, state["here"], state["env"]) is None:
            return "unknown", f"runner prep (writes {w}, a path this Mac cannot tell)"
    return None


_DECLARES = frozenset({"export", "declare", "typeset", "readonly", "local"})
_ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)=(.*)", re.S)
_NAME = re.compile(r"[A-Za-z_]\w*")
# a word that sets a variable to a fresh file or folder mktemp makes in the temporary folder (`LOG=$(mktemp)`,
# `export DIR="$(mktemp -d -t ci)"`): with no template or folder of its own it is a new path there, never a file that
# already exists. The shell reader keeps only `LOG=$` of it, so the piece's own text tells (_fresh_temps).
_ASSIGN_AT = re.compile(r"([A-Za-z_]\w*)=")
_FRESH_TEMP = re.compile(r"(\"?)(?:\$\(|`)\s*mktemp(?:\s+(?:-[dqu]+|-t\s*[\w.-]+|--tmpdir))*\s*(?:\)|`)\1"
                         r"(?=$|[\s;&|)])")
# commands that set the variables they name to a value read when the step runs: from their input (read, mapfile),
# their list (for, select) or their format (printf -v)
_READS_INTO = frozenset({"read", "mapfile", "readarray"})


def _fresh_temps(code: str) -> dict:
    """{name: [whether it sets a fresh mktemp path (_FRESH_TEMP), for each `name=` word of the piece, in order]}, read
    from the piece's text outside quotes and heredoc bodies. Only a word at the piece's own level is fresh: one inside
    a subshell or a command substitution sets the variable there alone. _assign takes the marks in the order the
    shell reader gives the words, so a later assignment of the same command wins, as in the shell."""
    text = shellparse.strip_heredocs(code)
    out, stack, i, n = {}, [], 0, len(text)
    while i < n:
        ch, top = text[i], (stack[-1] if stack else None)
        if top == "'":
            if ch == "'":
                stack.pop()
        elif ch == "\\":
            i += 2
            continue
        elif ch == '"' and top == '"' or ch == "`" and top == "`" or ch == ")" and top == "(":
            stack.pop()
        elif text.startswith("$(", i) or (ch == "(" and top != '"'):
            stack.append("(")
            i += 2 if ch == "$" else 1
            continue
        elif ch == "`" or (ch in "'\"" and top != '"'):
            stack.append(ch)
        elif top is None and (i == 0 or text[i - 1] in " \t\n;&|"):
            m = _ASSIGN_AT.match(text, i)
            if m:
                out.setdefault(m.group(1), []).append(bool(_FRESH_TEMP.match(text, m.end())))
                i = m.end()
                continue
        i += 1
    return out


def _set_by_command(argv, words, env: dict) -> None:
    """Each variable a command sets to a value read when the step runs (_READS_INTO, a for or select loop, printf -v)
    holds a path this Mac cannot tell for the rest of the step: `read LOG <<< "$HOME/.bashrc"; pytest > "$LOG"`."""
    names = []
    k = 0
    while k < len(argv) and argv[k] in shellparse.RESERVED and argv[k] != "select":
        k += 1
    if argv[k:k + 1] in (["for"], ["select"]):
        names = argv[k + 1:k + 2]
    elif words and os.path.basename(words[0]) in _READS_INTO:
        names = words[1:]  # its options' values too: a name too many only makes devkit more careful
    elif words and os.path.basename(words[0]) == "printf":
        for j, w in enumerate(words[1:], 1):
            if w == "-v":
                names = words[j + 1:j + 2]
            elif w.startswith("-v"):
                names = [w[2:]]
            if not w.startswith("-") or w == "--" or names:
                break
    for name in names:
        if _NAME.fullmatch(name):
            env[name] = _UNKNOWN


def _assign(argv, words, state: dict) -> None:
    """A variable the step sets for the rest of its script (`LOG=~/.bashrc`, `export LOG="$HOME/.npmrc"`) goes into
    the step's variables (`state["env"]`), expanded as the shell does (`~`, the variables _expand_params knows), so a
    later redirect or tee target that names it (`pytest > $LOG`) is the file it holds. The words count in their
    order: a fresh mktemp path (`state["fresh"]`, _fresh_temps) holds a path in the temporary folder until a later
    word sets the variable again. A value made of a command's output keeps its `$`, so _shell_path cannot tell where
    it points, and so does one that read, for or printf -v sets (_set_by_command); an assignment in front of a command
    (`LOG=x pytest`) is that command's own and is left alone."""
    env, fresh = state["env"], state.get("fresh") or {}
    marks = []  # whether each word of argv sets a fresh mktemp path, in the order of the piece's `name=` words
    for w in argv:
        m = _ASSIGNMENT.fullmatch(w)
        queue = fresh.get(m.group(1)) if m else None
        marks.append(queue.pop(0) if queue else False)
    if not words:
        given = range(len(argv))
    elif os.path.basename(words[0]) in _DECLARES and list(argv[len(argv) - len(words):]) == list(words):
        given = [k for k in range(len(argv) - len(words) + 1, len(argv)) if not argv[k].startswith(("-", "+"))]
    else:
        _set_by_command(argv, words, env)
        return
    for k in given:
        m = _ASSIGNMENT.fullmatch(argv[k])
        if not m:
            continue
        if marks[k]:
            env[m.group(1)] = os.path.join(tempfile.gettempdir(), f"mktemp-{m.group(1)}")
        else:
            env[m.group(1)] = _expand_params(_home_tilde(m.group(2)), env)


def _prep_one(argv, words, as_root: bool, state: dict):
    """("setup", why) when this one command only sets up a hosted runner, ("home", why) when it writes into the home
    folder outside the checkout (setup unless its piece runs a check), ("home-dot", why) or ("home-root", why) when
    that write goes into a dotfile or a dot folder, or runs as root, ("root-write", why) when it writes as root
    anywhere else but a system folder (`pytest | sudo tee /tmp/x.log`; these three are setup with no check beside
    them, and a block next to one), ("root-system", why) when it writes as root into a system folder, ("root-setup",
    why) when it is any other runner setup run as root (both setup unless a check that is not a download feeds them),
    ("root", why) when it is a check that runs as root, or None. A variable it sets for the rest of the step goes
    into `state` (_assign). `state` carries the folder `cd` went to ("here"), the checkout ("top") and the variables."""
    _assign(argv, words, state)
    if not words:
        return None
    env, top = state["env"], state["top"]
    name = os.path.basename(words[0])
    if re.fullmatch(r"python[\d.]*", name) and words[1:3] == ["-m", "playwright"]:
        words, name = words[2:], "playwright"
    pos = [w for w in words[1:] if not w.startswith("-")]
    if name == "cd":
        state["here"] = _shell_path(words[1], state["here"], env) if len(words) > 1 and words[1] != "-" else None
    elif name in ("docker", "podman"):
        if pos[:1] and pos[0] in _PRUNABLE and pos[1:2] == ["prune"]:
            return "setup", f"runner prep ({name} {pos[0]} prune deletes Docker data on this Mac)"
    elif name in _OS_PACKAGERS and any(w in _PACKAGER_VERBS for w in pos):  # past values: apt-get -o A::B=3 update
        verb = next(w for w in pos if w in _PACKAGER_VERBS)
        return "setup", f"runner prep ({name} {verb} changes the runner's OS packages)"
    elif name == "playwright" and pos[:1] in (["install"], ["install-deps"]):
        if pos[0] == "install-deps" or "--with-deps" in words:
            return "setup", f"runner prep (playwright {pos[0]}{' --with-deps' if pos[0] == 'install' else ''} " \
                            f"installs OS packages for the browsers)"
        return "setup", "runner prep (playwright install writes the shared Playwright browser cache; the browsers " \
                        "installed here are used)"
    elif name == "git" and "config" in words[1:3] and {"--global", "--system"} & set(words) and \
            not _GIT_CONFIG_READS & set(words):
        return "setup", "runner prep (git config --global changes this Mac's git settings)"
    elif name in ("rm", "rmdir", "unlink"):
        ops, opts = [], True
        for w in words[1:]:
            if opts and w == "--":
                opts = False
            elif not (opts and w.startswith("-") and w != "-"):
                ops.append(w)
        for w in ops:
            p = _shell_path(w, state["here"], env)
            if p is None or not p.startswith(top + os.sep):
                return "setup", f"runner prep (deletes {w}, which is not inside the checkout)"
    elif name in _LINUX_SETUP:
        return "setup", f"runner prep ({name} sets up the Linux runner's own system; a Mac has no use for it)"
    elif name in _WRITERS:
        # "home": setup only when its piece runs no check (_classify); a check's log piped to tee still runs. A
        # dotfile or dot folder, or a write as root, blocks the step instead next to a check.
        targets = _written(words, _WRITERS[name])
        found = _home_write(targets, as_root, state) or (None if as_root else _unknown_write(targets, state))
        if found:
            return found
        # A write as root cannot run here, so next to a check it blocks: skipping `pytest | sudo tee /tmp/x.log`
        # would leave its tests out of the evidence. Into a system folder it is the runner's setup when only a
        # download feeds it (_classify), as in `curl … | sudo tee /etc/apt/keyrings/…`.
        if as_root:
            system = targets and all(_system_file(_shell_path(w, state["here"], env), top) for w in targets)
            return "root-system" if system else "root-write", \
                f"runner prep (sudo {' '.join(words[:2])} runs as root on the runner's machine)"
    if as_root:  # setup the runner does as root, or a check that runs as root, which cannot run here
        if _informational(argv, words) and (name in ("test", "[", "[[") or
                                            any("$(" in w or "`" in w for w in words[1:])):
            return "root", f"runs {' '.join(words[:2])} as root (sudo), which dev ci --run does not do on this Mac"
        if name in _ROOT_SETUP or _informational(argv, words) or _SERVICE_VERBS & set(pos) or \
                _SETUP_SCRIPT.search(name) or re.match(r"/(?:etc|sbin|usr/sbin)/", words[0]):
            return "root-setup", f"runner prep (sudo {' '.join(words[:2])} runs as root on the runner's machine)"
        return "root", f"runs {' '.join(words[:2])} as root (sudo), which dev ci --run does not do on this Mac"
    return None


def _top_pieces(run: str):
    """A step's script cut at its top-level separators (&&, ||, ;, &, a newline), outside quotes, substitutions,
    subshells and comments: [{"raw", "code" (without comments, line continuations joined), "sep" (the separator
    after it), "subshell" (it holds a `( … )` of its own)}]. A pipeline stays one piece. None when the script cannot
    be cut safely: a heredoc, a `case` arm, or unbalanced quotes or brackets."""
    pieces, raw, code, stack, sub, i, n = [], [], [], [], False, 0, len(run)

    def put(text):
        raw.append(text)
        code.append(text)

    while i < n:
        ch, top = run[i], (stack[-1] if stack else None)
        start = not raw or raw[-1][-1:].isspace() or raw[-1][-1:] in ";&|()"
        if top == "'":
            put(ch)
            stack.pop() if ch == "'" else None
            i += 1
        elif ch == "\\":
            if run[i + 1:i + 2] == "\n" and top is None:
                raw.append(run[i:i + 2])
                code.append(" ")
            else:
                put(run[i:i + 2])
            i += 2
        elif top in ('"', "`", "${"):
            if ch == {'"': '"', "`": "`", "${": "}"}[top]:
                stack.pop()
            elif ch == "$" and run[i + 1:i + 2] in ("(", "{"):
                stack.append("$" + run[i + 1])
                put(run[i:i + 2])
                i += 2
                continue
            elif ch == "`" or (ch == '"' and top == "${"):
                stack.append(ch)
            put(ch)
            i += 1
        elif ch == "#" and start:
            j = run.find("\n", i)
            j = n if j < 0 else j
            raw.append(run[i:j])
            i = j
        elif ch in "'\"`":
            stack.append(ch)
            put(ch)
            i += 1
        elif ch == "$" and run[i + 1:i + 2] in ("(", "{"):
            stack.append("$" + run[i + 1])
            put(run[i:i + 2])
            i += 2
        elif ch == "(":
            sub = sub or (top is None and run[i - 1:i] not in ("<", ">"))  # <(…) and >(…) are read as substitutions
            stack.append("(")
            put(ch)
            i += 1
        elif ch == ")":
            if top not in ("(", "$("):
                return None
            stack.pop()
            put(ch)
            i += 1
        elif run.startswith("<<<", i):  # a here-string: its word follows on the same line
            put("<<<")
            i += 3
        elif ch == "<" and run.startswith("<<", i):
            return None
        elif top is None and (run.startswith(";;", i) or run.startswith(";&", i)):
            return None
        elif top is None and (run.startswith("&&", i) or run.startswith("||", i) or ch in ";\n" or
                              (ch == "&" and run[i - 1:i] not in ("<", ">", "|") and run[i + 1:i + 2] != ">")):
            sep = run[i:i + 2] if run[i:i + 2] in ("&&", "||") else ch
            pieces.append({"raw": "".join(raw), "code": "".join(code), "sep": sep, "subshell": sub})
            raw, code, sub = [], [], False
            i += len(sep)
        else:
            put(ch)
            i += 1
    if stack:
        return None
    pieces.append({"raw": "".join(raw), "code": "".join(code), "sep": "", "subshell": sub})
    return pieces


def _classify(piece: dict, state: dict, installs: bool) -> dict:
    """What one top-level piece of a step's script does: its kind ("setup", "check", "root", "tangled" or "info") and
    why. A pipeline or a command substitution that feeds the runner's setup is setup too; a subshell, a nested shell or
    a substitution that runs the setup, next to a check, is tangled: the setup cannot be taken out without the check.
    `source`/`.` and a command or process substitution (see _substitutions) are checks. A write into the home folder,
    by a writing command or a shell redirect, is setup only in a piece that runs no check: `pytest | tee
    ~/pytest.log` and `pytest > ~/pytest.log` are the check, and run. A redirect or a writing command's target this
    Mac cannot tell (_unknown_write) is setup alone too, and next to a check it blocks the piece, as a dotfile does:
    `LOG=$(echo ~/.bashrc); pytest > $LOG` is not run. A variable set to a fresh mktemp path is known until a later
    word sets it again (_fresh_temps, _assign)."""
    code = piece["code"]
    piped = _PIPED_INSTALLER.search(code)
    setup = "runner prep (curl … | sh runs an installer downloaded from the internet)" if piped else None
    first = "curl … | sh" if piped else None
    install, checks, roots, nested, outside, held, system = None, [], [], False, None, None, None

    def wrote(got, words):  # a write outside the checkout (_OUTSIDE_KINDS): setup alone, a block next to a check
        nonlocal outside, held, system
        outside = outside or (got[1], " ".join(words[:2]))
        if got[0] in _ROOT_SETUP_KINDS:
            system = system or os.path.basename(words[0])
        elif got[0] in ("home-root", "root-write"):
            held = held or ("root", f"runs {os.path.basename(words[0])} as root (sudo), which dev ci --run does "
                                    f"not do on this Mac")
        elif got[0] == "home-dot":
            target = got[1].split("writes ", 1)[1].split(" into the home folder", 1)[0]
            held = held or ("tangled", f"writes {target} into a dotfile of the home folder next to a check, which "
                                       f"would change this Mac's own settings: write the log inside the checkout")
        elif got[0] == "unknown":
            target = got[1].split("writes ", 1)[1].split(", a path this Mac cannot tell", 1)[0]
            held = held or ("tangled", f"writes {target}, a path this Mac cannot tell next to a check: it may be any "
                                       f"file, a dotfile of the home folder as well, so devkit cannot rule out a "
                                       f"write outside the checkout: write the log to a path inside the checkout or "
                                       f"from mktemp")

    state["fresh"] = _fresh_temps(code)
    for argv, words, as_root, container, redirects in _commands(code, state=state):
        # `pytest > ~/.bashrc`, `pytest > "$(…)"`: the shell writes it, whatever the command
        shell = _home_write(*redirects, state) or _unknown_write(redirects[0], state)
        if shell:
            wrote(shell, words)
        nested = nested or container
        if container:
            continue
        got = _prep_one(argv, words, as_root, state)
        if got and got[0] in _OUTSIDE_KINDS:
            wrote(got, words)
        elif got and got[0] == "setup":
            setup = setup or got[1]
            first = first or " ".join(words[:2])
        elif installs and words and _INSTALL.search(" ".join(words)):
            install = install or "dependency install (your local environment is used)"
            first = first or " ".join(words[:2])
        elif got:
            roots.append(got[1])
        elif not _informational(argv, words):
            checks.append(words)
    fed = not roots and all(os.path.basename(c[0]) in _SETUP_FEEDS for c in checks)  # only downloads beside it
    if system and not held and not fed:  # `pytest | sudo tee /var/log/pytest.log`: a check's output, as root
        held = ("root", f"runs {system} as root (sudo), which dev ci --run does not do on this Mac")
    if held and (checks or roots):  # a check whose output goes into a dotfile or through sudo: it cannot run here
        return {"kind": held[0], "why": held[1]}
    # it only writes outside the checkout and reports, or writes a system folder with what a download fetched: the
    # runner's setup
    if outside and (not (checks or roots) or system and fed):
        setup, first = setup or outside[0], first or outside[1]
    for script in _substitutions(shellparse.strip_heredocs(code)):
        # a substitution runs a command the reader keeps inside a word (`test -z "$(gofmt -l .)"`): a check. Setup it
        # runs cannot be left out without the command that uses its output, so next to a check it is tangled; one
        # that only feeds the setup (`apt-get install "linux-headers-$(uname -r)"`) leaves the piece setup.
        checks.append([script])
        # a subshell of its own: its `cd` and variables stay in it
        inside = dict(state, env=dict(state["env"]), fresh=_fresh_temps(script))
        for argv, words, as_root, container, redirects in _commands(script, state=inside):
            got = None if container else _prep_one(argv, words, as_root, inside)
            got = got if got and got[0] in ("setup",) + _OUTSIDE_KINDS else \
                _home_write(*redirects, inside) or _unknown_write(redirects[0], inside)
            if got:
                setup, first, nested = setup or got[1], first or " ".join(words[:2]), True
    why = setup or install
    if why and (checks or roots) and (nested or piece["subshell"]):
        return {"kind": "tangled", "why": _TANGLED.format(f" ({first})")}
    if why:
        return {"kind": "setup", "why": why, "prep": bool(setup)}
    if roots:
        return {"kind": "root", "why": roots[0]}
    return {"kind": "check" if checks else "info"}


def _separate(run: str, cwd: str, root: str, env: dict, installs: bool = False) -> dict:
    """A step's script split into the hosted runner's own setup and the check it runs: {"kind", "why", "run",
    "dropped"}. kind None: no setup, run as it is. "setup": only setup (and commands that report), skipped. "check":
    `run` is the script without its setup commands (a leading one is left out, a later one becomes `true`, as if it
    had succeeded: the tools installed here are used, and a missing one fails the step), "dropped" lists them.
    "tangled": setup and a check that cannot be separated (a nested shell, a subshell, a heredoc). "root": the check
    itself runs as root. `installs`: dependency installs (npm ci, pip install) count as setup too, as for dev ci --run.

    Setup is what would change the developer's own machine here: it deletes a path that is not inside the checkout
    (`rm -rf /opt/hostedtoolcache/CodeQL`, a `~` path, a variable unset here, a command's output, `cd /opt && rm -rf
    ghc`), prunes Docker (`docker system prune -af`), runs a setup command as root (`sudo systemctl …`), installs OS
    packages (`apt-get update`, `brew install`, `playwright install --with-deps`, `curl … | sh`), installs browsers into
    the shared Playwright cache (`npx playwright install chromium`; the tests then use the browsers installed here),
    changes the global git config (`git config --global …`), runs a Linux runner's own system setup (`fc-cache -f`,
    `locale-gen`), or writes into the home folder outside the checkout (`mkdir -p ~/.local/share/fonts`)."""
    state = {"here": os.path.realpath(cwd), "top": os.path.realpath(root), "env": dict(env)}  # its own variables
    pieces = _top_pieces(run)
    whole = pieces is None
    if whole:  # the shell reader leaves heredoc bodies out
        pieces = [{"raw": run, "code": run, "sep": "", "subshell": True}]
    for p in pieces:
        p.update(_classify(p, state, installs))
    kinds = [p["kind"] for p in pieces]
    out = {"kind": None, "why": None, "run": run, "dropped": []}
    for k in ("tangled", "root"):
        if k in kinds:
            return dict(out, kind=k, why=next(p["why"] for p in pieces if p["kind"] == k))
    if "setup" not in kinds:
        return out
    if "check" not in kinds:
        setup = [p for p in pieces if p["kind"] == "setup"]
        return dict(out, kind="setup", why=next((p["why"] for p in setup if p["prep"]), setup[0]["why"]))
    if whole:
        return dict(out, kind="tangled", why=_TANGLED.format(""))
    kept, dropped, lead = [], [], True
    for p in pieces:
        if p["kind"] != "setup":
            lead = lead and not p["code"].strip()
            kept.append(p["raw"] + p["sep"])
            continue
        indent, words = _LEAD_WORDS.match(p["code"]).groups()
        dropped.append(" ".join(p["code"][len(indent + words):].split()))
        if lead and not words and p["sep"] in ("&&", ";", "\n"):
            continue
        kept.append(indent + words + "true" + (" " if p["sep"] in ("&&", "||", "&") else "") + p["sep"])
    script = "".join(kept).strip()
    try:
        parses = subprocess.run(["bash", "-n", "-c", script], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        parses = False
    if not parses:
        return dict(out, kind="tangled", why=_TANGLED.format(""))
    return dict(out, kind="check", run=script, dropped=dropped)


def _local_env(env) -> dict:
    """A step's environment here: this Mac's, CI=true and the step's own variables, never the call token or the lane
    marks (identity.runner_env): the step is the project's code, not the call that runs dev ci --run."""
    from . import identity
    step_env = dict(os.environ, CI="true")
    step_env.update({k: v for k, v in (env or {}).items() if "${{" not in str(v)})
    return identity.runner_env(step_env)


def local_step(run: str, root, cwd=None, env=None):
    """The command a developer runs here for a step's script: None when it only sets up a hosted runner, the script
    without the runner's setup when it also runs a check (`brew install gitleaks && gitleaks detect` is `gitleaks
    detect`), and the script as it is otherwise (a check devkit cannot separate from its setup is still a check)."""
    where, step_env = str(cwd or root), _local_env(env)
    got = _separate(_expand(run, str(root)), where, str(root), step_env)
    if got["kind"] == "setup":
        return None
    if got["kind"] != "check":
        return run
    as_written = _separate(run, where, str(root), step_env)  # keeps ${{ github.workspace }} out of the listing
    return as_written["run"] if as_written["kind"] == "check" else got["run"]


_DOCKER_VALUE_OPTS = frozenset({"-H", "--host", "--config", "-l", "--log-level", "--tlscacert", "--tlscert",
                                "--tlskey"})


def _docker_contexts(env: dict) -> set:
    """The Docker contexts this Mac's Docker CLI has set up by name (its context store under $DOCKER_CONFIG or
    ~/.docker); the built-in `default` is never in it."""
    meta = Path(env.get("DOCKER_CONFIG") or os.path.expanduser("~/.docker")) / "contexts" / "meta"
    names = set()
    for f in meta.glob("*/meta.json"):
        try:
            n = json.loads(f.read_text()).get("Name")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(n, str) and n:
            names.add(n)
    return names


def _named_contexts(run: str, env: dict) -> list:
    """The Docker contexts a step's script chooses: DOCKER_CONTEXT=…, `docker --context …` / `-c …`,
    `docker context use …`, and a program's `--docker-context …`. A value this Mac cannot tell (a command's output, a
    variable unset here) names none."""
    out = []

    def add(v):
        v = _SHELL_VAR.sub(lambda m: env.get(m.group(1) or m.group(2)) or "", v or "")
        if v and "$" not in v and "`" not in v and v not in out:
            out.append(v)

    for argv, words in _segments(run):
        for w in argv:
            if w.startswith("DOCKER_CONTEXT="):
                add(w.split("=", 1)[1])
            elif not re.match(r"[A-Za-z_]\w*=", w):
                break
        if not words:
            continue
        name = os.path.basename(words[0])
        if name == "export":
            for w in words[1:]:
                if w.startswith("DOCKER_CONTEXT="):
                    add(w.split("=", 1)[1])
        if name == "docker":
            rest = words[1:]
            while rest and rest[0].startswith("-"):
                flag = rest.pop(0)
                if flag in ("-c", "--context") and rest:
                    add(rest.pop(0))
                elif flag.startswith("--context="):
                    add(flag.split("=", 1)[1])
                elif flag in _DOCKER_VALUE_OPTS and rest:
                    rest.pop(0)
            if rest[:2] == ["context", "use"] and len(rest) > 2:
                add(rest[2])
        for i, w in enumerate(words):
            if w == "--docker-context" and i + 1 < len(words):
                add(words[i + 1])
            elif w.startswith("--docker-context="):
                add(w.split("=", 1)[1])
    return out


def _foreign_context(run: str, env: dict):
    """Why a step cannot run against this Mac's Docker, or None: it names a Docker context that is not set up here
    (a hosted or self-hosted runner's), or the built-in `default`, a hosted runner's own engine, which on this Mac is
    whatever DOCKER_HOST or /var/run/docker.sock points to. It is not run against the current context instead: that
    is another engine (another architecture, the developer's own containers and networks), not the one CI uses."""
    named = _named_contexts(run, env)
    if not named:
        return None
    here = _docker_contexts(env)
    for n in named:
        if n not in here:
            where = f"contexts here: {', '.join(sorted(here)) or 'none'}"
            if n == "default":
                return f"Docker context default is a hosted runner's own engine ({where})"
            return f"Docker context {n} is not set up here ({where})"
    return None


def _step_plan(run: str, shell: str, cond: str, wd, root, env=None, outputs_read=False):
    """-> (reason or None, blocking, the script to run here, the runner's setup commands left out of it). A step
    that installs its tools and runs a check (`brew install gitleaks && gitleaks detect`) runs the check without the
    setup (see _separate); one whose check cannot be separated from its setup, or runs as root, blocks.
    `outputs_read`: a later step or the job's outputs read this step's outputs, so a step that writes only
    $GITHUB_OUTPUT (or its summary) runs: run_local_ci gives it the file and reads it."""
    if cond:
        verdict = _condition(cond)
        if verdict == "never":
            return f"conditional (if: {cond[:40]})", False, run, []
        if verdict == "unknown":
            return f"conditional (if: {cond[:40]})", True, run, []
    if re.search(r"\$\{\{\s*secrets\.", run) or re.search(r"\bsecrets\.", cond or ""):
        return "needs CI secrets", False, run, []
    here = Path(root) / wd if wd and not os.path.isabs(wd) and "${{" not in wd else Path(root)
    step_env = _local_env(env)  # what run_local_ci gives the step
    got = _separate(_expand(run, root), str(here), root, step_env, installs=True)
    if got["kind"] == "setup":
        return got["why"], False, run, []
    if got["kind"] in ("tangled", "root"):
        return got["why"], True, run, []
    dropped = got["dropped"]
    if dropped:
        run = got["run"]
    reason, blocking = _check_skip(run, shell, wd, root, step_env, outputs_read)
    return reason, blocking, run, dropped


def _check_skip(run: str, shell: str, wd, root, step_env: dict, outputs_read=False):
    """-> (reason or None, blocking) for a step's script without the runner's setup."""
    if _SIDE_EFFECT.search(run):
        return "side effect (publish, deploy, push, system install)", False
    foreign = _foreign_context(_expand(run, root), step_env)
    if foreign:
        return foreign, True
    plumbing = set(_PLUMBING.findall(run))
    if plumbing and not (outputs_read and plumbing <= {"OUTPUT", "STEP_SUMMARY"}):
        return "CI plumbing ($GITHUB_ENV/OUTPUT)", False
    if _INSTALL.search(run):
        return "dependency install (your local environment is used)", False
    left = re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", lambda m: "" if m.group(1) in _SAFE_EXPR else m.group(0), run)
    if "${{" in left:
        return "uses ${{ }} expressions", True
    if shell and shell.split()[0] not in ("bash", "sh"):
        return f"shell {shell}", True
    if wd:
        if "${{" in wd or os.path.isabs(wd) or not core.is_under(Path(root) / wd, root) or \
                not (Path(root) / wd).is_dir():
            return f"working-directory {wd} not found here", True
    return None, False


def plan(root) -> list:
    d = Path(root) / ".github" / "workflows"
    jobs = []
    for f in sorted(list(d.glob("*.yml")) + list(d.glob("*.yaml"))) if d.is_dir() else []:
        try:
            jobs += plan_workflow(f.read_text(), f.name, str(root))
        except (OSError, UnicodeDecodeError):
            continue
    return jobs


def _whole_minutes(text) -> int:
    """--step-timeout's value: a whole number of minutes, 1 or more (0 and below would end every step at once)."""
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f"minutes per step must be a whole number of 1 or more, not {text!r}")
    return n


def add_ci_arguments(p):
    """Extra `dev ci` options (call from cli.py's parser for `ci`)."""
    g = p.add_argument_group("local CI evidence (checked by dev push, dev pr create and dev release)", HOST_RULE)
    g.add_argument("--run", action="store_true",
                   help="run the workflow `run:` steps locally, in order, and record the evidence when all pass")
    g.add_argument("--mark-passed", action="store_true",
                   help="record that you ran the full local suite on the current tree")
    g.add_argument("--note", help="with --mark-passed: what you ran and the result (shown in the PR body)")
    g.add_argument("--evidence", action="store_true", help="show whether HEAD has local CI evidence")
    g.add_argument("--dry-run", action="store_true", help="with --run: show the plan without running it")
    g.add_argument("--keep-going", action="store_true", help="with --run: do not stop at the first failure")
    g.add_argument("--step-timeout", type=_whole_minutes, default=None, metavar="MIN",
                   help="with --run: minutes per step (default: the step's or its job's timeout-minutes; else 1.5 × "
                        "its longest local pass when that is over 30; else 30)")
    g.add_argument("--resume", action="store_true",
                   help="with --run: re-run failed and never-run steps, and passed steps the changes since can affect; "
                        "a test step re-runs only its failed and affected tests (whole when the change is global); "
                        "a passed step is kept when only CI host settings changed since its run (see above), "
                        "except a scanner that reads every file")
    return p


def ci_command(a, top):
    """Call from cmd_ci once `top` is known: an exit code when a local-evidence flag is set, else None."""
    if not (getattr(a, "run", False) or getattr(a, "mark_passed", False) or getattr(a, "evidence", False)
            or getattr(a, "resume", False)):
        return None
    c = ctx(top)
    if c is None:
        return _need_repo(c)
    if a.evidence:
        ev = evidence(c, host_only=True)
        if getattr(a, "json", False):
            return emit({"head": _head(c.top)[0], "evidence": ev})
        if ev:
            ok(f"local CI evidence for {_head(c.top)[0][:7]}: {describe_evidence(ev)}")
            return 0
        return no_evidence(c, "push")
    if a.mark_passed:
        from . import changes  # the CHANGELOG check dev ci --run makes holds for a suite run by hand too
        bad = changes.ci_problem(c.top, c.branch)
        if bad:
            return fail(*bad)
        tree = work_tree(c.top)
        if not tree:
            return fail("could not compute the working tree")
        ev = record_evidence(c, "marked", tree, note=(a.note or "").strip()[:300])
        dirty = "" if ev["clean"] else " (includes uncommitted changes: commit exactly these files)"
        ok(f"local CI recorded as passed for tree {tree[:7]} at {(ev['sha'] or 'HEAD')[:7]}{dirty} · "
           f"dev push will accept it")
        return 0
    return run_local_ci(c, dry_run=a.dry_run, keep_going=a.keep_going, step_timeout=a.step_timeout,
                        resume=getattr(a, "resume", False))


def _fmt_secs(s) -> str:
    s = int(s)
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


CI_KEEP_DAYS = 30  # the local CI evidence, and the step logs and records of a checkout nothing has run in since


def _steps_file(c) -> Path:
    return _ci_dir() / "steps" / f"{_checkout_key(c)}.json"


def step_records(c) -> dict:
    """The last result of every local CI step in this checkout: {"<job> › <step>": {rc, tree, sha, secs, how,
    failed_tests, …}}. Each checkout keeps its own (_checkout_key): another worktree's run never changes what
    --resume keeps here."""
    data = core.read_json(_steps_file(c), {})
    return (data.get("steps") or {}) if isinstance(data, dict) else {}


def _step_history(c) -> dict:
    """{"<job> › <step>": {"longest": seconds}}: the longest whole pass of each step in any checkout of the project,
    and in the one file the project kept before each checkout had its own, so the limit it sets (step_limit) holds
    in a new worktree too."""
    found = {}
    files = [_ci_dir() / "steps" / f"{_key(c)}.json"] + \
        [Path(f) for f in _glob.glob(str(_ci_dir() / "steps" / (_glob.escape(_key(c)) + "@*.json")))]
    for f in files:
        data = core.read_json(f, {})
        steps = data.get("steps") if isinstance(data, dict) else None
        for key, rec in (steps.items() if isinstance(steps, dict) else ()):
            secs = _longest_pass(rec)
            if secs and secs > (found.get(key) or 0):
                found[key] = secs
    return {key: {"longest": secs} for key, secs in found.items()}


def _prune_ci_runs() -> None:
    """Remove the step logs and records of every checkout nothing has run dev ci --run in for CI_KEEP_DAYS days (a
    worktree removed long ago), as record_evidence does with the evidence markers."""
    cutoff = time.time() - CI_KEEP_DAYS * 86400
    for d in ((_ci_dir() / "logs").iterdir() if (_ci_dir() / "logs").is_dir() else ()):
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    for f in (_ci_dir() / "steps").glob("*.json"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass


def _save_step(c, key, rec) -> None:
    """Record step `key`'s result in this checkout's steps file, read, changed and written under the file's lock (a
    second `dev ci --run` of the checkout saving at once waits instead of dropping this step) and written in one step
    through a temporary file of its own (core.replace_text). A lock still held after its wait is written over: a lost
    record only runs its step again on --resume."""
    f = _steps_file(c)
    f.parent.mkdir(parents=True, exist_ok=True)
    with core.file_lock(f):
        data = core.read_json(f, {})
        data = data if isinstance(data, dict) else {}
        data.setdefault("steps", {})[key] = rec
        data["repo"] = c.pid
        core.replace_text(f, json.dumps(data, indent=1))


def _step_key(s) -> str:
    return f"{s['job']} › {s['name']}"


def _tree_diff(top, old, new):
    """Files that differ between two recorded trees; None when one of them is gone (pruned)."""
    if old == new:
        return []
    rc, out, _ = core.sh(["git", "-C", top, "diff-tree", "-r", "--name-only", "--no-renames", "-z", old, new],
                         timeout=120, env=core.GIT_ENV)
    return [f for f in out.split("\0") if f] if rc == 0 else None


# steps that read every file, documents included: a docs-only change can change their result (a leaked key in a
# README, a broken link, a style finding), so the docs shortcut never applies to them
READS_EVERY_FILE = re.compile(r"\b(?:gitleaks|trufflehog|detect-secrets|ggshield|trivy|semgrep|osv-scanner|"
                              r"markdownlint(?:-cli2?)?|vale|lychee|cspell|codespell|prettier|"
                              r"dev\s+(?:docs\s+check|sec\s+scan))\b")


def _reads_every_file(cmd: str) -> bool:
    return bool(READS_EVERY_FILE.search(cmd or ""))


# Options of a test command that only pick fewer of its tests, each with its value: what a change can reach is judged
# on the whole suite, which holds them
_PICKS = {"pytest": {"-k", "-m", "--deselect"}, "jest": {"-t", "--testNamePattern", "--shard"},
          "vitest": {"-t", "--testNamePattern", "--shard"}}
_UV_FLAGS = {"--frozen", "--locked", "--no-sync", "--isolated", "--all-extras", "--all-groups", "--all-packages",
             "--no-dev", "--dev", "--offline", "--exact", "--quiet", "-q"}
_UV_VALUES = {"--python", "-p", "--extra", "--group", "--only-group", "--no-group", "--with", "--package"}


def _suite_of(run: str, cwd: str, top: str):
    """The test suite one plain command runs, or runs a part of -> testx's runner for the whole suite, or None when the
    command proves nothing. It reads past `uv run`'s options (`uv run --python 3.11 pytest`), a package script that is
    one test command (`pnpm --dir client run test:unit`), and options that pick fewer tests (`-m integration`).
    A pipeline, a chain, a shell variable, any other command or an option devkit does not know is None."""
    from . import testx
    if re.search(r"[\n;|&<>`$]", run.strip()):
        return None
    try:
        argv = shlex.split(run)
    except ValueError:
        return None
    while argv and re.fullmatch(r"[A-Za-z_]\w*=.*", argv[0]):
        argv.pop(0)
    if argv[:2] == ["uv", "run"]:
        k = 2
        while k < len(argv) and argv[k].startswith("-"):
            name, eq, _ = argv[k].partition("=")
            if name in _UV_VALUES:
                k += 1 if eq else 2
            elif argv[k] in _UV_FLAGS:
                k += 1
            else:
                return None
        argv = argv[k:]
    if argv[:1] in (["npm"], ["pnpm"], ["yarn"]):
        script = _package_script(argv, cwd)
        if script is None:
            return None
        argv, cwd = script
    if argv[:1] in (["npx"], ["bunx"]) or argv[:2] in (["pnpm", "exec"], ["yarn", "exec"]):
        argv = argv[2 if argv[1:2] == ["exec"] else 1:]
    words = [os.path.basename(w) for w in argv]
    at = 2 if len(words) > 2 and re.fullmatch(r"python[\d.]*", words[0]) and words[1] == "-m" else 0
    tool = {"py.test": "pytest"}.get(words[at], words[at]) if len(words) > at else ""
    if tool not in _PICKS:
        return None
    kept, k = argv[:at + 1], at + 1
    while k < len(argv):
        name, eq, _ = argv[k].partition("=")
        if name in _PICKS[tool]:
            k += 1 if eq else 2
            continue
        kept.append(argv[k])
        k += 1
    if not core.is_under(cwd, top):
        return None
    return testx.recognize(" ".join(shlex.quote(w) for w in kept), cwd, top)


def _package_script(argv, cwd: str):
    """What `npm|pnpm|yarn [--prefix|--dir|-C <folder>] [run] <script> [-- arguments]` runs -> (its words, its folder),
    or None when the script is not one plain command, or npm would run another script before or after it."""
    rest, options = argv[1:], {"npm": ("--prefix", "-C"), "pnpm": ("--dir", "-C"), "yarn": ("--cwd",)}[argv[0]]
    while rest and rest[0].partition("=")[0] in options:
        name, eq, folder = rest[0].partition("=")
        folder, rest = (folder, rest[1:]) if eq else ((rest[1] if len(rest) > 1 else ""), rest[2:])
        cwd = os.path.normpath(os.path.join(cwd, folder))
    if rest[:1] == ["exec"]:
        return rest[1:], cwd
    if rest[:1] == ["run"]:
        rest = rest[1:]
    elif rest[:1] not in (["test"], ["t"]):
        return None
    if not rest or rest[0].startswith("-"):
        return None
    name = "test" if rest[0] == "t" else rest[0]
    data = core.read_json(os.path.join(cwd, "package.json"), {})
    scripts = data.get("scripts") if isinstance(data, dict) else None
    body = scripts.get(name) if isinstance(scripts, dict) else None
    if not isinstance(body, str) or f"pre{name}" in scripts or f"post{name}" in scripts or \
            re.search(r"[\n;|&<>`$]", body):
        return None
    try:
        words = shlex.split(body)
    except ValueError:
        return None
    return words + [w for w in rest[1:] if w != "--"], cwd


def _test_places(runner, top: str) -> list:
    """The folders and files a runner collects its tests from, relative to `top`; [] when it can be anywhere below its
    root: the paths its command names, else unittest's start folder or pytest's testpaths."""
    from . import testx
    root = "" if runner["root"] == "." else runner["root"]
    places = list(runner.get("scope") or [])
    if not places and runner.get("start") not in (None, "", "."):
        places = [os.path.join(root, runner["start"])]
    if not places and runner["name"] == "pytest":
        rules = testx._pytest_config(top, root)
        places = [os.path.join(root, x) for x in (rules[1] or [])] if rules else []
    places = [os.path.normpath(x).replace("\\", "/") for x in places]
    return [] if any(x == "." or x.startswith("..") or re.search(r"[*?\[]", x) for x in places) else places


# Sections and keys of pyproject.toml that name a folder without letting a test read it: linters, coverage, and the
# folders pytest stays out of
_LINT_SECTION = re.compile(r"(?ms)^\[tool\.(?:ruff|mypy|black|pyright|basedpyright|coverage|isort|pylint)\b.*?"
                           r"(?=^\[|\Z)")
_STAYS_OUT = re.compile(r"(?ms)^[ \t]*norecursedirs[ \t]*=[ \t]*(?:\[.*?\]|[^\n]*)")


def _names_folder(top: str, folder: str) -> str:
    """The first file outside `folder` (or besides it, when it is a file) that names it, so that a test could read or
    import what it holds: code, a setting such as a search path, or a link into it. Documents, workflows, lockfiles,
    package.json's scripts and linter settings do not count. "?" when git cannot say, "" when no file names it."""
    name = folder.rpartition("/")[2]
    word = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    skip = [f":(exclude,top,glob)**/{x}" for x in ("*.md", "*.lock", "pnpm-lock.yaml", "package-lock.json")]
    rc, out, _ = core.git(top, "grep", "-lzIF", "--untracked", "-e", name, "--", ":(top)",
                          f":(exclude,top){folder}", ":(exclude,top).github", *skip)
    if rc not in (0, 1):
        return "?"
    for f in out.split("\0") if rc == 0 else ():
        try:
            text = (Path(top) / f).read_text(errors="replace") if f else ""
        except OSError:
            return f
        if f.rpartition("/")[2] == "package.json":
            data = core.read_json(Path(top) / f, None)
            text = json.dumps({k: v for k, v in data.items() if k != "scripts"}) if isinstance(data, dict) else text
        elif f.rpartition("/")[2] == "pyproject.toml":
            text = _STAYS_OUT.sub("", _LINT_SECTION.sub("", text))
        if word.search(text):
            return f
    rc, out, _ = core.git(top, "ls-files", "-s", "-z")
    if rc != 0:
        return "?"
    links = [x.partition("\t")[2] for x in out.split("\0") if x.startswith("120000 ")]
    return next((f for f in links if core.is_under(Path(top) / f, Path(top) / folder)), "")


def _apart(f: str, places) -> str:
    """The highest folder that holds `f` and none of `places`, or `f` itself when each of its folders holds one."""
    from . import testx
    parts = f.split("/")
    for k in range(1, len(parts)):
        d = "/".join(parts[:k])
        if not any(testx._under(x, d) or testx._under(d, x) for x in places):
            return d
    return f


def _reaches(top: str, runner, run: str, changed, cache) -> tuple:
    """The first changed file that can reach the tests of `runner` -> (file, why), or None when none can. devkit's
    import graph (testx) says which tests each file reaches. A file that reaches none of the suite's is out of its
    reach only when it is also apart from where the suite collects its tests, and neither the command nor any file
    elsewhere names the folder that holds it (_names_folder)."""
    from . import testx
    key = ("repo", tuple(changed))
    if key not in cache:
        cache[key] = testx._Repo(top, extra=changed)
    repo, root = cache[key], runner["root"]
    places = _test_places(runner, top) or ([] if root == "." else [root])
    for f in changed:
        if ("one", f) not in cache:
            cache[("one", f)] = testx._one(repo, f)
        mode, tests, why, folder = cache[("one", f)]
        if mode == "none" or testx._tool_config(f):
            continue
        if any(testx._lang(t) == runner["lang"] and testx._under(t, root) and
               (not places or any(testx._under(t, x) for x in places)) for t in tests):
            return f, why
        if not places or any(testx._under(f, x) for x in places) or (mode == "all" and (folder == "." or any(
                testx._under(x, folder) or testx._under(folder, x) for x in places))):
            return f, why
        away = _apart(f, places)
        name = away.rpartition("/")[2]
        if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", run):
            return f, f"the command names {name}"
        if ("named", away) not in cache:
            cache[("named", away)] = _names_folder(top, away)
        if cache[("named", away)]:
            return f, f"{cache[('named', away)]} names {away}, so a test here could read it"
    return None


def _resume_plan(c, s, rec, tree, cache):
    """-> ("kept" | "partial" | "full", detail) for one step on `tree`, from its last recorded result. A step whose
    outputs are read later runs whole, or is kept with the outputs it recorded; a step that reads values from earlier
    jobs or steps runs again when they changed."""
    if rec and s.get("inputs") is not None and rec.get("inputs") != s["inputs"]:
        return "full", "the values it reads from earlier jobs or steps changed"
    how, detail = _resume_decision(c, s, rec, tree, cache)
    if s.get("outputs_read") and how == "partial":
        return "full", "later steps read its outputs"
    if s.get("outputs_read") and how == "kept" and not isinstance(rec.get("outputs"), dict):
        return "full", "its outputs were not recorded"
    return how, detail


def _resume_decision(c, s, rec, tree, cache):
    """-> ("kept" | "partial" | "full", detail) for one step on `tree`, from its last recorded result."""
    from . import testx
    if not rec or rec.get("command") != s["run"] or not rec.get("tree"):
        return "full", ("never run" if not rec else "its command changed")
    if rec["tree"] not in cache:
        cache[rec["tree"]] = _tree_diff(c.top, rec["tree"], tree)
    changed = cache[rec["tree"]]
    if changed is None:
        return "full", "the tree it ran on is gone"
    runner = testx.recognize(s["run"], s["cwd"], c.top)
    if runner and (rec.get("complete") is not True or rec.get("completion_version") != 1):
        return "full", "the previous test selection has no completion evidence"
    if rec.get("rc") != 0:
        if runner and rec.get("failed") and not runner["failfast"]:
            return "partial", {"runner": runner, "failed": rec["failed"], "changed": changed}
        return "full", "failed last time"
    if not changed:
        return "kept", "same tree"
    host = _resume_host(c, rec["tree"], tree, changed, cache)
    if host and not _reads_every_file(s["run"]):  # a scanner reads the workflow too: a comment can leak a key
        return "kept", host
    suite = runner or _suite_of(s["run"], s["cwd"], c.top)
    if suite:
        hit = _reaches(c.top, suite, s["run"], changed, cache)
        if not hit:
            return "kept", "no change since reaches its tests"
        if not runner:
            return "full", f"{hit[0]} changed: {hit[1]}"
        return "partial", {"runner": runner, "failed": [], "changed": changed, "cause": hit[0]}
    key = ("radius", rec["tree"])
    if key not in cache:
        cache[key] = testx.blast_radius(c.top, changed)
    if cache[key]["mode"] == "none" and not _reads_every_file(s["run"]):
        return "kept", "only docs changed since"
    first = next((f for f, why in cache[key]["reasons"] if why != "docs: no tests"), changed[0])
    more = f" and {len(changed) - 1} more file(s)" if len(changed) > 1 else ""
    return "full", f"{first}{more} changed, and its command does not say which files it reads"


# The run's own values while run_local_ci replays it: each step writes its outputs to a $GITHUB_OUTPUT file of its
# own; the job's `outputs:` read them as steps.<id>.outputs.<name>; the jobs after it read those and its result as
# needs.<job>.outputs.<name> and needs.<job>.result. A value this Mac cannot know (a job or step that did not run
# here) stays UNKNOWN, and whatever reads it is not run: devkit says which value and why instead of failing a check.


def _read_outputs(path) -> dict:
    """A step's $GITHUB_OUTPUT file -> {name: value}, read as the runner reads it: `name=value` lines and
    `name<<DELIMITER` blocks."""
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return {}
    out, i = {}, 0
    while i < len(lines):
        ln = lines[i]
        i += 1
        eq, hd = ln.find("="), ln.find("<<")
        if hd > 0 and (eq < 0 or hd < eq):
            name, delim, body = ln[:hd], ln[hd + 2:], []
            while i < len(lines) and lines[i] != delim:
                body.append(lines[i])
                i += 1
            i += 1
            out[name] = "\n".join(body)
        elif eq > 0:
            out[ln[:eq]] = ln[eq + 1:]
    return out


def _log_text(path, fallback: str = "") -> str:
    """A step's log text, or `fallback` when the log is gone: a step can remove the folder the log lives in."""
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return fallback


def _flatten(prefix: str, v) -> dict:
    """An object under the dotted names expressions read: matrix, matrix.shard, matrix.config.arch …"""
    out = {prefix: v}
    if isinstance(v, dict):
        for k, x in v.items():
            out.update(_flatten(f"{prefix}.{k}", x))
    return out


def _matrix_legs(m) -> list:
    """GitHub's combinations of a matrix object: the product of its keys' values without the `exclude`d ones; each
    `include` entry extends every combination whose original values it keeps, or is a combination of its own."""
    if not isinstance(m, dict):
        return []
    keys = {str(k): (v if isinstance(v, list) else [v]) for k, v in m.items() if k not in ("include", "exclude")}
    combos = [{}] if keys else []
    for k, vals in keys.items():
        combos = [dict(c, **{k: v}) for c in combos for v in vals]
    excluded = [e for e in (m.get("exclude") or []) if isinstance(e, dict)]
    combos = [c for c in combos if not any(all(c.get(k) == v for k, v in e.items()) for e in excluded)]
    originals, extra = [dict(c) for c in combos], []
    for inc in m.get("include") or []:
        if not isinstance(inc, dict):
            continue
        hit = False
        for c, o in zip(combos, originals):
            if all(o[k] == v for k, v in inc.items() if k in o):
                c.update(inc)
                hit = True
        if not hit:
            extra.append(dict(inc))
    return combos + extra


def _status_fns(failed: bool, skipped: bool = False) -> dict:
    return {"always": True, "success": not (failed or skipped), "failure": failed, "cancelled": False}


def _interpolate(text, ctx: dict):
    """The run's own values put into the `${{ }}` expressions of `text` that read needs, steps or matrix -> (text, the
    expressions it could not evaluate). Expressions on other contexts stay as written."""
    from . import pipelines
    missing = []

    def put(m):
        if not _RUN_VALUES.search(m.group(1)):
            return m.group(0)
        v = pipelines.eval_value(m.group(1), ctx)
        if v is pipelines.UNKNOWN:
            missing.append(m.group(1).strip())
            return m.group(0)
        return pipelines.as_text(v)
    return _EXPR.sub(put, text or ""), missing


def _not_known(texts, ctx: dict, why: dict) -> str:
    """The run's own values that `texts` read and this Mac does not know, and why."""
    from . import pipelines
    names = [n for t in texts for n in _RUN_NAME.findall(t or "")]
    names = [n for n in dict.fromkeys(names) if pipelines._lookup(ctx, n) is pipelines.UNKNOWN] or ["a value"]
    whys = [why[k] for k in dict.fromkeys(".".join(n.split(".")[:2]) for n in names) if k in why]
    return f"reads {', '.join(names[:3])}, not known here" + (f" ({'; '.join(whys[:2])})" if whys else "")


def _needs_ctx(j, done: dict):
    """What job `j` knows of the jobs it needs, and of a ready pull request on macOS -> (context, why each needed job
    left something unknown)."""
    ctx = {"github.event_name": "pull_request", "github.event.pull_request.draft": False, "runner.os": "macOS"}
    why = {}
    for n in j["needs"]:
        r = done.get((j["file"], n))
        if r is None:
            continue
        ctx[f"needs.{n}.result"] = r["result"]
        if r["outputs"] is not None:
            ctx[f"needs.{n}.outputs."] = ""  # a name the job did not set is empty, as on GitHub
            ctx.update({f"needs.{n}.outputs.{k}": v for k, v in r["outputs"].items()})
        if r.get("why"):
            why[f"needs.{n}"] = f"{n}: {r['why']}"
    return ctx, why


def _chain(j, jobs) -> list:
    """The ids of every job `j` waits for in its workflow: the ones it needs, then the ones those need."""
    needs = {x["id"]: x["needs"] for x in jobs if x["file"] == j["file"]}
    out, left = [], list(j["needs"])
    while left:
        n = left.pop(0)
        if n in needs and n not in out and n != j["id"]:
            out.append(n)
            left += needs[n]
    return out


def _skip_dependents(jobs) -> None:
    """Skip the jobs that wait for a job GitHub skips (its own `if:` is false on a pull request), through any number
    of jobs in between, unless their `if:` calls a status function (`always()`): GitHub's rule for a chain of jobs."""
    from . import pipelines
    never = {(j["file"], j["id"]) for j in jobs if j["never"]}
    for j in jobs:
        first = next((n for n in _chain(j, jobs) if (j["file"], n) in never), None)
        if first and not pipelines._STATUS_FN.search(j["cond"] or ""):
            j["never"] = True
            if not j["skip"] or j["blocking"]:
                j.update(skip=f"needs {first}, which is skipped", blocking=False)


def _job_verdict(j, ctx: dict, why: dict, done: dict, chain=()):
    """Does job `j` run at this point of the run? -> None, or (reason, blocking, its result). As on GitHub, a job
    whose `if:` calls no status function is skipped when a job it waits for (`chain`, _chain) failed or was
    skipped."""
    from . import pipelines
    got = {n: done[(j["file"], n)]["result"] for n in chain or j["needs"] if (j["file"], n) in done}
    failed = [n for n, r in got.items() if r == "failure"]
    skipped = [n for n, r in got.items() if r == "skipped"]
    if (failed or skipped) and not pipelines._STATUS_FN.search(j["cond"] or ""):
        return f"needs {(failed or skipped)[0]}, which {'failed' if failed else 'was skipped'}", False, "skipped"
    if not j["decide"]:
        return None
    v = pipelines.eval_if(j["cond"], ctx, _status_fns(bool(failed), bool(skipped)))
    if v is True:
        return None
    if v is False:
        return f"if: {j['cond'][:50]} is false here", False, "skipped"
    return f"conditional job (if: {j['cond'][:50]}): {_not_known([j['cond']], ctx, why)}", True, pipelines.UNKNOWN


def _job_legs(j, ctx: dict, why: dict):
    """The combinations of a matrix an expression gives -> (legs, "") or (None, why there are none here)."""
    from . import pipelines
    m = re.fullmatch(r"\$\{\{(.*)\}\}", j["matrix"], re.S)
    v = pipelines.eval_value(m.group(1), ctx) if m else pipelines.UNKNOWN
    if not isinstance(v, dict):
        return None, f"matrix {j['matrix'][:60]}: " + (_not_known([j["matrix"]], ctx, why)
                                                        if v is pipelines.UNKNOWN else "not an object")
    legs = _matrix_legs(v)
    if not legs:
        return None, f"matrix {j['matrix'][:60]} has no combinations (GitHub fails such a job)"
    return legs, ""


def _leg_label(j, leg: dict) -> str:
    """One combination's job name, as GitHub shows it: the `name:` with the matrix values put in, or the job and
    the values."""
    from . import pipelines
    if j["title"]:
        name, missing = _interpolate(j["title"], _flatten("matrix", leg))
        if not missing and "${{" not in name and name.strip():
            return name.strip()
    return f"{j['job']} ({', '.join(pipelines.as_text(v) for v in leg.values())})"


def _resolve_step(st, ctx: dict, why: dict, root, failed: bool):
    """A step that reads the run's own values, with the values of this point of the run: ready to run, or skipped with
    the reason (blocking when a value it reads is not known here)."""
    from . import pipelines
    raw, s = st["raw"], dict(st)
    cond = raw["if"]
    if cond and _RUN_VALUES.search(cond):
        v = pipelines.eval_if(cond, ctx, _status_fns(failed))
        if v is False:
            s.update(skip=f"if: {cond[:50]} is false here", blocking=False, never=True)
            return s
        if v is None:
            s.update(skip=f"conditional (if: {cond[:40]}): {_not_known([cond], ctx, why)}", blocking=True)
            return s
        cond = ""
    env, inputs, missing = {}, {}, []
    for k, val in st["env"].items():
        env[k], miss = _interpolate(val, ctx)
        missing += miss
        if _reads(val):
            inputs[k] = env[k]
    run, miss = _interpolate(raw["run"], ctx)
    wd, miss_wd = _interpolate(raw["wd"] or "", ctx)
    missing += miss + miss_wd
    if missing:
        s.update(skip=_not_known(missing, ctx, why), blocking=True)
        return s
    s["skip"], s["blocking"], here, s["dropped"] = _step_plan(run, raw["shell"], cond, wd or None, root, env,
                                                              outputs_read=st["outputs_read"])
    s["never"] = bool(s["skip"]) and bool(cond) and _condition(cond) == "never"
    if not s["skip"] and wd:
        s["cwd"] = str(Path(root) / wd)
    s["run"], s["env"], s["inputs"] = _expand(here, root), env, inputs
    return s


def _record_step(ctx: dict, why: dict, s, outcome, outputs) -> None:
    """A step's outcome and outputs, for the steps after it and the job's outputs. outcome None: it did not run here,
    so neither is known; outputs None: it ran, but its outputs are not known."""
    sid = s.get("id")
    if not sid:
        return
    if outcome is None:
        why[f"steps.{sid}"] = f"step {sid}: {s.get('skip') or 'did not run here'}"
        return
    ctx[f"steps.{sid}.outcome"] = ctx[f"steps.{sid}.conclusion"] = outcome
    if outputs is None:
        why[f"steps.{sid}"] = f"step {sid}: its outputs were not recorded"
        return
    ctx[f"steps.{sid}.outputs."] = ""  # a name the step did not write is empty, as on GitHub
    ctx.update({f"steps.{sid}.outputs.{k}": v for k, v in outputs.items()})


def _job_outputs(j, ctx: dict) -> dict:
    """The job's `outputs:` at its end; one devkit cannot evaluate here is UNKNOWN."""
    from . import pipelines
    out = {}
    for k, v in j["outputs"].items():
        text, missing = _interpolate(v, ctx)
        out[k] = pipelines.UNKNOWN if missing or "${{" in text else text
    return out


def _job_order(jobs) -> list:
    """Each workflow's jobs in an order their needs allow, the file's order where they leave a choice."""
    out, files = [], list(dict.fromkeys(j["file"] for j in jobs))
    for f in files:
        left = [j for j in jobs if j["file"] == f]
        ids, done = {j["id"] for j in left}, set()
        while left:  # a cycle (GitHub refuses the workflow) keeps the file's order
            j = next((x for x in left if all(n in done or n not in ids for n in x["needs"])), left[0])
            left.remove(j)
            done.add(j["id"])
            out.append(j)
    return out


STEP_FLOOR_MIN = 30  # a local step's limit when neither its workflow nor its history says more


def _minutes(value):
    """A `timeout-minutes` value -> a positive number of minutes, or None (an expression, or not a number)."""
    try:
        m = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return (int(m) if m == int(m) else m) if m > 0 else None


def _longest_pass(rec):
    """The longest whole pass, in seconds, recorded for a local step: the record's `longest`, kept across partial
    reruns, else its own duration when it was a whole pass; None when it never passed whole here."""
    if not isinstance(rec, dict):
        return None
    kept = rec.get("longest")
    if isinstance(kept, (int, float)) and not isinstance(kept, bool) and kept > 0:
        return float(kept)
    secs = rec.get("secs")
    if rec.get("rc") == 0 and rec.get("how") == "full" and isinstance(secs, (int, float)) and secs > 0:
        return float(secs)
    return None


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except PermissionError:
        return True  # a member runs as another user (sudo): it is there, though no signal reaches it
    except OSError:
        return False
    return True


def _signal_group(proc, sig, grace: float) -> None:
    """Send `sig` to the group `proc` leads and wait up to `grace` seconds for every process of it to end."""
    with contextlib.suppress(OSError):
        os.killpg(proc.pid, sig)
    end = time.monotonic() + grace
    while _group_alive(proc.pid) and time.monotonic() < end:
        proc.poll()  # reap the shell, so it does not keep the group alive as a zombie
        time.sleep(0.05)


def _stop_group(proc, grace: float = 5.0) -> None:
    """Stop every process of the group `proc` leads (it started with start_new_session): SIGTERM, up to `grace`
    seconds for them to end, then SIGKILL, and reap the shell. A second Ctrl-C during the grace ends the wait at
    once, not the stop: the SIGKILL still goes out and the shell is reaped before the interrupt goes on, so a process
    that ignores SIGTERM never outlives dev ci --run."""
    try:
        _signal_group(proc, signal.SIGTERM, grace)
    finally:
        if _group_alive(proc.pid):
            _signal_group(proc, signal.SIGKILL, grace)
        proc.wait()


def _signal_exit(signum) -> BaseException:
    """What a signal raises in dev while a step runs: KeyboardInterrupt for Ctrl-C, else SystemExit with the shell's
    exit code for a process the signal ended."""
    return KeyboardInterrupt() if signum == signal.SIGINT else SystemExit(128 + signum)


def _step_shell(argv: list, cwd, stdout, env: dict, timeout: float, grace: float = 5.0):
    """Run one `dev ci --run` step's shell in a session of its own -> CompletedProcess. Past `timeout` seconds every
    process of its group stops before TimeoutExpired is raised: subprocess.run's timeout ends only the shell, and the
    suite the shell started ran on, writing the step's log. Ctrl-C stops them too, and so do SIGTERM and SIGHUP to
    dev (a stopped agent task, a closed terminal), which no longer reach a session of their own: while the step runs
    they raise SystemExit where they would end dev at once, and dev exits 128 + the signal once the step stopped. A
    signal dev ignores (SIGHUP under nohup) or handles itself keeps its handler. A Ctrl-C, SIGTERM or SIGHUP that
    comes while Popen still starts the shell, which may run already, waits until Popen hands it over, then stops it
    the same way: raised inside Popen, it left dev no shell to stop, and the step ran on after dev exited. The shell
    gets `env` without the call token (identity.detached_env), whoever built it: a step's processes never act for the
    call that ran dev."""
    from . import identity
    starting, held = [True], []

    def on_signal(signum, frame):
        if starting:
            held.append(signum)
            return
        raise _signal_exit(signum)
    saved = {}
    for sig, default in ((signal.SIGINT, signal.default_int_handler), (signal.SIGTERM, signal.SIG_DFL),
                         (signal.SIGHUP, signal.SIG_DFL)):
        try:
            if signal.getsignal(sig) == default:
                saved[sig] = signal.signal(sig, on_signal)
        except (ValueError, OSError):  # not the main thread: only the main thread can handle a signal
            pass
    try:
        try:
            proc = subprocess.Popen(argv, cwd=cwd, stdout=stdout, stderr=subprocess.STDOUT,
                                    env=identity.detached_env(env), start_new_session=True)
        except BaseException:
            starting.clear()  # no shell started: a signal from here on ends dev at once
            if held:
                raise _signal_exit(held[0]) from None
            raise
        try:
            starting.clear()
            if held:
                raise _signal_exit(held[0])
            return subprocess.CompletedProcess(argv, proc.wait(timeout=timeout))
        except BaseException:  # the limit, KeyboardInterrupt, or SystemExit from SIGTERM or SIGHUP
            _stop_group(proc, grace)
            raise
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)


def step_limit(s, rec=None, given=None) -> tuple:
    """The minutes local step `s` may run and where that number comes from -> (minutes, source): `given` (the
    command line's --step-timeout); else the step's own timeout-minutes, then its job's, as the workflow declares
    them; else 1.5 times the longest whole pass recorded here (`rec`, its step record), rounded up to a minute, when
    that is above the floor; else the floor. A limit from history never lowers the floor: a step that ran fast once
    (a warm cache) still gets the floor when it runs cold. A job with a literal matrix runs once here over what its
    legs share on a runner (devkit's tests: the whole suite, in two parts there), so its timeout-minutes, which is one
    leg's, gives way to a longer limit from history."""
    if given:
        return given, "--step-timeout"
    if s.get("timeout"):
        return s["timeout"], "the step's timeout-minutes"
    longest = _longest_pass(rec)
    mins = math.ceil(longest * 1.5 / 60) if longest else 0
    learned = f"1.5 × its longest pass here ({_fmt_secs(longest)})" if longest else ""
    if s.get("job_timeout"):
        if s.get("one_leg") and mins > s["job_timeout"]:
            return mins, learned + ", over the job's timeout-minutes for one matrix leg"
        return s["job_timeout"], "the job's timeout-minutes"
    if mins > STEP_FLOOR_MIN:
        return mins, learned
    return STEP_FLOOR_MIN, f"the {STEP_FLOOR_MIN}-minute default"


def _docker_space(top) -> str:
    """The warning for a repository that names Testcontainers in its code or build files while Docker's disk on this
    Mac is nearly full or does not answer (disk.docker_space_warning), else ""."""
    from . import disk
    if not core.have("colima") or core.git(top, "grep", "-qIi", "testcontainers", "--", ":(top)",
                                           ":(exclude,top,glob)**/*.md", ":(exclude,top).github")[0] != 0:
        return ""
    name = disk.docker_profile(disk.running_profiles())
    return disk.docker_space_warning(name) if name else ""


def _name_dead(top):
    """Say which code of the branch's change surely nothing uses. It never changes the result of the run: the project's
    own pipeline decides what fails (docs/dead-code.md says how to make it `dev dead`)."""
    from . import dead, testx
    notes = []
    try:
        found = dead.added_by(top, [os.path.join(top, f) for f in testx.changed_files(top)], seconds=None, notes=notes)
    except Exception as e:
        found, notes = [], [f"not checked: {type(e).__name__}; run dev dead"]
    for n in notes:
        ui.warn(f"dead code {n}")
    if found:
        ui.warn(f"the change adds {len(found)} piece{'s' if len(found) != 1 else ''} of dead code, which fails nothing "
                "here: " + "; ".join(dead.said(x) for x in found[:5]) + (" …" if len(found) > 5 else "") + " · dev dead")


def run_local_ci(c, dry_run=False, keep_going=False, step_timeout=None, resume=False) -> int:
    from . import identity, pipelines
    jobs = _job_order(plan(c.top))
    _skip_dependents(jobs)
    if not jobs:
        return fail("no GitHub Actions workflows to run here",
                    'run your local suite, then: dev ci --mark-passed --note "<command>: <result>"')
    from . import changes  # a repository with change fragments: CHANGELOG.md is written on release branches only
    bad = changes.ci_problem(c.top, c.branch)
    if bad and not dry_run:
        return fail(*bad)
    if bad:  # a dry run still plans the steps, and says the real run stops here
        ui.warn(f"dev ci --run would fail before any step: {bad[0]}")
        for ln in bad[1].splitlines():
            print(f"  {ui.dim(ln)}", file=sys.stderr)
    runnable = [s for j in jobs if not j["skip"] for s in j["steps"] if not s["skip"]]
    skipped = [(j["job"], j["workflow"], j["skip"], j["blocking"]) for j in jobs if j["skip"]] + \
              [(s["job"], s["name"], s["skip"], s["blocking"]) for j in jobs if not j["skip"] for s in j["steps"]
               if s["skip"] and s["skip"] != "setup"]
    setup = sum(1 for j in jobs for s in j["steps"] if s["skip"] == "setup")
    history = _step_history(c)  # each step's longest pass in any checkout of the project: its limit (step_limit)
    records = step_records(c) if resume else {}  # each step's last record in this checkout: what --resume keeps
    if resume and not records:
        info("nothing recorded yet: --resume runs every step")
        resume = False
    if dry_run:
        tree, cache = (work_tree(c.top) if resume else None), {}
        print(ui.section(f"Local CI plan · {len(runnable)} step(s) · {len(skipped)} skipped · {setup} setup action(s)"))
        for s in runnable:
            cwd = "" if s["cwd"] == c.top else f"  (in {os.path.relpath(s['cwd'], c.top)})"
            how = ""
            if s.get("dynamic"):
                how = "  settled when the run gets there: it reads needs, steps or matrix values"
            elif resume and tree:
                d, detail = _resume_plan(c, s, records.get(_step_key(s)), tree, cache)
                how = f"  resume: {d}" + (f" ({detail})" if isinstance(detail, str) else
                                          " (failed and affected tests; whole step if the change is global)")
            left = f"  setup left out: {'; '.join(s['dropped'])}" if s.get("dropped") else ""
            print(f"  $ {s['job']} › {s['name']}{ui.dim(cwd + how + left)}")
        for j in jobs:
            if not j["skip"] and (j["decide"] or j["matrix"]):
                what = [f"if: {j['cond'][:50]}"] if j["decide"] else []
                what += [f"one run per combination of {j['matrix'][:60]}"] if j["matrix"] else []
                print(f"  {ui.INFO} {j['job']}  {ui.dim('settled when the run gets there: ' + '; '.join(what))}")
        for job, step, why, blk in skipped:
            print(f"  {ui.WARN if blk else '–'} {job} › {step}  {ui.dim(why)}")
        return 0
    import shutil
    import tempfile
    from . import testx
    tree = work_tree(c.top)
    sha, head_tree = _head(c.top)
    shim = None
    if not shutil.which("python") and shutil.which("python3"):
        shim = tempfile.mkdtemp(prefix="devkit-ci-")  # setup-python gives CI a `python`; macOS has python3 only
        # Apple's python3 launcher dispatches by its invoked name; a symlink named python makes it fail. Forward
        # to the selected path without changing that name, preserving every argument and the process exit code.
        launcher = Path(shim) / "python"
        launcher.write_text(f"#!/bin/sh\nexec {shlex.quote(shutil.which('python3'))} \"$@\"\n")
        launcher.chmod(0o700)
        info("python → python3 for these steps (setup-python provides `python` on the runner)")
    if runnable:
        low = _docker_space(c.top)
        if low:
            ui.warn(low)
    _prune_ci_runs()
    logs = _ci_dir() / "logs" / _checkout_key(c)  # this checkout's own: a run in another worktree never empties it
    logs.mkdir(parents=True, exist_ok=True)
    for f in logs.glob("*.log"):
        f.unlink()
    outdir = Path(tempfile.mkdtemp(prefix="devkit-ci-outputs-"))  # each step's $GITHUB_OUTPUT and summary
    results, failed, t_all, cache, count = [], [], time.time(), {}, [0]

    def run_step(s):
        """Run one step: whole, its failed and affected tests, or kept from its last pass -> (rc, its outputs, or
        None when they are not known)."""
        count[0] += 1
        n = count[0]
        key = _step_key(s)
        logs.mkdir(parents=True, exist_ok=True)  # a step may have removed its log folder; the run goes on
        outdir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, CI="true")
        env.update({k: v for k, v in s["env"].items() if "${{" not in v})
        env = identity.runner_env(env)  # the step is the project's code: a dev command in it names nobody
        if shim:
            env["PATH"] = shim + os.pathsep + env.get("PATH", "")
        output = outdir / f"{n:02d}.output"
        output.write_text("")
        env.update(GITHUB_OUTPUT=str(output), GITHUB_STEP_SUMMARY=str(outdir / f"{n:02d}.summary"))
        log = logs / f"{n:02d}-{_slug(s['job'] + '-' + s['name'])[:50]}.log"
        label = f"{s['job']} › {s['name']}"
        command = s["run"].splitlines()[0][:120] if s["run"] else ""
        rec = records.get(key)
        limit, limit_from = step_limit(s, history.get(key), step_timeout)
        longest = _longest_pass(history.get(key))
        decision, detail = _resume_plan(c, s, rec, tree, cache) if resume and tree else ("full", None)
        res = None
        if decision == "full" and detail:  # --resume: why a step that may have passed runs again
            info(f"{label}: the whole step ({detail})")
        if decision == "partial":
            runner = detail["runner"]
            runner["env"] = dict(runner.get("env") or {})
            p = testx.partial(c.top, runner, failed=detail["failed"], changed=detail["changed"],
                              env=dict(env, **runner["env"]), timeout=limit * 60, log=log)
            if "skip" in p:
                decision, detail = "kept", p["skip"]
            elif "whole" in p:
                info(f"{label}: the whole step ({p['whole']})")
                decision = "full"
            else:
                res = p["result"]
        if decision == "kept":
            base = rec.get("base") or {"sha": rec.get("sha"), "tree": rec.get("tree")}
            results.append({"job": s["job"], "step": s["name"], "rc": 0, "secs": 0, "command": command, "how": "kept",
                            "sha": rec.get("sha"), "tree": rec.get("tree"), "base_sha": base.get("sha"),
                            "partials": rec.get("partials") or []})
            print(f"  {ui.OK} {label}  {ui.dim('kept: passed on ' + (rec.get('sha') or '?')[:7] + ' · ' + detail)}")
            return 0, (rec["outputs"] if isinstance(rec.get("outputs"), dict) else None)
        outputs = None
        if res is not None:
            rc, secs, n_tests = (1 if res["failures"] else 0), res["secs"], res["count"]
            cause = f" · {detail['cause']} changed" if detail.get("cause") else ""
            base = rec.get("base") or {"sha": rec.get("sha"), "tree": rec.get("tree")}
            partials = ((rec.get("partials") or []) + [{"sha": sha, "tree": tree, "tests": res["count"]}])[-5:]
            print(f"  {ui.OK if rc == 0 else ui.FAIL} {label}  "
                  f"{ui.dim(f're-ran {n_tests} failed or affected test(s) · {_fmt_secs(secs)}' + cause)}")
            for fx in res["failures"][:10]:
                where = f"{fx['file']}:{fx['line']}" if fx["file"] and fx["line"] else fx["file"] or fx["id"]
                print(f"      {where}  {fx['id']}")
                if fx["message"]:
                    print(f"        {ui.dim(fx['message'][:200])}")
            new = {"job": s["job"], "step": s["name"], "command": s["run"], "rc": rc, "tree": tree, "sha": sha,
                   "clean": tree == head_tree, "secs": round(secs, 1), "ts": int(time.time()), "how": "partial",
                   "tests": res["count"], "runner": res["runner"], "base": base, "partials": partials,
                   "complete": res.get("complete") is True, "completion_version": 1,
                   "failed_tests": [fx["id"] for fx in res["failures"]],
                   "failed": [{"id": fx["id"], "file": fx["file"]} for fx in res["failures"]],
                   "longest": longest}
            results.append({"job": s["job"], "step": s["name"], "rc": rc, "secs": round(secs, 1), "command": command,
                            "how": "partial", "tests": res["count"], "sha": sha, "tree": tree,
                            "base_sha": base.get("sha"), "base_tree": base.get("tree"), "partials": partials})
        else:
            t0 = time.time()
            runner = testx.recognize(s["run"], s["cwd"], c.top)
            completion = None
            argv = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", s["run"]]
            if runner and runner["name"] == "unittest":
                invocation = outdir / f"{n:02d}-unittest"
                invocation.mkdir()
                completion = testx.unittest_completion(invocation)
                argv[-1] = testx.observe_unittest_shell(s["run"], invocation, completion)
            timed_out, launch_error = False, ""
            try:
                with open(log, "w") as fh:
                    rc = _step_shell(argv, cwd=s["cwd"], stdout=fh, env=env, timeout=limit * 60).returncode
            except subprocess.TimeoutExpired:
                rc, timed_out = 124, True
                try:
                    with open(log, "a") as fh:
                        fh.write(f"\ndevkit: the step passed its limit of {limit:g} min; its processes were stopped\n")
                except OSError:
                    pass
            except OSError as e:
                rc, launch_error = 127, str(e)
                try:
                    log.write_text(launch_error)
                except OSError:
                    pass
            secs = time.time() - t0
            outputs = _read_outputs(output)
            output_text = _log_text(log, launch_error)
            # a runner without a completion receipt finished its selection when it failed with the failures it named
            parsed = testx.step_failures(runner, output_text, c.top, t0) if runner else None
            complete = testx.run_complete(runner, rc, completion, parsed or ()) if runner else None
            if runner and not complete and rc == 0:
                rc = 1
                info(f"{label}: the test runner exited without a complete result")
            fails = parsed if rc != 0 else None
            new = {"job": s["job"], "step": s["name"], "command": s["run"], "rc": rc, "tree": tree, "sha": sha,
                   "clean": tree == head_tree, "secs": round(secs, 1), "ts": int(time.time()), "how": "full",
                   "runner": runner["name"] if runner else None,
                   "complete": complete, "completion_version": 1,
                   "failed_tests": [fx["id"] for fx in fails] if fails else None, "failed": fails,
                   "base": {"sha": sha, "tree": tree}, "partials": [], "outputs": outputs,
                   "longest": round(max(longest or 0, secs if rc == 0 else 0), 1) or None}
            results.append({"job": s["job"], "step": s["name"], "rc": rc, "secs": round(secs, 1), "command": command,
                            "how": "full", "sha": sha, "tree": tree})
            print(f"  {ui.OK if rc == 0 else ui.FAIL} {label}  {ui.dim(_fmt_secs(secs))}")
            if s.get("dropped"):
                print(f"      {ui.dim('setup left out here: ' + '; '.join(s['dropped']))}")
            if rc != 0:
                tail = [ln.rstrip()[:200] for ln in _log_text(log, launch_error).splitlines() if ln.strip()][-20:]
                for ln in tail:
                    print(f"      {ui.dim(ui.ANSI_RE.sub('', ln))}")
                if timed_out:  # distinct from a test failure: say which limit stopped it, so a slow step is not misread
                    print(f"      {ui.dim(f'timed out after {limit:g} min (limit from {limit_from})')}")
                    # a run that timed out records no pass, so its history never gives it longer by itself
                    longer = f"dev ci --run --resume --step-timeout {math.ceil(limit * 2)}"
                    print(f"      {ui.dim('when it is slow, not hung: ' + longer)}")
                print(f"      {ui.dim('exit ' + str(rc) + ' · full log: ' + core.tilde(log))}")
                if rc == 127 and s.get("dropped"):
                    print("      " + ui.dim("a tool this step installs on the runner is missing here: install it on "
                                            "this Mac, then dev ci --run --resume"))
        if s.get("inputs") is not None:
            new["inputs"] = s["inputs"]
        if tree:
            _save_step(c, key, new)
        return rc, outputs

    done, stop = {}, False  # (workflow file, job id) -> {result, outputs, why}
    for j in jobs:
        if stop:
            break
        jkey = (j["file"], j["id"])
        if j["skip"]:  # listed already; skipped on GitHub too when only its condition said so
            done[jkey] = {"result": "skipped" if j["never"] else pipelines.UNKNOWN,
                          "outputs": {} if j["never"] else None, "why": j["skip"]}
            continue
        ctx, unknown = _needs_ctx(j, done)
        verdict, legs = _job_verdict(j, ctx, unknown, done, _chain(j, jobs)), [None]
        if verdict is None and j["matrix"]:
            legs, reason = _job_legs(j, ctx, unknown)
            verdict = (reason, True, pipelines.UNKNOWN) if reason else None
        if verdict:
            reason, blk, result = verdict
            skipped.append((j["job"], j["workflow"], reason, blk))
            done[jkey] = {"result": result, "outputs": {} if result == "skipped" else None, "why": reason}
            continue
        ends, outputs = [], {}
        for leg in legs:
            label = j["job"] if leg is None else _leg_label(j, leg)
            lctx = dict(ctx, **_flatten("matrix", leg)) if leg is not None else dict(ctx)
            lwhy = dict(unknown)
            broke, blocked = False, any(st["skip"] and st["blocking"] for st in j["steps"])
            for st in j["steps"]:
                if st["skip"]:
                    _record_step(lctx, lwhy, st, "skipped" if st["never"] else None, {})
                    continue
                s = dict(st, job=label)
                if st["dynamic"]:
                    s = _resolve_step(s, lctx, lwhy, c.top, broke)
                    if s["skip"]:
                        skipped.append((label, s["name"], s["skip"], s["blocking"]))
                        blocked |= s["blocking"]
                        _record_step(lctx, lwhy, s, "skipped" if s["never"] else None, {})
                        continue
                rc, outs = run_step(s)
                _record_step(lctx, lwhy, s, "success" if rc == 0 else "failure", outs)
                if rc != 0:
                    broke = True
                    failed.append(s)
                    if not keep_going:
                        stop = True
                        break
            ends.append("failure" if broke else pipelines.UNKNOWN if blocked else "success")
            outputs = _job_outputs(j, lctx)  # a matrix job's outputs: its last combination's, as on GitHub
            if stop:
                break
        result = "failure" if "failure" in ends else pipelines.UNKNOWN if pipelines.UNKNOWN in ends else "success"
        done[jkey] = {"result": result, "outputs": outputs,
                      "why": "a check in it could not run here" if result is pipelines.UNKNOWN else ""}
    shutil.rmtree(outdir, ignore_errors=True)
    took = _fmt_secs(time.time() - t_all)
    if shim:
        shutil.rmtree(shim, ignore_errors=True)
    for job, step, why, blk in skipped:
        print(f"  {ui.WARN if blk else '–'} {job} › {step}  {ui.dim(why)}")
    _name_dead(c.top)
    blocking = [x for x in skipped if x[3]]
    again = "dev ci --run --resume again (it re-runs only what failed or changed)" if resume else \
        "fix it, then dev ci --run --resume (only what failed or changed)"
    if failed:
        return fail(f"local CI failed: {len(failed)} of {len(results)} step(s) ({took}) · no evidence recorded",
                    again)
    if blocking:
        return fail(f"{len(results)} step(s) passed ({took}), but {len(blocking)} check(s) could not run here · "
                    f"no evidence recorded",
                    'run them yourself, then: dev ci --mark-passed --note "<command>: <result>"')
    if not tree or work_tree(c.top) != tree:
        return fail("files changed while the suite ran · no evidence recorded", "dev ci --run again")
    how = "run" if all(r["how"] == "full" for r in results) else "resumed"
    record_evidence(c, how, tree, steps=results, took=took)
    if how == "resumed":
        kinds = {k: sum(1 for r in results if r["how"] == k) for k in ("full", "partial", "kept")}
        tests = sum(r.get("tests") or 0 for r in results)
        ok(f"local CI passed (resumed): {kinds['full']} full, {kinds['partial']} partial ({tests} test(s)), "
           f"{kinds['kept']} kept in {took} · evidence recorded for tree {tree[:7]} · dev push accepts it")
        return 0
    ok(f"local CI passed: {len(results)} step(s) in {took}" + (f" · {len(skipped)} skipped" if skipped else "") +
       f" · evidence recorded for tree {tree[:7]} · dev push accepts it")
    return 0


# --------------------------------------------------------------------------- gh helpers


def gh_json(args, c=None, timeout=60):
    """-> (parsed JSON, None) or (None, error). JSON on stdout is accepted even with a non-zero exit (pr checks)."""
    rc, out, err = GH(list(args), cwd=c.top if c else None, timeout=timeout)
    if out and out.strip()[:1] in ("[", "{"):
        try:
            return json.loads(out), None
        except ValueError:
            pass
    if rc != 0:
        return None, _first_line(err or out) or f"gh exited with {rc}"
    try:
        return json.loads(out or "null"), None
    except ValueError:
        return None, "unexpected output from gh"


def gh_do(args, c=None, timeout=120):
    """A gh action -> (ok, stdout, error line)."""
    rc, out, err = GH(list(args), cwd=c.top if c else None, timeout=timeout)
    return rc == 0, out, _first_line(err or out)


# --------------------------------------------------------------------------- PR body: template, pre-fill, checks

REPO_TEMPLATES = (".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md", "pull_request_template.md",
                  "PULL_REQUEST_TEMPLATE.md", "docs/pull_request_template.md", "docs/PULL_REQUEST_TEMPLATE.md",
                  ".github/PULL_REQUEST_TEMPLATE/pull_request_template.md")
BUILTIN_TEMPLATE = """## What and why

<!-- Two or three plain sentences: what this changes and why it matters to users or the team. -->

## Changes

<!-- The changes a reviewer must know about, most important first. One line each. -->
-

## How to verify

<!-- The exact commands you ran and their results, then how a reviewer can check it. -->
- Local CI: `<command>` → <result>
- Manual check: <steps, or "not needed">

## Risk and rollback

<!-- What could break, who would notice, and how to undo it. -->

## Links

<!-- Task (T-…), issue (Closes #…), plan, design doc, related PRs. -->
-
"""
SECTION_ALIASES = {
    "what": ("what and why", "what & why", "summary", "description", "what", "why", "motivation", "context",
             "qué y por qué", "que y por que", "resumen", "descripción", "descripcion", "contexto"),
    "changes": ("changes", "what changed", "changelog", "cambios"),
    "verify": ("how to verify", "how to test", "testing", "test plan", "tests", "verification", "how was this tested",
               "how has this been tested", "cómo verificar", "como verificar", "cómo verificarlo",
               "como verificarlo", "pruebas", "verificación"),
    "risk": ("risk and rollback", "risk", "risks", "rollback", "riesgo y vuelta atrás", "riesgos", "riesgo"),
    "links": ("links", "related", "references", "related issues", "issues", "enlaces", "referencias"),
}
STRINGS = {
    "en": {"local_ci": "Local CI", "passed": "passed", "steps": "steps", "attested": "suite passed (attested)",
           "task": "Task", "ticket": "Ticket", "full_on": "full on", "tests_on": "affected tests on",
           "unaffected": "unaffected since"},
    "es": {"local_ci": "CI local", "passed": "superado", "steps": "pasos", "attested": "suite superada (confirmado)",
           "task": "Tarea", "ticket": "Ticket", "full_on": "completo en", "tests_on": "pruebas afectadas en",
           "unaffected": "sin cambios que le afecten desde entonces"},
}
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_PLACEHOLDER = re.compile(r"<(?!https?://|!--)[^<>\n]+>")
_CLOSES = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)\b")
_WORK_ID = re.compile(r"\b([TFBS]-(?=[0-9a-z]*\d)[0-9a-z]{9,})\b")
_JIRA = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")


def lang_of(a=None) -> str:
    """The language of the text devkit writes for the repository host (PR bodies, titles): --lang, else American
    English. devkit's `language` setting is the language of its replies to the developer, never of a PR. Only a
    locale (`es`, `es-ES`, `pt_BR`) is kept: the value names the template's file, so a path never reaches it."""
    given = str((getattr(a, "lang", None) if a is not None else None) or "")
    return given if core.LOCALE_RE.fullmatch(given) and given.lower() != "auto" else "en-US"


def _lang_base(lang: str) -> str:
    return re.split(r"[-_]", lang.lower())[0] or "en"


def pr_template(top, lang="en-US"):
    """-> (template text, source): the repository's own template, else devkit's (per language), else built in."""
    for rel in REPO_TEMPLATES:
        f = Path(top) / rel
        if f.is_file():
            return f.read_text(errors="replace"), rel
    for name in (f"pull_request.{lang}.md", f"pull_request.{_lang_base(lang)}.md", "pull_request.md"):
        f = TEMPLATE_DIR / name
        if f.is_file():
            return f.read_text(errors="replace"), core.tilde(f)
    return BUILTIN_TEMPLATE, "built-in"


def _kind(heading: str):
    h = re.sub(r"[^\w&\s?¿áéíóúñ]", "", heading.lower()).strip(" ?")
    for kind, names in SECTION_ALIASES.items():
        if h in names:
            return kind
    return None


def sections(body: str) -> list:
    """-> [(kind or None, heading, first content line, end line)] over body.split('\\n')."""
    lines = body.split("\n")
    heads = []
    in_comment = False
    for i, ln in enumerate(lines):
        if "<!--" in ln and "-->" not in ln.split("<!--", 1)[1]:
            in_comment = True
        if in_comment:
            if "-->" in ln:
                in_comment = False
            continue
        m = _HEADING.match(ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    out = []
    for n, (i, level, title) in enumerate(heads):
        end = next((j for j, lv, _ in heads[n + 1:] if lv <= level), len(lines))
        out.append((_kind(title), title, i + 1, end))
    return out


def meaningful(text: str) -> list:
    """Lines an author actually wrote: no HTML comments, empty bullets or <placeholders>."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    keep = []
    for ln in text.split("\n"):
        s = ln.strip()
        if not s or re.fullmatch(r"[-*+](\s*\[[ xX]?\])?", s) or _PLACEHOLDER.search(s):
            continue
        keep.append(s)
    return keep


def body_problems(body: str, template: str) -> list:
    """Headings of the required sections (What and why, How to verify) that are missing or empty."""
    required = [(k, t) for k, t, _, _ in sections(template) if k in ("what", "verify")]
    have = {}
    lines = body.split("\n")
    for k, t, s, e in sections(body):
        if k in ("what", "verify") and k not in have:
            have[k] = meaningful("\n".join(lines[s:e]))
    return [t for k, t in required if not have.get(k)]


def _section_text(body: str, kind: str) -> str:
    lines = body.split("\n")
    for k, _, s, e in sections(body):
        if k == kind:
            return "\n".join(meaningful("\n".join(lines[s:e])))
    return ""


def links_for(branch: str, commits: list) -> list:
    text = "\n".join([branch or ""] + [x["subject"] + "\n" + x["body"] for x in commits])
    out = []
    for wid in dict.fromkeys(_WORK_ID.findall(text) + _WORK_ID.findall((branch or "").upper())):
        out.append(("task", wid))
    rest = (branch or "").partition("/")[2]
    for key in dict.fromkeys(_JIRA.findall(rest) + _JIRA.findall("\n".join(x["subject"] for x in commits))):
        if not _WORK_ID.fullmatch(key):
            out.append(("ticket", key))
    nums = _CLOSES.findall(text)
    m = re.match(r"^(?:gh-|issue-|#)?(\d+)(?:-|$)", rest)
    if m:
        nums.insert(0, m.group(1))
    for n in dict.fromkeys(nums):
        out.append(("closes", n))
    return out


def _verify_line(ev, T) -> str:
    if not ev:
        return ""
    sha = (ev.get("sha") or "")[:7]
    if ev.get("how") == "resumed":
        steps = ev.get("steps") or []
        parts = "; ".join(_resumed_step(x, T) for x in steps)
        return f"- {T['local_ci']}: `dev ci --run --resume` → {T['passed']} ({len(steps)} {T['steps']}): {parts} @ {sha}"
    if ev.get("how") == "run":
        names = ", ".join(s["step"] for s in (ev.get("steps") or [])[:4])
        more = f" +{len(ev['steps']) - 4}" if len(ev.get("steps") or []) > 4 else ""
        return f"- {T['local_ci']}: `dev ci --run` → {T['passed']} ({len(ev.get('steps') or [])} {T['steps']}: " \
               f"{names}{more}) @ {sha}"
    if ev.get("note") and (ev.get("how") == "host-only" or not ev["note"].startswith("dev ")):
        return f"- {T['local_ci']}: {ev['note']} @ {sha}"
    return f"- {T['local_ci']}: {T['attested']} @ {sha}"


def _resumed_step(x, T) -> str:
    """One step of resumed evidence: 'Unit: full on abc1234 + 37 affected tests on def5678'."""
    base = (x.get("base_sha") or x.get("sha") or "")[:7]
    chain = "".join(f" + {p.get('tests')} {T['tests_on']} {(p.get('sha') or '')[:7]}" for p in x.get("partials") or [])
    if x.get("how") == "full":
        return f"{x['step']}: {T['full_on']} {(x.get('sha') or '')[:7]}"
    if x.get("how") == "kept":
        return f"{x['step']}: {T['full_on']} {base}{chain} ({T['unaffected']})"
    return f"{x['step']}: {T['full_on']} {base}{chain}"


def _fill(lines, start, end, items, drop) -> list:
    """Replace the placeholder lines `drop` matches in lines[start:end] with `items`; else append after the comment."""
    if not items:
        return lines
    seg = lines[start:end]
    idx = [i for i, ln in enumerate(seg) if drop(ln)]
    if idx:
        seg = seg[:idx[0]] + items + [ln for i, ln in enumerate(seg) if i > idx[0] and i not in idx]
    else:
        last = max([i for i, ln in enumerate(seg) if ln.strip()], default=-1)
        seg = seg[:last + 1] + items + seg[last + 1:]
    return lines[:start] + seg + lines[end:]


def prefill_body(template: str, commits: list, ev, branch: str, lang="en-US") -> str:
    """The template with Changes (commits), Links (T-…, tickets, Closes #n) and How to verify (local CI) filled."""
    T = STRINGS.get(_lang_base(lang), STRINGS["en"])
    lines = template.rstrip("\n").split("\n")
    links = links_for(branch, commits)
    changes = [f"- {x['subject']}" for x in commits if not _WIP_RE.match(x["subject"])]
    link_items = [f"- {T['task']}: {v}" if k == "task" else f"- {T['ticket']}: {v}" if k == "ticket"
                  else f"- Closes #{v}" for k, v in links]
    verify = _verify_line(ev, T)
    bare = lambda ln: bool(re.fullmatch(r"\s*[-*+]\s*", ln))  # noqa: E731
    for kind, _, s, e in reversed(sections(template.rstrip("\n"))):
        if kind == "changes":
            lines = _fill(lines, s, e, changes, bare)
        elif kind == "links":
            lines = _fill(lines, s, e, link_items, bare)
        elif kind == "verify" and verify:
            lines = _fill(lines, s, e, [verify], lambda ln: bool(re.match(r"\s*[-*]\s*(local ci|ci local)\b", ln, re.I))
                          and bool(_PLACEHOLDER.search(ln)))
    return "\n".join(lines) + "\n"


def squash_message(title: str, body: str):
    """(subject, body) for a squash merge: the PR title; the What-and-why paragraph plus Closes #n lines."""
    what = _section_text(body or "", "what")
    if not what:
        paras = [p for p in re.sub(r"<!--.*?-->", "", body or "", flags=re.S).split("\n\n")
                 if p.strip() and not p.strip().startswith("#")]
        what = paras[0].strip() if paras else ""
    closes = list(dict.fromkeys(_CLOSES.findall(body or "")))
    text = "\n\n".join(x for x in (what, "\n".join(f"Closes #{n}" for n in closes)) if x)
    return title.strip(), strip_attribution(text)[0]


def branch_commits(c, base: str) -> list:
    out = core.gitout(c.top, "log", "--reverse", "--format=%h%x1f%s%x1f%b%x1e", f"{base}..HEAD")
    commits = []
    for rec in out.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) >= 2 and parts[0].strip():
            commits.append({"sha": parts[0].strip(), "subject": parts[1].strip(),
                            "body": (parts[2] if len(parts) > 2 else "").strip()})
    return commits


def derive_title(branch: str, commits: list, style: str = "conventional") -> str:
    """The default PR title: the branch's first real commit, else its name; `style` is the repository's title
    convention (title_convention): a plain sentence there, made from a Conventional Commit's summary if need be."""
    real = [x for x in commits if not _WIP_RE.match(x["subject"])]
    head, _, rest = (branch or "").partition("/")
    rest = _JIRA.sub("", rest).strip("-_ ")
    words = re.sub(r"[-_]+", " ", rest).strip()
    if style == "sentence":
        if real:
            m = CC_RE.match(real[0]["subject"])
            cand = _sentence_of(m.group("desc")) if _conventional(real[0]["subject"]) else real[0]["subject"]
            if not _sentence_violation(cand):
                return cand
        verb = {"fix": "Fix", "hotfix": "Fix", "release": "Release", "integration": "Integrate",
                "revert": "Revert"}.get(head)
        return f"{verb} {words}" if verb else _sentence_of(words)
    if real and not message_violation(real[0]["subject"]):
        return real[0]["subject"]
    if head == "release":
        return f"chore(release): {words}"
    if head == "integration":
        return f"chore: integrate {words}"
    kind = {"hotfix": "fix"}.get(head, head)
    return f"{kind}: {words}".strip()


# --------------------------------------------------------------------------- dev pr

PR_FIELDS = ("number,title,state,isDraft,headRefName,baseRefName,statusCheckRollup,reviewDecision,mergeable,"
             "mergeStateStatus,additions,deletions,changedFiles,url,author,updatedAt")


def cmd_pr(a) -> int:
    if a.pr_cmd == "ls" and getattr(a, "all_projects", False):
        return _pr_ls_all(a)
    c = ctx()
    if c is None:
        return _need_repo(c)
    r = need_github(c, "pr " + a.pr_cmd)
    if r is not None:
        return r
    if a.pr_cmd not in ("create", "ls") and not _sel(c, a):
        return refuse("detached HEAD: give a PR number")
    return {"create": _pr_create, "view": _pr_view, "ls": _pr_ls, "checks": _pr_checks, "merge": _pr_merge,
            "ready": _pr_ready, "comment": _pr_comment, "review": _pr_review, "diff": _pr_diff}[a.pr_cmd](c, a)


def _sel(c, a):
    n = getattr(a, "number", None)
    if n:
        return str(n).lstrip("#")
    return c.branch or None


def _checks_word(rollup) -> str:
    from .registry import _checks
    return _checks(rollup or [])


def _pr_line(p) -> str:
    bits = [p.get("state", "").lower() + (" draft" if p.get("isDraft") else ""),
            f"{p.get('headRefName')} → {p.get('baseRefName')}", "checks " + _checks_word(p.get("statusCheckRollup"))]
    if p.get("reviewDecision"):
        bits.append("review " + p["reviewDecision"].lower().replace("_", " "))
    if p.get("mergeable") == "CONFLICTING":
        bits.append("conflicts")
    return f"#{p.get('number')} {p.get('title')} · " + " · ".join(bits)


def _pr_view(c, a) -> int:
    sel = _sel(c, a)
    if not sel:
        return refuse("detached HEAD: give a PR number")
    p, err = gh_json(["pr", "view", sel, "-R", c.slug, "--json", PR_FIELDS + (",body" if a.body else "")], c)
    if p is None:
        return fail(f"no PR for {sel}: {err}")
    if a.json:
        return emit(p)
    print(_pr_line(p))
    print(f"  +{p.get('additions', 0)} −{p.get('deletions', 0)} in {p.get('changedFiles', 0)} file(s) · by "
          f"{(p.get('author') or {}).get('login', '?')} · updated {_age(p.get('updatedAt'))} · {p.get('url')}")
    if a.body:
        text = re.sub(r"<!--.*?-->", "", p.get("body") or "", flags=re.S)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        for ln in text.splitlines()[:60]:
            print("  " + ln)
    return 0


def _pr_create(c, a) -> int:
    b = c.branch
    if not b:
        return refuse("detached HEAD: nothing to open a PR for")
    if b == c.default or b in gitrules.PERMANENT_BRANCHES:
        return refuse(f"`{b}` is the default branch", "dev branch new <type>/<topic>")
    v = gitrules.branch_violation(b)
    if v:
        return refuse(v.split(" Rename it:")[0], "dev branch rename <type>/<topic>, then dev push")
    base = a.base or c.default
    draft = bool(a.draft) or (draft_by_default() and not getattr(a, "ready", False))
    remote = _ref_sha(c.top, f"refs/remotes/origin/{b}")
    head = _ref_sha(c.top, "HEAD")
    if not remote:
        return refuse(f"`{b}` is not on origin yet", "dev push (runs the local-CI gate), then dev pr create"
                      + (" (or dev backup, when that push starts no CI run)" if draft else ""))
    if remote != head:
        return refuse(f"HEAD ({head[:7]}) is not what origin/{b} has ({remote[:7]})",
                      "dev push first" + (" (or dev backup)" if draft else ""))
    lang = lang_of(a)
    existing, _ = gh_json(["pr", "list", "-R", c.slug, "--head", b, "--state", "open", "--json", "number,url"], c)
    if existing and not a.dry_run:
        ok(f"PR #{existing[0]['number']} is already open for {b} · {existing[0]['url']}")
        return 0
    ev = evidence(c, host_only=True) if a.dry_run else _evidence_or_attest(c, a.ci_passed, "pr create")
    if not ev and not a.dry_run:
        why = draft_ci(c, b, head) if draft else ""
        if not draft or why:
            return no_evidence(c, "pr create", draft_ci=why)
    commits = branch_commits(c, f"origin/{base}" if _ref_sha(c.top, f"refs/remotes/origin/{base}") else base)
    conv = title_convention(c)
    title = (a.title or derive_title(b, commits, conv["style"])).strip()
    v = pr_title_violation(c, title, conv)
    if v:
        return refuse(v, f"dev pr create --title {_title_hint(conv)}")
    template, source = pr_template(c.top, lang)
    if a.body_file:
        try:
            body = sys.stdin.read() if a.body_file == "-" else Path(a.body_file).expanduser().read_text()
        except OSError as e:
            return fail(f"cannot read {a.body_file}: {e}")
    else:
        body = prefill_body(template, commits, ev, b, lang)
        if a.edit:
            body = _edit(body)
            if body is None:
                return refuse("--edit needs an interactive terminal",
                              "dev pr create --dry-run > body.md, fill it in, then dev pr create --body-file body.md")
    body, removed = strip_attribution(body)
    missing = body_problems(body, template)
    if a.dry_run:  # the body alone on stdout (`> body.md` works); the summary on stderr
        print(f"title: {title}\ntemplate: {source}\nevidence: {describe_evidence(ev)}" +
              (f"\nstill empty: {', '.join(missing)}" if missing else "") + "\n---", file=sys.stderr)
        print(body)
        return 0
    if missing and not draft:
        return refuse(f"PR body: {' and '.join(f'“{m}”' for m in missing)} {'is' if len(missing) == 1 else 'are'} empty",
                      "dev pr create --dry-run prints the pre-filled body: fill those sections, then "
                      "dev pr create --body-file <file> (or --draft for an early draft)")
    args = ["pr", "create", "-R", c.slug, "--head", b, "--base", base, "--title", title, "--body", body]
    if draft:
        args.append("--draft")
    done, out, err = gh_do(args, c)
    if not done:
        return fail(f"gh pr create failed: {err}")
    url = (out.strip().splitlines() or [""])[-1]
    n = url.rstrip("/").rsplit("/", 1)[-1]
    ok(f"PR #{n} opened{' as draft' if draft else ''} · {title} · {url}" +
       (f" · removed {removed} AI-attribution line(s)" if removed else "") +
       (" · no CI runs on the draft: after `dev ci --run`, `dev pr ready` starts the one run" if draft and not ev
        else " · watch: dev pr checks --watch"))
    _refresh_prs(c)
    return 0


def _refresh_prs(c) -> None:
    """Read the repository's PRs from GitHub again into the cache the dashboard and `dev status` show (kept 15
    minutes otherwise), right after dev changed one. Never fails the command that changed it."""
    if c.provider != "github":
        return
    try:
        from . import registry
        registry.prs(c.slug, refresh=True)
    except Exception:
        pass


def _edit(text: str):
    import tempfile
    if not sys.stdin.isatty():
        return None
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or core.CFG.get("editor") or "vi"
    argv = shlex.split(editor)
    if os.path.basename(argv[0]) in ("code", "cursor", "subl", "zed") and not any(x in argv for x in ("-w", "--wait")):
        argv.append("--wait")
    with tempfile.NamedTemporaryFile("w+", suffix=".md", prefix="dev-pr-", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        EXEC(argv + [path])
        return Path(path).read_text()
    finally:
        os.unlink(path)


def _pr_ls(c, a) -> int:
    me = _me()
    fields = "number,title,headRefName,author,isDraft,statusCheckRollup,reviewDecision,updatedAt,url"
    prs, err = gh_json(["pr", "list", "-R", c.slug, "--state", "open", "--limit", "100", "--json", fields], c)
    if prs is None:
        return fail(f"gh pr list failed: {err}")
    asked, _ = gh_json(["pr", "list", "-R", c.slug, "--state", "open", "--search", "review-requested:@me",
                        "--json", "number"], c)
    asked = {p["number"] for p in (asked or [])}
    mine = [p for p in prs if (p.get("author") or {}).get("login") == me]
    review = [p for p in prs if p["number"] in asked and p not in mine]
    others = [p for p in prs if p not in mine and p not in review]
    if a.json:
        return emit({"mine": mine, "review": review, "others": others if a.all else len(others)})
    rows = []
    for group, items in (("mine", mine), ("review", review)) + ((("other", others),) if a.all else ()):
        for p in items:
            rows.append([group, f"#{p['number']}", p["title"], p["headRefName"],
                         _checks_word(p.get("statusCheckRollup")) + (" draft" if p.get("isDraft") else ""),
                         (p.get("reviewDecision") or "-").lower().replace("_", " "),
                         (p.get("author") or {}).get("login", ""), _age(p.get("updatedAt"))])
    if rows:
        print(ui.table(rows, ["FOR", "#", "TITLE", "BRANCH", "CHECKS", "REVIEW", "BY", "AGE"],
                       max_widths={2: 50, 3: 34}, indent=0))
    else:
        print(f"no open PRs of yours or waiting for your review in {c.slug}")
    if others and not a.all:
        info(f"{len(others)} other open PR(s) · dev pr ls --all")
    return 0


def _pr_ls_all(a) -> int:
    reg = core.read_registry({}) or {}
    me = _me()
    rows, data = [], {"mine": [], "review": []}
    for p in reg.get("projects", []):
        for pr in p.get("prs_open") or []:
            if pr.get("author") == me:
                data["mine"].append(dict(pr, project=p["id"]))
                rows.append(["mine", p["id"], f"#{pr['number']}", pr.get("title", ""), pr.get("checks", "?"),
                             (pr.get("review") or "-").lower().replace("_", " "), _age(pr.get("updated"))])
    if not a.offline:
        found, err = gh_json(["search", "prs", "--review-requested=@me", "--state=open", "--limit", "50", "--json",
                              "repository,number,title,url,updatedAt,isDraft"])
        for pr in found or []:
            repo = (pr.get("repository") or {}).get("nameWithOwner", "?")
            data["review"].append(dict(pr, project=repo.lower()))
            rows.append(["review", repo.lower(), f"#{pr['number']}", pr.get("title", ""), "-", "requested",
                         _age(pr.get("updatedAt"))])
        if found is None:
            ui.warn(f"review queue unavailable: {err}")
    if a.json:
        return emit(data)
    if not rows:
        print("no open PRs of yours or waiting for your review")
    else:
        print(ui.table(rows, ["FOR", "PROJECT", "#", "TITLE", "CHECKS", "REVIEW", "AGE"],
                       max_widths={1: 36, 3: 50}, indent=0))
    try:
        info(f"your PRs from the registry cache ({_age(core.registry_file().stat().st_mtime)} old; "
             f"dev sync refreshes it)")
    except OSError:
        info("no registry cache yet: dev sync builds it")
    return 0


_LINK_RE = re.compile(r"/actions/runs/(\d+)(?:/job/(\d+))?")
_TS_RE = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")
_NOISE_STEP = re.compile(r"^(Post |Set up job|Complete job|Stop containers|Initialize containers)")
_NOISE_LINE = re.compile(r"^(Cleaning up orphan processes|##\[warning\]Node\.js \d+ (is|actions are) deprecated|"
                         r"Post job cleanup|Temporarily overriding HOME)")
_ECHO_RE = re.compile(r"^(\x1b|\^\[)\[36;1m")
_CARET_ANSI = re.compile(r"\^\[\[[0-9;]*m")
_ERR_RE = re.compile(r"(?i)(error|fail|assert|exception|traceback|panic|fatal|expected|✗|×|not ok|^E\s{2,})")


def trim_log(text: str, n: int = 25) -> list:
    """`gh run view --log-failed` output -> the relevant lines: the failing step (from its last ##[group] to the first
    ##[error]), error lines first, then its tail; without post-job noise, timestamps or colour."""
    rows, groups, err_at = [], [], None
    for ln in (text or "").splitlines():
        parts = ln.split("\t", 2)
        if len(parts) == 3 and _NOISE_STEP.match(parts[1].strip()):
            continue
        msg = _TS_RE.sub("", parts[2] if len(parts) == 3 else ln)
        if _ECHO_RE.match(msg):
            continue  # GitHub echoes the step's script in cyan before running it
        msg = _CARET_ANSI.sub("", ui.ANSI_RE.sub("", msg)).rstrip()
        if msg.startswith("##[group]"):
            groups.append(len(rows))
            continue
        if not msg.strip() or msg.startswith(("##[endgroup]", "[command]")) or _NOISE_LINE.match(msg):
            continue
        if msg.startswith("##[error]") and err_at is None:
            err_at = len(rows)
        rows.append(msg.replace("##[error]", "error: ")[:220])
    if err_at is not None:
        start = max([g for g in groups if g <= err_at], default=0)
        rows = rows[start:err_at + 1]
    if len(rows) <= n:
        return rows
    k = max(1, n // 2)
    tail = rows[-k:]
    errs = [r for r in rows[:-k] if _ERR_RE.search(r)][-(n - k):]
    return errs + ["…"] + tail


def failing_logs(c, checks, lines=25, max_jobs=3) -> list:
    """[(check name, its failed log's relevant lines)] for the first failed checks; a job whose log is unavailable
    because it never started gets its cause from its check run's annotation (ciwatch.never_started) instead."""
    from . import ciwatch
    out = []
    for ch in [x for x in checks if x.get("bucket") == "fail"][:max_jobs]:
        m = _LINK_RE.search(ch.get("link") or "")
        if not m:
            continue
        args = ["run", "view", m.group(1), "-R", c.slug, "--log-failed"] + (["--job", m.group(2)] if m.group(2) else [])
        rc, log, err = GH(args, cwd=c.top, timeout=120)
        why = ciwatch.never_started(c.slug, m.group(2), GH) if rc != 0 and m.group(2) else None
        if why:
            out.append((ch.get("name"), [f"never started: {why['cause']}" + (f" ({why['subclass']})" if why["subclass"]
                                                                              else ""), f"next: {why['action']}"]))
            continue
        out.append((ch.get("name"), trim_log(log, lines) if rc == 0 else [f"(log unavailable: {_first_line(err)})"]))
    return out


def _pr_checks(c, a) -> int:
    sel = _sel(c, a)
    if not sel:
        return refuse("detached HEAD: give a PR number")
    fields = "name,state,bucket,link,workflow,startedAt,completedAt"
    if a.watch:
        if sys.stderr.isatty():
            print(ui.dim(f"  watching the checks of {sel} (gh pr checks --watch); only the result is printed"),
                  file=sys.stderr)
        for _ in range(6):  # a fresh push or `dev pr ready`: wait up to ~2 minutes for the real run to report
            rc, out, err = GH(["pr", "checks", sel, "-R", c.slug, "--json", "name,bucket"], cwd=c.top, timeout=60)
            if "no checks reported" not in (out + err).lower() and not _only_skipped(out):
                break
            SLEEP(20)
        args = ["pr", "checks", sel, "-R", c.slug, "--watch", "--interval", str(a.interval)]
        if a.fail_fast:
            args.append("--fail-fast")
        rc, out, err = GH(args, cwd=c.top, timeout=a.timeout * 60)
        if rc == 127 and "timed out" in (err or "").lower():
            print(f"{ui.WARN} checks of {sel} still running after {a.timeout} min · dev pr checks {sel} --watch")
            return 8
    checks, err = gh_json(["pr", "checks", sel, "-R", c.slug, "--json", fields], c)
    if checks is None:
        if "no checks reported" in (err or "").lower():
            print(f"{ui.INFO} no checks reported for {sel} yet")
            return 8
        return fail(f"gh pr checks failed: {err}")
    if a.json:
        return emit(checks)
    count = {}
    for ch in checks:
        count[ch.get("bucket") or "pending"] = count.get(ch.get("bucket") or "pending", 0) + 1
    nfail, npend = count.get("fail", 0) + count.get("cancel", 0), count.get("pending", 0)
    if checks and count.get("skipping", 0) == len(checks):  # a draft's run: no real run yet, never green
        print(f"{ui.INFO} no checks yet for {sel}: every check was skipped (a draft's run, or the real run has not "
              f"reported); the real run starts when the PR is ready (dev pr ready), then dev pr checks {sel} --watch")
        return 8
    mark = ui.FAIL if nfail else ui.INFO if npend else ui.OK
    print(f"{mark} checks {('#' + sel) if sel.isdigit() else sel}: {count.get('pass', 0)} pass · {nfail} fail · "
          f"{npend} pending" + (f" · {count['skipping']} skipped" if count.get("skipping") else ""))
    for ch in checks:
        if ch.get("bucket") in ("fail", "cancel"):
            print(f"  {ui.FAIL} {ch.get('workflow') + ' › ' if ch.get('workflow') else ''}{ch.get('name')} · "
                  f"{ch.get('link') or ''}")
    if nfail:
        for name, rows in failing_logs(c, checks, lines=a.lines):
            print(ui.dim(f"  ── {name}"))
            for ln in rows:
                print("    " + ln)
        info("reproduce locally (dev ci --run), fix, then push once")
    return 1 if nfail else 8 if npend else 0


def _only_skipped(text) -> bool:
    """True when `gh pr checks --json name,bucket` lists checks and every one was skipped."""
    try:
        rows = json.loads(text or "[]")
    except ValueError:
        return False
    return isinstance(rows, list) and bool(rows) and all(
        isinstance(r, dict) and r.get("bucket") == "skipping" for r in rows)


def _rollup_skipped(rollup) -> bool:
    """True when a statusCheckRollup holds checks and every one was skipped."""
    return bool(rollup) and all(str(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() ==
                                "SKIPPED" for c in rollup if isinstance(c, dict))


def _pr_workflows(top) -> bool:
    """True when a workflow runs on pull requests, so a PR without checks means they have not started."""
    from . import ci
    return any(set(wf.get("on") or []) & {"pull_request", "pull_request_target", "merge_group"}
               for wf in ci.workflows(Path(top)))


# The merge states gh merges at once, with --auto too (gh pr merge's isImmediatelyMergeable): nothing on GitHub, such as
# a check or review the base branch requires, holds the merge.
MERGEABLE_NOW = frozenset({"CLEAN", "HAS_HOOKS", "UNSTABLE"})


def merge_gate(c, p, auto=False, with_checks=True) -> list:
    """Reasons `p` must not be merged now (empty: go). `auto`: GitHub merges it later, but only once what the base
    branch requires has passed (merge state BLOCKED), not when every job ends: running checks that nothing on GitHub
    holds the merge for would be merged past at once. `with_checks`: False leaves the checks out, for
    dev pr merge --on-local-evidence, which weighs each one itself (local_evidence_gate)."""
    n = p.get("number")
    why = []
    if p.get("state") != "OPEN":
        return [f"PR #{n} is {str(p.get('state')).lower()}"]
    if p.get("isDraft"):
        why.append(f"PR #{n} is a draft (dev pr ready {n})")
    checks = _checks_word(p.get("statusCheckRollup")) if with_checks else ""
    state = p.get("mergeStateStatus") or ""
    if checks == "failing":
        why.append(f"checks are failing (dev pr checks {n})")
    elif checks == "pending" and not auto:
        why.append(f"checks are still running (dev pr checks {n} --watch; dev pr merge {n} --auto waits only for "
                   f"the checks the base branch requires)")
    elif checks == "pending" and state != "BLOCKED":
        why.append(f"checks are still running and nothing on GitHub holds the merge until they pass (merge state "
                   f"{state.lower() or 'unknown'}), so --auto could merge it before they end (dev pr checks {n} "
                   f"--watch, then dev pr merge {n})")
    elif checks == "none" and _rollup_skipped(p.get("statusCheckRollup")):
        why.append(f"every check was skipped, so no real run has reported yet (dev pr checks {n} --watch)")
    elif checks == "none" and _pr_workflows(c.top):
        why.append("no checks reported yet")
    review = p.get("reviewDecision") or ""
    if review == "CHANGES_REQUESTED":
        why.append("changes were requested")
    elif review == "REVIEW_REQUIRED":
        why.append("an approving review is required")
    if p.get("mergeable") == "CONFLICTING" or state == "DIRTY":
        why.append("it conflicts with the base (dev rebase, then dev push --force-with-lease)")
    elif state == "BEHIND":
        why.append("it is behind the base (dev rebase, re-run the local suite, dev push --force-with-lease)")
    elif state == "BLOCKED" and not why and not auto:
        why.append("branch protection blocks it (required reviews or checks)")
    return why


def unstarted_checks(c, rollup, head) -> tuple:
    """The checks of a PR's statusCheckRollup that did not pass, sorted for dev pr merge --on-local-evidence ->
    (unstarted, other). unstarted: [(name, cause)] of the GitHub Actions jobs of commit `head` (the PR's head) GitHub
    never started for an account limit (ciwatch.never_started's budget class: the job's record has no step, and its
    check run's annotation names the limit). other: [why] of every other check that did not pass: one that ran and
    failed, one GitHub kept from starting for another reason, one still running, a job of another commit, and a
    check that is no GitHub Actions check run: a commit status (StatusContext), which any app or token allowed to
    write statuses sets, whatever its link points at. A check GitHub never started still has a start time in the
    rollup, so only the job's own record says whether it ran."""
    from . import ciwatch
    unstarted, other = [], []
    for ch in [x for x in rollup or [] if isinstance(x, dict)]:
        name = ch.get("name") or ch.get("context") or "a check"
        word = _checks_word([ch])
        if word == "pending":
            other.append(f"“{name}” is still running")
            continue
        if word != "failing":
            continue
        m = _LINK_RE.search(ch.get("detailsUrl") or "") if ch.get("__typename") == "CheckRun" else None
        job = m.group(2) if m else None
        if not job:
            other.append(f"“{name}” failed, and it is no GitHub Actions check run whose start can be checked")
            continue
        rec, err = gh_json(["api", f"repos/{c.slug}/actions/jobs/{job}"], c)
        if not isinstance(rec, dict):
            other.append(f"“{name}”: its job's record could not be read, so nothing shows it never started "
                         f"({err or 'no record'})")
            continue
        if not head or rec.get("head_sha") != head:
            other.append(f"“{name}” is a job of {str(rec.get('head_sha') or '?')[:7]}, not of the PR's head "
                         f"{head[:7] or '?'}, so it says nothing of the checks of the head")
            continue
        why = ciwatch.never_started(c.slug, job, GH, job=rec)
        if not why:
            other.append(f"“{name}” ran and failed")
        elif why["subclass"] != "budget":
            other.append(f"“{name}” never started, but not for an account limit: "
                         f"{why['cause'] or 'no annotation says why'}")
        else:
            unstarted.append((name, why["cause"]))
    return unstarted, other


def _since_last_run(c, tree) -> str:
    """'; the last local run (…) verified a different tree, changed since: <files>' when the newest local CI evidence
    of the project is for another tree than `tree`, else ''."""
    last = next(iter(_markers(c)), None)
    if not (last and tree):
        return ""
    names = core.gitout(c.top, "diff-tree", "-r", "--name-only", last["tree"], tree).splitlines()
    if not names:
        return ""
    more = f" (+{len(names) - 4} more)" if len(names) > 4 else ""
    return (f"; the last local run ({last.get('how')}, {_age(last.get('ts'))}) verified a different tree, changed "
            f"since: {', '.join(names[:4])}{more}")


_RAN = ("run", "resumed")  # the local CI evidence a run of what CI runs produced (dev ci --run, its --resume)


def _not_a_run(ev) -> str:
    """'' when local CI evidence `ev` is a run of what CI runs (_RAN), or CI host settings changed since one
    (host-only); else what it is instead, such as an attestation (--ci-passed) or dev ci --mark-passed."""
    how = ev.get("how")
    if how == "host-only":
        base = (ev.get("base") or {}).get("how")
        return "" if base in _RAN else f"carried over from {_EVIDENCE_LABEL.get(base, base or 'unknown evidence')}"
    return "" if how in _RAN else _EVIDENCE_LABEL.get(how, how or "unknown evidence")


def local_evidence_gate(c, p) -> tuple:
    """Whether PR `p` may merge on local CI evidence (dev pr merge --on-local-evidence): only when every check that
    did not pass is a job of the PR's head GitHub never started for an account limit (unstarted_checks), the head
    contains both the base GitHub reports (baseRefOid) and the base branch's tip as a fetch reads it now, and a local
    run of what CI runs passed on the tree of the head (the evidence dev push and dev pr ready read, but never an
    attestation or dev ci --mark-passed). GitHub merges onto the base as it is now, and baseRefOid can lag it, so
    only a head that contains the fetched tip makes the tree the run verified the tree that lands; a base that
    cannot be fetched is refused. -> (evidence, [(name, cause)] of the checks it stands in for, None), or
    (None, [], (reason, fix))."""
    n, oid, branch = p.get("number"), p.get("headRefOid") or "", p.get("headRefName") or "its branch"
    retry = f'dev pr merge {n} --on-local-evidence --why "<reason>"'
    rollup = p.get("statusCheckRollup") or []
    if _checks_word(rollup) == "none":
        if rollup or _pr_workflows(c.top):
            return None, [], (f"no check of #{n} reported, so nothing shows that GitHub kept them from starting for "
                              f"an account limit (a run with no job looks the same when a workflow file is wrong)",
                              f"dev pr checks {n} --watch; dev run view <id> says why a run has no job")
        return None, [], (f"no check of #{n} failed: there is nothing to merge past on local evidence",
                          f"dev pr merge {n}")
    unstarted, other = unstarted_checks(c, rollup, oid)
    if other:
        return None, [], ("not merging #{} on local CI evidence: {}".format(n, "; ".join(other)),
                          f"dev pr checks {n} shows them: fix what failed and push once, or wait for what runs")
    if not unstarted:
        return None, [], (f"no check of #{n} failed: there is nothing to merge past on local evidence",
                          f"dev pr merge {n}")
    fix = f"git switch {branch} (or its worktree), dev ci --run, then {retry}"
    sha, tree = _head(c.top, oid) if oid else ("", "")
    if not sha:
        return None, [], (f"PR #{n}'s head {oid[:7] or '?'} is not in this checkout, so no local CI evidence can be "
                          f"found for it", f"git fetch origin {branch}, then {fix}")
    base, base_oid = p.get("baseRefName") or c.default, p.get("baseRefOid") or ""
    # an explicit refspec, so the tip read below is the one this fetch wrote, whatever the remote's fetch config
    fetched, err = _fetch(c, f"+refs/heads/{base}:refs/remotes/origin/{base}")
    tip = _ref_sha(c.top, f"refs/remotes/origin/{base}") if fetched else ""
    if not tip:
        return None, [], (f"{base} on origin could not be read"
                          + ("" if fetched else f" (git fetch origin {base} failed{': ' + err if err else ''})")
                          + f", so nothing shows that PR #{n}'s head contains {base} as it is now, which GitHub "
                          f"merges onto", f"git fetch origin {base}, then {retry}")
    if not (base_oid and _ref_sha(c.top, base_oid)):
        return None, [], (f"the base of PR #{n}, {base} at {base_oid[:7] or '?'}, is not in this checkout, so "
                          f"nothing shows that the head contains it", f"git fetch origin {base}, then {retry}")
    # GitHub's baseRefOid can lag the branch's tip, and GitHub merges onto the tip: the head must hold both
    behind = next((at for at in (tip, base_oid) if not _is_ancestor(c.top, at, oid)), "")
    if behind:
        return None, [], (f"PR #{n}'s head {oid[:7]} does not contain {base} at {behind[:7]}: GitHub merges onto "
                          f"{base} as it is now, so the merge would land a tree no local run verified",
                          f"git switch {branch} (or its worktree), dev rebase, dev ci --run, "
                          f"dev push --force-with-lease, then {retry}")
    ev = evidence(c, rev=oid)
    if not ev:
        return None, [], (f"no local CI evidence for {oid[:7]}, the head of PR #{n}{_since_last_run(c, tree)}", fix)
    instead = _not_a_run(ev)
    if instead:
        return None, [], (f"the local CI evidence for {oid[:7]} is {instead}, not a local run of what CI runs, so "
                          f"nothing shows the checks GitHub never started would pass", fix)
    return ev, unstarted, None


def _unstarted_line(unstarted) -> str:
    """'2 check(s) GitHub never started: <the first cause>'."""
    return f"{len(unstarted)} check(s) GitHub never started: {unstarted[0][1]}"


def _kept_here_only(a, repo: dict, head: str, lasting) -> str:
    """With --keep-branch in a repository that deletes merged branches (delete_branch_on_merge, which dev delivery
    apply sets): GitHub deletes the remote branch anyway, so only the local one stays; '' otherwise."""
    if not a.keep_branch or lasting or not repo.get("deleteBranchOnMerge"):
        return ""
    return (f"{head} kept here only (GitHub deletes the remote branch anyway: the repository deletes merged "
            f"branches, delete_branch_on_merge)")


def merge_method(repo: dict, requested=None):
    """-> (method, None) or (None, reason): the requested method if allowed, the only one, the viewer default."""
    allowed = [m for m, k in (("squash", "squashMergeAllowed"), ("merge", "mergeCommitAllowed"),
                              ("rebase", "rebaseMergeAllowed")) if repo.get(k)]
    if not allowed:
        return None, "the repository allows no merge method"
    if requested:
        return (requested, None) if requested in allowed else \
            (None, f"the repository does not allow {requested} merges (allowed: {', '.join(allowed)})")
    if len(allowed) == 1:
        return allowed[0], None
    d = (repo.get("viewerDefaultMergeMethod") or "").lower()
    return (d if d in allowed else allowed[0]), None


def _pr_merge(c, a) -> int:
    sel = _sel(c, a)
    if not sel:
        return refuse("detached HEAD: give a PR number")
    local = getattr(a, "on_local_evidence", False)
    reason = (getattr(a, "why", None) or "").strip()
    if getattr(a, "why", None) is not None and not local:
        return refuse("--why is the reason for --on-local-evidence, which the audit trail records: without it, "
                      "nothing would read or record it",
                      f'dev pr merge {sel} (leave out --why), or for checks GitHub never started for an account '
                      f'limit: dev pr merge {sel} --on-local-evidence --why "<reason>"')
    if local and not reason:
        return refuse("--on-local-evidence needs --why: the audit trail records why the PR merges without its CI",
                      f'dev pr merge {sel} --on-local-evidence --why "<why GitHub cannot run the checks>"')
    if local and a.auto:
        return refuse("--on-local-evidence merges now, on this Mac's evidence, and --auto waits for GitHub's checks",
                      f'leave out --auto: dev pr merge {sel} --on-local-evidence --why "<reason>"')
    p, err = gh_json(["pr", "view", sel, "-R", c.slug, "--json", PR_FIELDS + ",body,headRefOid,baseRefOid"], c)
    if p is None:
        return fail(f"no PR for {sel}: {err}")
    n = p["number"]
    why = merge_gate(c, p, auto=a.auto, with_checks=not local)
    if why:
        hint = None
        if not local and _checks_word(p.get("statusCheckRollup")) == "failing":
            unstarted, other = unstarted_checks(c, p.get("statusCheckRollup"), p.get("headRefOid") or "")
            if unstarted and not other:  # an account limit kept every failing check from starting
                hint = (f"GitHub never started its {len(unstarted)} failing check(s) for an account limit "
                        f"({unstarted[0][1]}); once the local suite passed on its head (dev ci --run), "
                        f"dev pr merge {n} --on-local-evidence --why \"<reason>\" merges it on that evidence")
        return refuse(f"not merging #{n}: " + "; ".join(why), hint)
    ev, unstarted = None, []
    if local:
        ev, unstarted, no = local_evidence_gate(c, p)
        if no:
            return refuse(*no)
    on_local = (f"on local CI evidence ({describe_evidence(ev)}) in place of {_unstarted_line(unstarted)}"
                if local else "")
    repo, err = gh_json(["repo", "view", c.slug, "--json", "squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed,"
                         "deleteBranchOnMerge,viewerDefaultMergeMethod"], c)
    if repo is None:
        return fail(f"cannot read the repository's merge settings: {err}")
    method, err = merge_method(repo, a.method)
    if not method:
        return refuse(err)
    auto = a.auto
    if auto and (p.get("mergeStateStatus") or "") in MERGEABLE_NOW:  # merge_gate refused it with checks running
        auto = False  # gh merges it at once anyway: a plain merge, with the branch deleted and its items closed
        info(f"#{n} can be merged now (its checks passed and nothing on GitHub holds it): merging it, no auto-merge")
    elif auto:
        # gh's repo view has no auto-merge field: the REST API's allow_auto_merge says whether GitHub takes the request
        settings, err = gh_json(["api", f"repos/{c.slug}"], c)
        if not isinstance(settings, dict) or "allow_auto_merge" not in settings:
            return fail(f"cannot tell whether the repository allows auto-merge: {err or 'no allow_auto_merge field'}")
        if settings["allow_auto_merge"] is not True:
            return refuse(f"not merging #{n}: the repository does not allow auto-merge",
                          f"wait for the checks (dev pr checks {n} --watch), then dev pr merge {n}")
    args = ["pr", "merge", str(n), "-R", c.slug, f"--{method}", "--match-head-commit", p.get("headRefOid", "")]
    if method == "squash":
        conv = title_convention(c)
        v = pr_title_violation(c, p.get("title", ""), conv)
        if v:
            return refuse(v + " It becomes the squash commit on " + p.get("baseRefName", c.default) + ".",
                          f"dev gh pr edit {n} --title {_title_hint(conv)}")
        subject, body = squash_message(p["title"], p.get("body") or "")
        args += ["--subject", subject, "--body", body]
    if auto:
        args.append("--auto")
    from . import branches
    lasting = branches.long_lived(c.top, p.get("headRefName") or "", c.default)  # never deleted, here or on GitHub
    if not a.keep_branch and not lasting and not auto:
        args.append("--delete-branch")
    # --keep-branch keeps the local branch; GitHub deletes the remote one anyway where the repository says so
    kept_here = _kept_here_only(a, repo, p.get("headRefName") or "the branch", lasting)
    if a.dry_run:
        ok(f"dry run: would merge #{n} ({method}) into {p.get('baseRefName')}" +
           (" · auto, once the checks and reviews the base branch requires pass" if auto else "") +
           (f" · {on_local}" if on_local else "") +
           (f" · {p.get('headRefName')} kept: {lasting}" if lasting else f" · {kept_here}" if kept_here else
            "" if a.keep_branch or auto else " · delete the branch"))
        if method == "squash":
            print(f"  subject: {subject}\n  body: " + (body.replace("\n", "\n        ") or "-"))
        return 0
    done, out, err = gh_do(args, c, timeout=180)
    if not done:
        return fail(f"gh pr merge failed: {err}")
    if local:  # merged without the checks GitHub never ran: on the record, with the reason and the evidence
        from . import audit
        audit.record("dev.pr.merge.local-evidence", f"{c.slug}#{n}",
                     f"in place of {len(unstarted)} check(s) GitHub never started "
                     f"({', '.join(name for name, _ in unstarted)}): {unstarted[0][1]} · local CI evidence: "
                     f"{describe_evidence(ev)} on tree {(ev.get('tree') or '')[:12]}",
                     why=reason, sha=p.get("headRefOid") or "", check=describe_evidence(ev), repo=c.slug,
                     branch=p.get("headRefName") or "")
    if not auto:  # with --keep-branch, origin is not asked: only what the repository's setting makes GitHub do
        return _merged(c, a, p, method, lasting or (kept_here if a.keep_branch else
                                                    _remote_after_merge(c, p.get("headRefName"))),
                       lasting=bool(lasting), also=on_local + (" · recorded in the audit trail (dev audit)"
                                                               if on_local else ""))
    # gh merges at once a PR that nothing holds any more (the required checks passed meanwhile): what GitHub did
    now, err = gh_json(["pr", "view", str(n), "-R", c.slug, "--json", "state,autoMergeRequest"], c)
    state = (now or {}).get("state") if isinstance(now, dict) else None
    if state == "MERGED":
        return _merged(c, a, p, method, lasting or (
            kept_here if a.keep_branch else
            _remote_after_merge(c, p.get("headRefName"), settle=True) if repo.get("deleteBranchOnMerge") else
            "remote branch kept (the repository does not delete merged branches: dev branch prune --apply)"),
            lasting=bool(lasting))
    if state == "OPEN" and now.get("autoMergeRequest"):
        ok(f"auto-merge ({method}) enabled for #{n}: GitHub merges it once the checks and reviews the base branch "
           f"requires pass, which can be before every job ends · dev ci watch --wait --pr {n}" +
           (f" · {kept_here}" if kept_here else ""))
        _refresh_prs(c)
        return 0
    return fail(f"gh pr merge --auto ran, but #{n} is {str(state).lower() if state else 'unknown'} with no auto-merge "
                f"on GitHub: nothing will merge it" if state else
                f"gh pr merge --auto ran, but GitHub could not be read back ({err}): dev pr view {n} says whether "
                f"it merged or waits")


REMOTE_SETTLE = 3  # seconds GitHub gets to delete the branch of a PR an auto-merge merged, before devkit looks again


def _remote_after_merge(c, head: str, settle: bool = False) -> str:
    """What happened to a merged PR's branch on origin, as origin shows it now: deleted only once it is gone (branch
    protection keeps a branch that gh was asked to delete). `settle`: GitHub deleted it itself after an auto-merge, a
    moment after the merge, so a branch still there is looked up once more after REMOTE_SETTLE seconds, and one that
    is still there then is not deleted yet."""
    def there():
        rc, out, _ = core.git(c.top, "ls-remote", "--heads", "origin", f"refs/heads/{head}", timeout=60)
        return None if rc != 0 else bool(out.strip())
    found = there()
    if found and settle:
        SLEEP(REMOTE_SETTLE)
        found = there()
        if found:
            return "remote branch not deleted yet (GitHub deletes it soon after the merge: dev branch prune lists it)"
    if found is None:
        return "remote branch not checked (origin could not be read: dev branch prune lists it)"
    if found:
        return "remote branch kept on GitHub (a branch protection rule can keep it: dev branch prune lists it)"
    return "remote branch deleted"


def _merged(c, a, p: dict, method: str, remote: str, lasting: bool = False, also: str = "") -> int:
    """The bookkeeping of a merged PR `p`: the local branch and its clean worktree (unless --keep-branch, or the branch
    is long-lived), the PR cache, and the open items linked to the branch. `remote`: what happened to the remote
    branch (with --keep-branch, what GitHub does to it anyway, or ''); with `lasting`, why the branch is long-lived
    and stays on both sides. `also`: a line said right after the merge's."""
    n = p["number"]
    tail, kept = [f"merged #{n} ({method}) into {p.get('baseRefName')}"], ""
    if lasting:
        tail.append(f"{p.get('headRefName')} kept: {remote}")
    elif not a.keep_branch:
        tail.append(remote)
        note, kept = _after_merge(c, p.get("headRefName"), p)
        tail.append(note)
    else:
        tail.append(remote)
    ok(" · ".join(x for x in tail if x))
    if also:
        info(also)
    if kept:
        ui.warn(kept)
    _refresh_prs(c)
    _close_merged_items(c, p.get("headRefName"), n)
    return 0


def _close_merged_items(c, head: str, n) -> list:
    """The work landed: the open items linked to the merged branch (`branch:<head>`) are done, with the PR and its
    merge commit in their changelog. A problem with the handoff repository only warns: the merge itself is done."""
    if not head or not c.pid:
        return []
    from . import work
    try:
        work.pull()
        if not work.linked_open(c.pid, [head]):
            return []
        pm, _ = gh_json(["pr", "view", str(n), "-R", c.slug, "--json", "mergeCommit"], c)
        sha = ((pm or {}).get("mergeCommit") or {}).get("oid") or ""
        closed = work.close_merged(c.pid, head, f"merged in PR #{n}" + (f" ({sha[:7]})" if sha else ""),
                                   a=work.actor(user=_me() or None))
    except Exception as e:  # the merge is done; the items wait for `dev task reconcile`
        ui.warn(f"work items of {head} not closed: {e} (dev task reconcile --apply closes them later)")
        return []
    if closed:
        ok(f"closed {len(closed)} work item(s) linked to {head}: " +
           ", ".join(f"{i['meta']['id']} “{i['meta']['title']}”" for i in closed))
    return closed


_MERGE_PR = re.compile(r"^Merge pull request #(\d+) from [^/\s]+/(\S+)")
_MERGE_BRANCH = re.compile(r"^Merge (?:branch '([^']+)'|remote-tracking branch '[^/']+/([^']+)')")


def merged_branch(subject: str):
    """The branch a merge commit's subject names and its PR number: GitHub's `Merge pull request #7 from
    owner/feat/x`, git's `Merge branch 'feat/x' [into …]` and `Merge remote-tracking branch 'origin/feat/x'`.
    -> (branch, PR number or None), or (None, None) for any other subject (a squash commit names no branch)."""
    s = (subject or "").strip()
    m = _MERGE_PR.match(s)
    if m:
        return m.group(2), int(m.group(1))
    m = _MERGE_BRANCH.match(s)
    return (m.group(1) or m.group(2), None) if m else (None, None)


FUTURE_SLACK = 600  # a commit dated more than ten minutes past this Mac's clock: its date is its author's word only


def merged_branches(top, rev: str) -> dict:
    """branch -> {"sha", "pr", "at"} for the merge commits made on `rev`'s own line (a range such as
    `v26.11.5..HEAD`, or a ref), the newest merge of each branch; `at`: its commit time, in seconds since the epoch.
    Only first-parent merges count: a merge inside a merged branch names whatever that branch's author wrote. A merge
    dated in the future is left out, so its date cannot outrun the link of a later item to the same branch name."""
    out = {}
    limit = time.time() + FUTURE_SLACK
    for ln in core.gitout(top, "log", "--merges", "--first-parent", "--format=%H%x09%ct%x09%s", rev,
                          timeout=60).splitlines():
        sha, _, rest = ln.partition("\t")
        at, _, subject = rest.partition("\t")
        branch, pr = merged_branch(subject)
        at = int(at) if at.isdigit() else 0
        if branch and branch not in out and at <= limit:
            out[branch] = {"sha": sha, "pr": pr, "at": at}
    return out


def github_merged_prs(c):
    """The merged pull requests of the repository on GitHub that came from the repository itself (a fork's branch can
    carry any name), newest 200: [{number, headRefName, headRefOid, mergeCommit, mergedAt, baseRefName}]. None off
    GitHub; [] when GitHub cannot be read, so nothing counts as merged there without its pull request."""
    if c is None or c.provider != "github":
        return None
    prs, _ = gh_json(["pr", "list", "-R", c.slug, "--state", "merged", "--limit", "200", "--json",
                      "number,mergedAt,mergeCommit,headRefName,headRefOid,isCrossRepository,baseRefName"], c)
    return [p for p in prs if isinstance(p, dict) and p.get("isCrossRepository") is False and
            (p.get("mergeCommit") or {}).get("oid")] if isinstance(prs, list) else []


def _with_pr(merged: dict, prs: list) -> dict:
    """On GitHub a merge commit counts only with the merged pull request that made it: the same merge commit and
    branch, from the repository itself; `at` becomes the PR's mergedAt, which GitHub sets, not the commit date."""
    from . import work
    by_sha = {(p.get("mergeCommit") or {}).get("oid"): p for p in prs}
    out = {}
    for b, m in merged.items():
        p = by_sha.get(m["sha"])
        if p and p.get("headRefName") == b:
            out[b] = {"sha": m["sha"], "pr": p.get("number"), "at": work.parse_iso(p.get("mergedAt") or "")}
    return out


def merged_without_merge_commit(top, ref: str, branches, since: str = None, prs=None) -> dict:
    """Which of `branches` reached `ref` without a merge commit that names them. On GitHub (`prs`: its merged pull
    requests, `github_merged_prs`) only by a merged PR of the branch whose merge commit is in `ref`: a squash or rebase
    merge. Elsewhere (`prs` None) also by a fast-forward: the branch's tip is in `ref` and not dated in the future.
    `since`: a tag; a merge already in it does not count. branch -> {"sha", "pr", "at"}, `at` being when it was merged
    (the PR) or committed (the tip), which `work.linked_open` compares with each item's link to the branch."""
    from . import work
    branches, out = list(branches or ()), {}
    by_head = {}
    for p in prs or []:
        sha = (p.get("mergeCommit") or {}).get("oid") or ""
        if sha and p.get("headRefName") in branches:
            by_head.setdefault(p["headRefName"], []).append((sha, p.get("number"),
                                                             work.parse_iso(p.get("mergedAt") or "")))
    limit = time.time() + FUTURE_SLACK
    for b in branches:
        found = sorted(by_head.get(b, []), key=lambda x: -x[2])  # the newest merge of the name first
        for name in (f"refs/heads/{b}", f"refs/remotes/origin/{b}") if prs is None else ():
            tip = _ref_sha(top, name)
            at = int(core.gitout(top, "log", "-1", "--format=%ct", tip) or 0) if tip else 0
            if tip and at <= limit:
                found.append((tip, None, at))
        for sha, pr, at in found:
            if _is_ancestor(top, sha, ref) and not (since and _is_ancestor(top, sha, since)):
                out[b] = {"sha": sha, "pr": pr, "at": at}
                break
    return out


def merges_into(top, ref: str, branches=(), since: str = None, c=None) -> dict:
    """The branches merged into `ref` (since the tag `since`): its first-parent merge commits, checked against their
    pull requests on GitHub, and `branches` merged without a merge commit. branch -> {"sha", "pr", "at"}."""
    c = c or ctx(top)
    prs = github_merged_prs(c)
    merged = merged_branches(top, f"{since}..{ref}" if since else ref)
    if prs is not None:
        merged = _with_pr(merged, prs)
    merged.update(merged_without_merge_commit(top, ref, [b for b in branches or () if b not in merged], since, prs))
    return merged


def merged_into_default(top, default: str, branches=()) -> dict:
    """The branches merged into the default branch as origin has it (the local branch when there is no origin):
    a merge that only exists on this Mac has not shipped. `branches`: those to look for also among merges without a
    merge commit (`merged_without_merge_commit`). branch -> {"sha", "pr", "at"}."""
    ref = f"origin/{default}" if _ref_sha(top, f"refs/remotes/origin/{default}") else default
    return merges_into(top, ref, branches)


def _merge_ref(m: dict) -> str:
    return f"PR #{m['pr']}" if m.get("pr") else m["sha"][:7]


def _merged_pr(c, p: dict):
    """The pull request just merged, as the merge test reads it ([{number, state, headRefName, headRefOid,
    isCrossRepository, mergeCommit}]), from GitHub after the merge; None when GitHub cannot say."""
    if not p or not p.get("number") or c.provider != "github":
        return None
    pm, _ = gh_json(["pr", "view", str(p["number"]), "-R", c.slug, "--json",
                     "number,headRefName,headRefOid,isCrossRepository,mergeCommit"], c)
    return [dict(pm, state="MERGED")] if isinstance(pm, dict) else None


def _after_merge(c, head: str, p: dict = None) -> tuple:
    """Local clean-up after a merge, when the merge test finds the branch merged (it says how): the branch's clean
    worktree goes with the local branch (gc.remove_worktree checks it again, under the free lock dev free holds: it
    stays while that lock is busy), or this checkout leaves the branch for an updated default branch and deletes it.
    A branch with work the default branch lacks stays, with the reason.
    -> (a note for the merge's success line, a warning of its own or ''): a worktree gc.remove_worktree kept holds
    work, so it is a warning, never part of the success line."""
    note = _after_merge_note(c, head, p)
    return ("", note[1]) if isinstance(note, tuple) else (note, "")


def _after_merge_note(c, head: str, p: dict = None):
    """_after_merge's clean-up: its note, or (False, the reason) when gc.remove_worktree kept the worktree."""
    _fetch(c)
    if not head or not _ref_sha(c.top, f"refs/heads/{head}"):
        return ""
    from . import branches
    base = _base_ref(c)
    prs = _merged_pr(c, p)
    m = branches.merge_test(c.top, head, base, prs=prs)
    if not m["merged"]:
        return f"local branch kept: {branches.merge_words(m, base)} (dev branch prune lists it)"
    wts = _worktree_branches(c.top)
    here = core.real(c.top)
    if head in wts and core.real(wts[head]) != here:
        if core.real(wts[head]) == core.real(c.main):
            return f"the main checkout has {head}: switch it to {c.default}, then dev branch prune --apply"
        from . import gc
        removed, msg = gc.remove_worktree_locked(c.main, wts[head], head,
                                                 merged={"base": base, "sha": m["sha"], "prs": prs})
        return msg if removed else (False, msg)
    if c.branch == head:
        if core.real(c.top) != core.real(c.main):
            return f"this worktree's branch is merged: dev wt rm {head} when you are done here"
        if _dirty(c.top, untracked=False):
            return "local branch kept: uncommitted changes here"
        if c.default in wts and core.real(wts[c.default]) != here:
            return f"local branch kept ({c.default} is checked out in another worktree)"
        rc, _, _ = core.git(c.top, "switch", "-q", c.default)
        if rc != 0:
            return "local branch kept"
        core.git(c.top, "merge", "--ff-only", "-q", f"origin/{c.default}")
    core.git(c.top, "branch", "-D", head)
    return (f"local branch deleted ({branches.merge_words(m, base)}) · {c.default} @ "
            f"{core.gitout(c.top, 'rev-parse', '--short', c.default)}")


def _pr_ready(c, a) -> int:
    sel = _sel(c, a)
    p, err = gh_json(["pr", "view", sel or "", "-R", c.slug, "--json",
                      "number,title,body,isDraft,url,headRefName,headRefOid"], c)
    if p is None:
        return fail(f"no PR for {sel}: {err}")
    conv = title_convention(c)
    v = pr_title_violation(c, p.get("title", ""), conv)
    if v:
        return refuse(v, f'dev gh pr edit {p["number"]} --title {_title_hint(conv)}')
    template, _ = pr_template(c.top, lang_of(a))
    missing = body_problems(p.get("body") or "", template)
    if missing:
        return refuse(f"PR #{p['number']}: {' and '.join(f'“{m}”' for m in missing)} still empty",
                      f"fill them: dev gh pr edit {p['number']} --body-file <file>")
    if not p.get("isDraft"):
        ok(f"#{p['number']} is already ready for review · {p['url']}")
        return 0
    if p.get("headRefName") and p.get("headRefName") == c.branch:  # ready starts the one CI run
        head = _ref_sha(c.top, "HEAD")
        if p.get("headRefOid") and head != p["headRefOid"]:
            return refuse(f"PR #{p['number']} is at {p['headRefOid'][:7]} and your HEAD at {head[:7]}: the one CI run "
                          "would check another tree", "dev push (or dev backup) first, then dev pr ready")
        if not _evidence_or_attest(c, getattr(a, "ci_passed", False), "pr ready"):
            return no_evidence(c, "pr ready")
    else:  # another branch's PR: the run checks its head, which needs evidence of its own (--ci-passed is for HEAD)
        oid, branch = p.get("headRefOid") or "", p.get("headRefName") or "its branch"
        fix = f"git switch {branch} (or its worktree), dev ci --run, then dev pr ready"
        if not oid or not _head(c.top, oid)[0]:
            return refuse(f"PR #{p['number']}'s head {oid[:7] or '?'} is not in this checkout, so no local CI "
                          f"evidence can be found for it", fix)
        if not evidence(c, rev=oid):
            return refuse(f"no local CI evidence for {oid[:7]}, the head of PR #{p['number']}", fix)
    done, _, err = gh_do(["pr", "ready", str(p["number"]), "-R", c.slug], c)
    if not done:
        return fail(f"gh pr ready failed: {err}")
    ok(f"#{p['number']} is ready for review · {p['url']} · its CI runs now: dev pr checks --watch")
    _refresh_prs(c)
    return 0


def draft_by_default() -> bool:
    """`delivery.draft_pr` (default false): `dev pr create` opens a draft unless --ready."""
    return (core.CFG.get("delivery") or {}).get("draft_pr", False) is True


def _text_arg(a):
    if getattr(a, "body_file", None):
        try:
            return sys.stdin.read() if a.body_file == "-" else Path(a.body_file).expanduser().read_text()
        except OSError:
            return None
    return a.message or ""


def _pr_comment(c, a) -> int:
    sel = _sel(c, a)
    text, removed = strip_attribution(_text_arg(a) or "")
    if not text.strip():
        return refuse("empty comment", 'dev pr comment [n] -m "…" (or --body-file)')
    done, out, err = gh_do(["pr", "comment", sel, "-R", c.slug, "--body", text], c)
    if not done:
        return fail(f"gh pr comment failed: {err}")
    ok(f"commented on {sel} · {out.strip().splitlines()[-1] if out.strip() else ''}".rstrip(" ·"))
    return 0


def _pr_review(c, a) -> int:
    sel = _sel(c, a)
    text, _ = strip_attribution(_text_arg(a) or "")
    if a.verdict in ("request-changes", "comment") and not text.strip():
        return refuse(f"--{a.verdict} needs a message", '-m "what must change and why"')
    args = ["pr", "review", sel, "-R", c.slug, f"--{a.verdict}"] + (["--body", text] if text.strip() else [])
    done, _, err = gh_do(args, c)
    if not done:
        return fail(f"gh pr review failed: {err}")
    ok(f"review on {sel}: {a.verdict.replace('-', ' ')}")
    return 0


def _pr_diff(c, a) -> int:
    sel = _sel(c, a)
    if a.patch:
        rc, out, err = GH(["pr", "diff", sel, "-R", c.slug, "--color", "never"], cwd=c.top, timeout=120)
        if rc != 0:
            return fail(f"gh pr diff failed: {_first_line(err)}")
        print(out)
        return 0
    p, err = gh_json(["pr", "view", sel, "-R", c.slug, "--json", "number,files,additions,deletions,changedFiles"], c)
    if p is None:
        return fail(f"no PR for {sel}: {err}")
    files = sorted(p.get("files") or [], key=lambda f: -((f.get("additions") or 0) + (f.get("deletions") or 0)))
    if a.json:
        return emit(files)
    if a.name_only:
        print("\n".join(f["path"] for f in files))
        return 0
    for f in files[:40]:
        print(f"  +{f.get('additions', 0):<5} −{f.get('deletions', 0):<5} {f['path']}")
    if len(files) > 40:
        info(f"… {len(files) - 40} more file(s)")
    print(f"#{p['number']}: {p.get('changedFiles', len(files))} file(s), +{p.get('additions', 0)} "
          f"−{p.get('deletions', 0)} · full diff: dev pr diff {p['number']} --patch")
    return 0


# --------------------------------------------------------------------------- dev run (listing and watching live in cistatus)


def cmd_run(a) -> int:
    c = ctx()
    if c is None:
        return _need_repo(c)
    if a.run_cmd == "ls":
        return _run_ls(c, a)
    r = need_github(c, "run " + a.run_cmd)
    if r is not None:
        return r
    return {"view": _run_view, "rerun": _run_rerun}[a.run_cmd](c, a)


def _run_ls(c, a) -> int:
    from . import cistatus
    branch = None if a.all_branches else (a.branch or c.branch or None)
    res = cistatus.runs_for(c.top, branch, limit=a.limit, detail=False)
    if a.json:
        return emit(res)
    if res.get("error"):
        return fail(f"CI runs unavailable: {res['error']}")
    if not res.get("runs"):
        print(f"no CI runs for {branch or 'this repository'}")
        return 0
    for r in res["runs"]:
        print(f"  {str(r.get('id')):>12}  {cistatus.describe(r)}" + (f"  {r.get('branch')}" if not branch else ""))
    if res.get("provider") == "github":
        info("failing logs: dev run view <id> --failed · live progress: dev ci status --watch")
    return 0


def _latest_run_id(c):
    from . import cistatus
    res = cistatus.runs_for(c.top, c.branch or None, limit=1, detail=False)
    runs = res.get("runs") or []
    return str(runs[0]["id"]) if runs else None


def _run_view(c, a) -> int:
    rid = a.id or _latest_run_id(c)
    if not rid:
        return refuse("no runs for this branch", "dev run ls --all-branches")
    r, err = gh_json(["run", "view", rid, "-R", c.slug, "--json", "databaseId,number,workflowName,headBranch,headSha,"
                      "event,status,conclusion,url,displayTitle,jobs"], c)
    if r is None:
        return fail(f"gh run view {rid} failed: {err}")
    if a.json:
        return emit(r)
    state = r.get("conclusion") or r.get("status")
    mark = ui.OK if state == "success" else ui.FAIL if state in ("failure", "timed_out", "cancelled",
                                                                  "startup_failure") else ui.INFO
    print(f"{mark} {r.get('workflowName')} #{r.get('number')} {state} · {r.get('headBranch')} "
          f"{(r.get('headSha') or '')[:7]} · {r.get('event')} · {r.get('url')}")
    if state == "startup_failure":  # GitHub could not start the run: no job ran, and there is no log to read
        from . import ciwatch
        print(f"  {ui.FAIL} GitHub could not start the run · class workflow_invalid")
        print("      " + ui.dim(f"next: {ciwatch.ACTIONS['workflow_invalid']}"))
    jobs = r.get("jobs") or []
    bad = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out", "cancelled", "startup_failure")]
    for j in bad:
        step = next((s.get("name") for s in j.get("steps") or [] if s.get("conclusion") == "failure"), "")
        print(f"  {ui.FAIL} {j.get('name')}" + (f" · failed at “{step}”" if step else ""))
    good = len([j for j in jobs if j.get("conclusion") == "success"])
    if good:
        info(f"{good} job(s) passed")
    if a.failed and bad:
        from . import ciwatch
        unstarted = []
        # a job that never ran has no log: its check run's annotation says why. A cancelled job (a fail-fast matrix
        # leg, a newer push's cancel-in-progress) was stopped by the run, not kept from starting
        for j in [j for j in bad if j.get("conclusion") != "cancelled"]:
            why = ciwatch.never_started(c.slug, j.get("databaseId"), GH, job=j)
            if why:
                unstarted.append(j)
                print(f"  {ui.FAIL} {ciwatch.never_started_line(j.get('name'), why)}")
                print("      " + ui.dim(f"class {why['class']}" + (f" ({why['subclass']})" if why["subclass"] else "")
                                       + f" · next: {why['action']}"))
        if not [j for j in bad if j not in unstarted and j.get("conclusion") != "cancelled"]:
            return 1  # every failed job never started: no log to read
        rc, log, err = GH(["run", "view", rid, "-R", c.slug, "--log-failed"], cwd=c.top, timeout=120)
        if rc != 0:
            return fail(f"failing log unavailable: {_first_line(err)}")
        by_job = {}
        for ln in log.splitlines():
            by_job.setdefault(ln.split("\t", 1)[0], []).append(ln)
        for name, lines in list(by_job.items())[:4]:
            print(ui.dim(f"  ── {name}"))
            for row in trim_log("\n".join(lines), a.lines):
                print("    " + row)
    elif bad:
        info(f"failing steps' logs: dev run view {rid} --failed")
    return 1 if bad or state == "startup_failure" else 0


def _handoff_log(pid: str, text: str) -> bool:
    """One line in the project's session log in the handoff repo (as `dev handoff --log` writes it)."""
    try:
        from . import work
        ac = work.actor()
        f = work.log_session(pid, f"{core.fmt_ts(time.time())} · {ac['user']}@{ac['host']} · {ac['agent']} · {text}")
        work._commit([f], f"session log: {pid} ({work.actor_str(ac)})")
        return True
    except Exception:  # the handoff repo is optional: never fail the rerun over it
        return False


def _run_rerun(c, a) -> int:
    reason = (a.flaky or "").strip()
    if len(reason) < 8:
        return refuse("re-running CI without a change repeats the failure and costs a full CI cycle",
                      f"read the log (dev run view {a.id} --failed), reproduce it locally (dev ci --run), fix, push once. "
                      f"Only a proven flaky test: dev run rerun {a.id} --flaky \"<test and evidence>\"")
    r, err = gh_json(["run", "view", a.id, "-R", c.slug, "--json", "workflowName,headBranch,conclusion,jobs,url"], c)
    if r is None:
        return fail(f"gh run view {a.id} failed: {err}")
    jobs = [j.get("name") for j in r.get("jobs") or [] if j.get("conclusion") in ("failure", "timed_out")]
    rec = {"ts": int(time.time()), "repo": c.pid, "run": a.id, "workflow": r.get("workflowName"),
           "branch": r.get("headBranch"), "jobs": jobs, "reason": reason, "user": os.environ.get("USER", "")}
    f = core.STATE / "flaky.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    logged = _handoff_log(c.pid, f"flaky CI: {r.get('workflowName')} run {a.id} ({', '.join(jobs) or 'failed jobs'}) "
                                 f"re-run — {reason}")
    args = ["run", "rerun", a.id, "-R", c.slug] + ([] if a.all_jobs else ["--failed"])
    done, _, err = gh_do(args, c)
    if not done:
        return fail(f"gh run rerun failed: {err}")
    ok(f"re-running {'all' if a.all_jobs else 'the failed'} jobs of run {a.id} · flaky test recorded "
       f"({'handoff session log' if logged else core.tilde(f)}) · progress: dev ci status --watch")
    return 0


# --------------------------------------------------------------------------- dev release

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def _plausible_calver(v: str) -> bool:
    m = _VERSION_RE.match(v)
    if not m:
        return False
    yy, mm = int(m.group(1)), int(m.group(2))
    return 20 <= yy <= (time.localtime().tm_year % 100) + 1 and 1 <= mm <= 12


def version_files(top) -> dict:
    """Literal versions the repository keeps in files: VERSION, package.json, pyproject.toml (a PEP 440 version such
    as 0.1.0a17 there too)."""
    from . import delivery
    out = {}
    root = Path(top)
    try:
        if (root / "VERSION").is_file():
            v = (root / "VERSION").read_text().strip().splitlines()[0].strip()
            if _VERSION_RE.match(v):
                out["VERSION"] = v.lstrip("v")
        pkg = core.read_json(root / "package.json", {}) or {}
        if isinstance(pkg, dict) and isinstance(pkg.get("version"), str) and _VERSION_RE.match(pkg["version"]):
            out["package.json"] = pkg["version"]
        if (root / "pyproject.toml").is_file():
            m = re.search(r'(?m)^version\s*=\s*["\']([^"\']+)["\']', (root / "pyproject.toml").read_text())
            if m and (_VERSION_RE.match(m.group(1)) or delivery._pep440(m.group(1))):
                out["pyproject.toml"] = m.group(1)
    except (OSError, IndexError):
        pass
    return {k: v for k, v in out.items() if v != "0.0.0"}


def _release_version_matches(filename: str, actual: str, requested: str) -> bool:
    """Python numeric metadata may omit zero padding; other files must match literally."""
    if actual == requested:
        return True
    if filename != "pyproject.toml" or not all(
            re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) for v in (actual, requested)):
        return False
    return tuple(p.lstrip("0") or "0" for p in actual.split(".")) == tuple(
        p.lstrip("0") or "0" for p in requested.split("."))


def delivery_policy(top) -> dict:
    """The project's recorded delivery policy (`dev delivery`), or {}."""
    try:
        from . import delivery
        return delivery.load(delivery.scope_for(top)) or {}
    except Exception:  # the handoff repository is optional
        return {}


def version_scheme(top):
    """-> (scheme 'calver'|'semver'|'pep440', latest version tag or None, next CalVer). The recorded policy wins;
    without one, version tags that use PEP 440's pre, post or dev releases (v0.1.0a16) make it pep440, as `dev
    delivery` reads them."""
    from . import delivery
    from .cli import calver
    cur, nxt = calver(top)
    every = core.gitout(top, "tag", "--list").split()
    tags = [t for t in every if _VERSION_RE.match(t)]
    other = [t for t in tags if not _plausible_calver(t)]
    key = lambda t: tuple(int(x) for x in _VERSION_RE.match(t).groups())  # noqa: E731
    recorded = delivery_policy(top).get("versioning")
    if recorded == "calver":
        return "calver", cur, nxt
    if recorded == "pep440" or (not recorded and delivery._scheme_from_tags(every)[0] == "pep440"):
        pep = [t for t in every if delivery.PEP440_RE.match(t) and delivery.PEP440_PARTS.match(t)]
        return "pep440", (max(pep, key=delivery.version_key) if pep else None), nxt
    files = version_files(top)
    if recorded == "semver" or other or any(not _plausible_calver(v) for v in files.values()):
        return "semver", (sorted(other or tags, key=key)[-1] if (other or tags) else None), nxt
    return "calver", cur, nxt


def changelog_section(top, version: str):
    for name in ("CHANGELOG.md", "CHANGES.md", "HISTORY.md"):
        f = Path(top) / name
        if not f.is_file():
            continue
        lines = f.read_text(errors="replace").split("\n")
        for i, ln in enumerate(lines):
            m = re.match(r"^(#{1,3})\s*\[?v?" + re.escape(version) + r"\]?(\s|$|\s*[-—(])", ln)
            if m:
                level = len(m.group(1))
                end = next((j for j in range(i + 1, len(lines))
                            if re.match(r"^#{1,%d}\s" % level, lines[j])), len(lines))
                text = "\n".join(lines[i + 1:end]).strip()
                return text or None
    return None


def _ci_runs(c, sha):
    """Release CI for commit `sha`, excluding verified Dependabot update automation; None when gh cannot list it.

    General CI status/watch still includes the updater. Pull request twins use this same release-only view, but
    must still supply their own successful repository workflow runs and jobs in `_passed_twin`."""
    runs, _ = gh_json(["run", "list", "-R", c.slug, "--commit", sha, "--json",
                       "databaseId,status,conclusion,workflowName,workflowDatabaseId,event"], c)
    return [r for r in runs if not _dependabot_update_run(c, r, sha)] if isinstance(runs, list) else None


def _dependabot_update_run(c, run, sha) -> bool:
    """Only authenticated run details can establish that this is GitHub's updater, not repository CI."""
    if not isinstance(run, dict) or run.get("event") != "dynamic":
        return False
    rid = run.get("databaseId")
    if type(rid) is not int or rid <= 0:
        return False
    # gh_json accepts JSON on a nonzero exit for PR checks. Here a failed API request is never evidence.
    rc, out, _ = GH(["api", f"repos/{c.slug}/actions/runs/{rid}"], cwd=c.top, timeout=60)
    if rc != 0:
        return False
    try:
        data = json.loads(out)
    except (ValueError, TypeError):
        return False
    if not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] != rid:
        return False
    actor, repo, head_repo = data.get("actor"), data.get("repository"), data.get("head_repository")
    return (data.get("event") == "dynamic" and data.get("path") == "dynamic/dependabot/dependabot-updates"
            and isinstance(actor, dict) and actor.get("login") == "dependabot[bot]"
            and isinstance(repo, dict) and repo.get("full_name") == c.slug
            and isinstance(head_repo, dict) and head_repo.get("full_name") == c.slug
            and data.get("head_sha") == sha)


def _run_jobs(c, run):
    """The jobs of one GitHub Actions run (`gh run view --json jobs`: name, status, conclusion), or None when gh
    cannot say."""
    rid = run.get("databaseId") if isinstance(run, dict) else None
    if not rid:
        return None
    data, _ = gh_json(["run", "view", str(rid), "-R", c.slug, "--json", "jobs"], c)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return jobs if isinstance(jobs, list) else None


def _ci_state(runs):
    """'passing' | 'failing' | 'pending' | 'none' | 'unknown', with the workflows that failed or are still running."""
    if runs is None:
        return "unknown", []
    if not runs:
        return "none", []
    bad = [r.get("workflowName") for r in runs if r.get("status") == "completed" and
           r.get("conclusion") not in ("success", "skipped", "neutral")]
    if bad:
        return "failing", bad
    running = [r.get("workflowName") for r in runs if r.get("status") != "completed"]
    if running:
        return "pending", running
    return "passing", []


def _commit_tree(c, sha) -> str:
    tree = core.gitout(c.top, "rev-parse", "--verify", "-q", f"{sha}^{{tree}}")
    if tree:
        return tree
    commit, _ = gh_json(["api", f"repos/{c.slug}/git/commits/{sha}"], c)
    return str(((commit or {}).get("tree") or {}).get("sha") or "") if isinstance(commit, dict) else ""


def _own_repo_run(c, run) -> bool:
    """Whether a run's head came from this repository, not a fork (`gh api repos/{slug}/actions/runs/{id}`: its
    head_repository is its repository). A fork's pull request run had no secrets, so a job that skips its
    secret-backed steps still reports success. False when gh cannot say."""
    rid = run.get("databaseId") if isinstance(run, dict) else None
    if not rid:
        return False
    data, _ = gh_json(["api", f"repos/{c.slug}/actions/runs/{rid}"], c)
    if not isinstance(data, dict):
        return False
    came, repo = data.get("head_repository"), data.get("repository")
    came_id = came.get("id") if isinstance(came, dict) else None
    return came_id is not None and came_id == (repo.get("id") if isinstance(repo, dict) else None)


def _passed_twin(c, head, head_runs):
    """A commit with the tree of `head` whose pull request CI vouches for every workflow still running on `head`, as
    (sha, PR number or None); else None. Main's run of a merge commit repeats what the PR run tested when the trees
    are the same. Candidates: the parents of `head` (a merge commit's second parent is the PR's head), then the heads
    of the pull requests GitHub links to `head` (a squash or rebase merge). Workflows are matched by their file
    (workflowDatabaseId), since two files can share one name. Each workflow still running on `head` needs a passed
    pull request run of the same file whose head came from this repository (a fork's run had no secrets), in which:

    - every job still running or queued on `head` succeeded, by name;
    - every job that did not succeed, skipped included, has already succeeded on `head`. GitHub lists some jobs only
      once they start (one that calls a reusable workflow, a dynamic matrix, one waiting on `needs:`), so a job that
      runs only on push (a publish gated by `if: github.event_name == 'push'`) holds the release until main shows it
      passed, even when main does not list it yet. A job of another name (`publish / build` for `publish`) does not
      stand in.

    A skipped or still running PR run does not count. A job that already failed on `head`, a run whose jobs or whose
    origin gh cannot read, or a running run without a workflow id keeps the wait."""
    tree = _commit_tree(c, head)
    if not tree:
        return None
    running, needed, passed_here = set(), set(), set()
    for run in head_runs or []:
        if run.get("status") == "completed":
            continue
        wf = run.get("workflowDatabaseId")
        jobs = _run_jobs(c, run)
        if not wf or not jobs:
            return None
        running.add(wf)
        for j in jobs:
            key = (wf, j.get("name"))
            if j.get("status") != "completed":
                needed.add(key)
            elif j.get("conclusion") == "success":
                passed_here.add(key)
            elif j.get("conclusion") not in ("skipped", "neutral"):
                return None

    def candidates():
        for parent in core.gitout(c.top, "rev-list", "--parents", "-n", "1", head).split()[1:]:
            yield parent, None
        prs, _ = gh_json(["api", f"repos/{c.slug}/commits/{head}/pulls"], c)
        for pr in prs if isinstance(prs, list) else []:
            sha = ((pr or {}).get("head") or {}).get("sha") if isinstance(pr, dict) else None
            if sha:
                yield sha, pr.get("number")

    def vouches(runs):
        """Whether the pull request runs among `runs` (a twin's) cover every workflow and job still open on `head`."""
        own = [r for r in runs if r.get("event") == "pull_request" and r.get("conclusion") == "success"
               and r.get("workflowDatabaseId") in running and _own_repo_run(c, r)]
        if {r.get("workflowDatabaseId") for r in own} != running:
            return False
        done, not_done = set(), set()
        for r in own:
            jobs = _run_jobs(c, r)
            if not jobs:
                return False
            for j in jobs:
                passed = j.get("status") == "completed" and j.get("conclusion") == "success"
                (done if passed else not_done).add((r.get("workflowDatabaseId"), j.get("name")))
        return needed <= done and not_done <= passed_here

    seen = {head}
    for sha, pr in candidates():
        if sha in seen:
            continue
        seen.add(sha)
        if _commit_tree(c, sha) != tree:
            continue
        runs = _ci_runs(c, sha)
        if _ci_state(runs)[0] == "passing" and vouches(runs):
            return sha, pr
    return None


RELEASE_CLAIM_MIN = 60  # minutes dev release holds release:<project> for its run


def cmd_release(a) -> int:
    word = getattr(a, "version_word", None)
    if word and a.version:
        return refuse(f"the version is given twice ({word} and --version {a.version}): give the version once",
                      f"dev release {word}")
    a.version = a.version or word
    c = ctx()
    if c is None:
        return _need_repo(c)
    held = _release_claim(c, a)
    if isinstance(held, int):
        return held
    try:
        return _release(a, c)
    finally:
        _give_back(held)


def _release_claim(c, a):
    """Hold release:<project> while this release runs (peers.claim, RELEASE_CLAIM_MIN minutes), so two sessions on
    this Mac never tag one project at once. The claim is the session's: devkit takes it for whoever of the session
    runs `dev release`, its tech lead or a crew member. While another session holds it, an agent's release is refused
    with the holder and the way to break a stale claim (peers.refusal: `dev session release <claim>`); its dry run and
    the developer's own terminal are only told who holds it. -> (sender, resource) to give back; None when there is
    nothing to give back (a dry run, a project devkit cannot name, the developer's own terminal, or a claim this
    session already held, which it keeps as it is); or the exit code 3 when another session holds it."""
    from . import identity, peers
    resource = f"release:{str(getattr(c, 'pid', '') or '').lower()}"
    if not peers.RESOURCE.match(resource):
        return None
    try:
        sp = identity.speaker(c.top)
        human = sp.how == "human"
        other = peers.holder(resource) if human else peers.holder(resource, me=sp.key())
        if other and not (human or a.dry_run):
            return refuse(peers.refusal(other), code=3)
        if other:
            ui.warn(f"{resource} is claimed by session {other['agent']}:{other['prefix'].lstrip('@')} "
                    f"({other.get('project') or '-'} · {other.get('branch') or '-'}): "
                    + ("releasing from your own terminal anyway" if human else "dev release refuses until it is free"))
            return None
        if human or a.dry_run or peers.holder(resource):
            return None  # nothing to take: the developer's terminal, a dry run, or a claim this session holds already
        sender = dict(sp.as_dict(), lane="main")
        peers.claim(sender, resource, "dev release runs", minutes=RELEASE_CLAIM_MIN, project=c.pid)
        return sender, resource
    except peers.PeerError as e:
        if e.code == 3:  # another session took it between the look and the claim
            return refuse(str(e), code=3)
        info(f"{resource} not claimed for this release: {e}")
    except Exception as e:  # the claim only records; its failure never stops a release
        info(f"{resource} not claimed for this release ({type(e).__name__}: {e})")
    return None


def _give_back(held):
    """Give the release claim back, whatever the release did; one that cannot be given back lapses when it expires."""
    if not held:
        return
    from . import peers
    sender, resource = held
    try:
        peers.release(sender, resource, why="dev release ended")
    except Exception as e:
        info(f"{resource} stays claimed until it expires ({type(e).__name__}: {e})")


def release_version_refusal(top, version: str, scheme: str, nxt: str):
    """Why `version` cannot be released -> (reason, fix or None), or None. dev release checks it on the default branch
    before it tags, and on a release branch before it writes the change fragments into that version's CHANGELOG
    section: a PEP 440 version where the repository uses PEP 440, else X.Y.Z, and a plausible YY.MM.PATCH under
    CalVer; and no tag of it yet, as the caller fetched the tags from origin: neither the tag dev release creates
    (delivery.release_tag: v<version>, or <version> where the project's tag format has no v) nor the other spelling,
    so a project that changed its format cannot release a shipped version twice. `scheme`, `nxt`: version_scheme's."""
    from . import delivery
    if scheme == "pep440":
        if not (delivery.PEP440_RE.match(version) and delivery.PEP440_PARTS.match(version)):
            return f"`{version}` is not a PEP 440 version ({delivery.PEP440_FORMAT}, for example 0.1.0a17)", None
    elif not _VERSION_RE.match(version):
        return f"`{version}` is not a version (YY.MM.PATCH or X.Y.Z)", None
    if scheme == "calver" and not _plausible_calver(version):
        return f"`{version}` is not CalVer YY.MM.PATCH (next: {nxt})", None
    ours = delivery.release_tag(top, version, delivery_policy(top))
    tag = next((t for t in (ours, version if ours != version else f"v{version}") if _ref_sha(top, f"refs/tags/{t}")),
               None)
    if tag:
        return f"tag {tag} already exists", (f"next version: {nxt}" if scheme == "calver" else None)
    return None


def _release(a, c) -> int:
    from . import changes
    if not c.has_origin:
        return refuse("no `origin` remote to release to")
    fetched, err = _fetch(c, "--tags")
    if not fetched:
        return fail("git fetch failed", err)
    flow = str(delivery_policy(c.top).get("release_flow") or "")
    tool = next((t for t in ("release-please", "semantic-release") if t in flow), None)
    if tool:
        return refuse(f"this project releases with {tool} (its delivery policy)",
                      f"merge the {tool} release PR; it tags and publishes (dev delivery shows the policy)")
    if c.branch != c.default:
        if changes.release_branch(c.branch) and changes.uses_fragments(c.top):  # fragments go into its CHANGELOG
            return changes.prepare_release(c, a)
        return refuse(f"releases are cut from `{c.default}` (you are on `{c.branch or 'a detached HEAD'}`)",
                      f"merge the release PR (dev pr merge), then: git switch {c.default} && dev rebase")
    n = _dirty(c.top, untracked=False)
    if n:
        return refuse(f"{n} uncommitted change(s): release from a clean tree")
    ahead, behind = _count(c.top, f"origin/{c.default}..HEAD"), _count(c.top, f"HEAD..origin/{c.default}")
    if ahead or behind:
        return refuse(f"`{c.default}` is {ahead} ahead and {behind} behind origin/{c.default}",
                      "release exactly what is on origin: dev rebase")
    scheme, current, nxt = version_scheme(c.top)
    version = (a.version or "").lstrip("v") or (nxt if scheme == "calver" else "")
    if not version:
        return refuse(f"this repository uses its own version scheme (latest {current or 'in its files'})",
                      "dev release --version X.Y.Z")
    bad = release_version_refusal(c.top, version, scheme, nxt)
    if bad:
        return refuse(*bad)
    from . import delivery
    tag = delivery.release_tag(c.top, version, delivery_policy(c.top))  # the tag the release workflow runs on
    wrong = {f: v for f, v in version_files(c.top).items() if not _release_version_matches(f, v, version)}
    if wrong:
        f, v = next(iter(wrong.items()))
        return refuse(f"{f} says {v}, not {version}",
                      "bump the version (and the CHANGELOG) on the release branch, merge it, then release")
    left = changes.release_refusal(c.top, version)  # change fragments that are not in the CHANGELOG yet
    if left:
        return refuse(*left)
    why = (getattr(a, "why", None) or "").strip()
    pending = release_open_items(c, current)
    listing = "".join(f"\n    {it['meta']['id']} “{it['meta']['title']}” · {b} ({_merge_ref(m)})" for it, b, m in pending)
    if pending and not why:
        return refuse(f"{len(pending)} open work item(s) linked to branches merged since "
                      f"{current or 'the first commit'}:{listing}",
                      "close the shipped ones (dev task done <id>, or dev task reconcile --apply), or release anyway: "
                      "dev release --why \"<reason>\"")
    ev = evidence(c, host_only=True) if a.dry_run else _evidence_or_attest(c, a.ci_passed, "release")
    if not ev and not a.dry_run:
        return no_evidence(c, "release")
    head = _ref_sha(c.top, "HEAD")
    head_runs = _ci_runs(c, head) if c.provider == "github" else None
    remote_ci, names = _ci_state(head_runs) if c.provider == "github" else ("unknown", [])
    if remote_ci == "failing":
        return refuse(f"CI failed on {head[:7]}: {', '.join(map(str, names))}",
                      "fix it on a branch first (dev run view --failed)")
    if remote_ci == "pending":
        twin = _passed_twin(c, head, head_runs)
        if not twin:
            return refuse(f"CI is still running on {head[:7]}", "dev ci status --watch, then release")
        sha, pr = twin
        info(f"CI still runs on {head[:7]} ({', '.join(sorted(set(map(str, names))))}), but its tree passed the pull "
             f"request run on {sha[:7]}" + (f" (PR #{pr})" if pr else "") + ": releasing without waiting")
        remote_ci = f"pending, its tree passed on {sha[:7]}"
    notes = None
    if a.notes_file:
        try:
            notes = Path(a.notes_file).expanduser().read_text()
        except OSError as e:
            return fail(f"cannot read {a.notes_file}: {e}")
    else:
        notes = changelog_section(c.top, version)
    if notes:
        notes = strip_attribution(notes)[0]
    sign = a.sign or core.gitout(c.top, "config", "--bool", "tag.gpgSign") == "true"
    steps = [f"tag {tag} at {head[:7]}" + (" (signed)" if sign else ""), f"push {tag} to origin"]
    if c.provider == "github":
        steps.append("gh release create " + tag + (" with the CHANGELOG section" if notes else " with generated notes"))
    override = f"released with {len(pending)} open work item(s) · why: {why}" if pending else ""
    if pending:
        print(f"  open work items of merged branches, released anyway ({why}):{listing}")
    if a.dry_run:
        ok(f"dry run: release {tag} ({scheme}) · local CI: {describe_evidence(ev)} · remote CI: {remote_ci}")
        for s in steps:
            print(f"  → {s}")
        for line in released_branches(c, current, apply=False):
            print(line)
        if notes:
            print(ui.dim("  notes: " + notes.splitlines()[0][:100]))
        return 0
    bad = delivery.tag_violation(delivery.scope_for(c.top), tag, c.top)  # the recorded policy's tag format
    if bad:
        return refuse(bad)
    rc, _, err = core.git(c.top, "tag", "-s" if sign else "-a", tag, "-m", f"Release {version}")
    if rc != 0:
        return fail(f"git tag {tag} failed", err)
    rc, _, err = core.git(c.top, "push", "origin", f"refs/tags/{tag}", timeout=300)
    if rc != 0:
        return fail(f"pushing {tag} failed (the tag exists locally: git tag -d {tag} to retry)", err)
    if pending:
        from . import audit
        audit.record("dev.release.open-items", tag, ", ".join(f"{it['meta']['id']} ({b})" for it, b, _ in pending),
                     why=why)
    if c.provider != "github":
        ok(f"tagged and pushed {tag} · release pages for {c.host} are not supported yet")
        if override:
            ok(override)
        for line in released_branches(c, current, apply=True):
            print(line)
        return 0
    args = ["release", "create", tag, "-R", c.slug, "--verify-tag", "--title", tag]
    args += ["--notes", notes] if notes else ["--generate-notes"]
    if a.draft:
        args.append("--draft")
    if a.prerelease:
        args.append("--prerelease")
    done, out, err = gh_do(args, c, timeout=180)
    if not done:
        return fail(f"{tag} is pushed, but gh release create failed: {err}",
                    f"dev gh release create {tag} --verify-tag --notes-file <notes>")
    url = (out.strip().splitlines() or [""])[-1]
    ok(f"released {tag} · {url} · verify the artefact: gh release download {tag} -R {c.slug} -D <scratch dir>, "
       f"install and smoke-test it")
    if override:
        ok(override)
    if a.draft:
        info("the branches this release merged stay until it is published: dev branch prune --apply then")
    else:
        for line in released_branches(c, current, apply=True):
            print(line)
    return 0


def released_branches(c, since, apply: bool) -> list:
    """The branches a release merged: merged into it by the merge test (dev branch prune's) and not into the previous
    release `since`. With `apply`, deleted (the remote branch, the local one and its clean worktree, audited as
    branch.pruned); either way -> the lines to print. Branches merged before stay for dev gc and dev branch prune."""
    from . import branches
    try:
        plan = branches.prune_plan(c.top, offline=not c.has_origin)
    except Exception as e:  # the release is out; the branches wait for dev branch prune
        return [f"  {ui.WARN} merged branches not deleted ({e}): dev branch prune --apply"]

    def shipped_now(r) -> bool:
        ref = f"refs/heads/{r['name']}" if r["where"] == "local" else f"refs/remotes/origin/{r['name']}"
        return not since or not branches.merge_test(c.top, r["name"], since, ref=ref, prs=plan.get("prs"))["merged"]

    kept = [f"  {ui.dim('kept ' + r['where'] + ' ' + r['name'] + ': ' + r['why'])}" for r in plan["branches"]
            if r["state"] == "merged" and r["action"] == "keep" and shipped_now(r)]
    if not apply:
        return [f"  → delete {r['where']} {r['name']} ({r['why']})" for r in plan["branches"]
                if r["action"] == "delete" and shipped_now(r)] + kept
    return [branches._prune_line(r, True) for r in branches.prune(plan, only=shipped_now)] + kept


def release_open_items(c, since) -> list:
    """The open work items linked to the branches merged since the tag `since` (every merge of HEAD without one):
    [(item, branch, {"sha", "pr", "at"})]. The merges are `merges_into`'s: the first-parent merge commits of
    `since..HEAD` (on GitHub only with their merged pull request), and the squash, rebase and (off GitHub) fast-forward
    merges of the linked branches."""
    if not c.pid:
        return []
    from . import work
    merged = merges_into(c.top, "HEAD", work.linked_branches(c.pid), since, c)
    if not merged:
        return []
    return [(it, b, merged[b]) for it, b in work.linked_open(c.pid, merged)]


# --------------------------------------------------------------------------- dev issue


def cmd_issue(a) -> int:
    c = ctx()
    if c is None:
        return _need_repo(c)
    r = need_github(c, "issue " + a.issue_cmd)
    if r is not None:
        return r
    if a.issue_cmd == "ls":
        args = ["issue", "list", "-R", c.slug, "--state", a.state, "--limit", str(a.limit), "--json",
                "number,title,labels,assignees,updatedAt,url"]
        if a.mine:
            args += ["--assignee", "@me"]
        for lb in a.label or []:
            args += ["--label", lb]
        items, err = gh_json(args, c)
        if items is None:
            return fail(f"gh issue list failed: {err}")
        if a.json:
            return emit(items)
        if not items:
            print(f"no {a.state} issues" + (" assigned to you" if a.mine else ""))
            return 0
        rows = [[f"#{i['number']}", i["title"], ",".join(x["name"] for x in i.get("labels") or []) or "-",
                 ",".join(x["login"] for x in i.get("assignees") or []) or "-", _age(i.get("updatedAt"))] for i in items]
        print(ui.table(rows, ["#", "TITLE", "LABELS", "ASSIGNEE", "AGE"], max_widths={1: 60, 2: 30}, indent=0))
        return 0
    if a.issue_cmd == "view":
        fields = "number,title,state,body,labels,assignees,author,updatedAt,url" + (",comments" if a.comments else "")
        i, err = gh_json(["issue", "view", str(a.number), "-R", c.slug, "--json", fields], c)
        if i is None:
            return fail(f"gh issue view failed: {err}")
        if a.json:
            return emit(i)
        labels = ",".join(x["name"] for x in i.get("labels") or [])
        print(f"#{i['number']} {i['title']} · {i['state'].lower()}" + (f" · {labels}" if labels else "") +
              f" · by {(i.get('author') or {}).get('login', '?')} · {i.get('url')}")
        body = re.sub(r"\n{3,}", "\n\n", re.sub(r"<!--.*?-->", "", i.get("body") or "", flags=re.S)).strip()
        lines = body.splitlines()
        for ln in lines[:40]:
            print("  " + ln)
        if len(lines) > 40:
            info(f"… {len(lines) - 40} more line(s) · dev issue view {i['number']} --json")
        for cm in (i.get("comments") or [])[-5:]:
            print(ui.dim(f"  ── {(cm.get('author') or {}).get('login', '?')}, {_age(cm.get('createdAt'))}"))
            for ln in (cm.get("body") or "").strip().splitlines()[:12]:
                print("    " + ln)
        return 0
    title = (a.title or "").strip()
    if not title:
        return refuse("an issue needs a title", 'dev issue create --title "…" --body "…"')
    if a.body_file:
        raw = _text_arg(a)
        if raw is None:
            return fail(f"cannot read {a.body_file}")
    else:
        raw = a.body or ""
    body, _ = strip_attribution(raw)
    args = ["issue", "create", "-R", c.slug, "--title", strip_attribution(title)[0], "--body", body]
    for lb in a.label or []:
        args += ["--label", lb]
    if a.assignee:
        args += ["--assignee", a.assignee]
    done, out, err = gh_do(args, c)
    if not done:
        return fail(f"gh issue create failed: {err}")
    url = (out.strip().splitlines() or [""])[-1]
    ok(f"issue #{url.rstrip('/').rsplit('/', 1)[-1]} · {url}")
    return 0


# --------------------------------------------------------------------------- dev git … · dev gh …

# `dev git` and `dev gh` run git and gh with devkit's own rules for the commands they know (push, commit, pr create,
# pr merge, release create, run rerun); anything else runs as typed.


def _strip_dashdash(args):
    return args[1:] if args[:1] == ["--"] else args


def _git_sub(args):
    i = 0
    while i < len(args):
        x = args[i]
        if x in ("-c", "-C", "--git-dir", "--work-tree", "--namespace") and i + 1 < len(args):
            i += 2
        elif x.startswith("-"):
            i += 1
        else:
            return x, args[i + 1:]
    return None, []


_PUSH_VALUES = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}  # git push options that take a value
# git push's long options (git 2.56, git-push(1)), each also as --no-<option>. git takes any unique prefix of one as
# the option itself (`--mirr` is --mirror), so the push rules read only options written in full.
_PUSH_LONG = ("all", "branches", "mirror", "tags", "follow-tags", "atomic", "dry-run", "porcelain", "receive-pack",
              "exec", "repo", "force", "force-with-lease", "force-if-includes", "delete", "prune", "quiet", "verbose",
              "set-upstream", "push-option", "signed", "thin", "progress", "recurse-submodules", "verify",
              "no-verify", "ipv4", "ipv6")


def _push_abbreviation(args):
    """The refusal for a long option of git push written as a prefix of one, naming the option git reads it as, or
    None. A value of an option that takes one (_PUSH_VALUES) and the words after `--` are not options."""
    full = set(_PUSH_LONG) | {"no-" + o for o in _PUSH_LONG}
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            break
        name = a[2:].split("=", 1)[0] if a.startswith("--") else ""
        if name and name not in full:
            hits = sorted(o for o in full if o.startswith(name))
            if hits:
                names = " or ".join(f"`--{o}`" for o in hits)
                return refuse(f"`--{name}` is an abbreviation git reads as {names}: the push rules read only options "
                              f"written in full", f"write {names} in full")
        i += 2 if a in _PUSH_VALUES else 1
    return None


def _short_flag(args, letter: str) -> bool:
    """A short git option, alone or in a cluster (`-d`, `-ud`), among the arguments."""
    return any(re.match(rf"^-[a-zA-Z]*{letter}[a-zA-Z]*$", x) and not x.startswith("--") for x in args)


def _default_target(c, dst: str):
    """The refusal for a push that changes or deletes the default branch (or another permanent one), or None."""
    dst = dst.replace("refs/heads/", "", 1)
    if dst == c.default or dst in gitrules.PERMANENT_BRANCHES:
        return refuse(f"`{dst}` is the default branch: changes go through a branch and a PR",
                      "dev push from your branch (only when the user explicitly asks: plain `git push`)")
    return None


def _tag_push(c, tag: str, sha: str, remote: str = "origin"):
    """A tag the push sends: the recorded delivery policy's tag format (delivery.tag_violation), then the embargoes,
    since a tag publishes the commits it points to. -> the refusal's exit code, or None."""
    from . import delivery
    bad = delivery.tag_violation(delivery.scope_for(c.top), tag, c.top)
    if bad:
        return refuse(bad)
    return _embargo_refusal(c, tag, sha, remote=remote) if sha else None


def _remote_tags(c, remote: str):
    """The tag names the remote has, or None when devkit cannot tell (then every local tag counts as sent)."""
    rc, out, _ = core.git(c.top, "ls-remote", "--tags", "--refs", remote, timeout=60)
    if rc != 0:
        return None
    return {ln.split("\trefs/tags/", 1)[1] for ln in out.splitlines() if "\trefs/tags/" in ln}


def _local_refs(c, kind: str) -> list:
    """[(name, commit sha)] of the local branches ("heads") or tags ("tags")."""
    out = core.gitout(c.top, "for-each-ref", "--format=%(refname:short) %(objectname) %(*objectname)",
                      f"refs/{kind}")
    refs = []
    for ln in out.splitlines():
        parts = ln.split()
        if len(parts) >= 2:
            refs.append((parts[0], parts[-1]))  # a tag object's commit when it peels, else the ref's own object
    return refs


def git_push_policy(args, cwd, ci_passed: bool = False):
    """`dev git push …`: the dev push rules for arbitrary push arguments, for every ref the push sends: no plain force
    push (`--mirror` is one), never the default branch (moved or deleted), the project's embargoes, local CI evidence
    for each branch it moves, and the recorded delivery policy's tag format for each tag. `--all` and `--branches` send
    every local branch that differs from the remote's copy; `--tags` and `--follow-tags` every local tag the remote does
    not have. A long option written as a prefix git expands (`--mirr`) and a refspec with a wildcard are refused. Exit
    code to refuse with, or None. `ci_passed`: the command's own --ci-passed, which stands for local CI evidence."""
    c = ctx(cwd)
    short = _push_abbreviation(args)
    if short is not None:
        return short
    if "--mirror" in args:
        return refuse("--mirror force-updates and deletes every ref on the remote: a plain force push",
                      "dev push --force-with-lease (on your own branch only)")
    force = any(x in ("--force", "-f") for x in args) or _short_flag(args, "f") or \
        any(x.startswith("+") for x in args if not x.startswith("-"))
    if force:
        return refuse("plain force-push is blocked", "dev push --force-with-lease (on your own branch only)")
    pos = shellparse.positionals(args, _PUSH_VALUES)
    remote, specs = (pos[0] if pos else "origin"), pos[1:]
    glob = next((s for s in specs if "*" in s), None)
    if glob is not None:
        return refuse(f"the refspec `{glob}` has a wildcard: it pushes every branch or tag it matches",
                      "push each branch or tag by its name")
    if c is None:
        return None
    if "--delete" in args or _short_flag(args, "d"):  # every name listed is deleted on the remote
        return next((r for r in (_default_target(c, s.lstrip("+").lstrip(":")) for s in specs) if r), None)
    every = any(x in ("--all", "--branches") for x in args)
    branches = _local_refs(c, "heads") if every else []
    if every and "--prune" in args and c.default not in {b for b, _ in branches}:
        return _default_target(c, c.default)  # the prune deletes the remote's branches that have no local twin
    if branches:
        embargoes = _push_embargoes(c, remote)  # read once for every branch
    for b, sha in branches:
        held = _embargo_refusal(c, b, sha, embargoes, remote)
        if held:
            return held
        if core.gitout(c.top, "rev-parse", "--verify", "-q", f"refs/remotes/{remote}/{b}") == sha:
            continue  # the remote has it already: the push does not move it
        r = _default_target(c, b)
        if r:
            return r
        if not (evidence(c, b) or ci_passed):
            return no_evidence(c, "push", rev=b)
    if "--tags" in args or "--follow-tags" in args:
        known = _remote_tags(c, remote)
        for tag, sha in _local_refs(c, "tags"):
            if known is None or tag not in known:
                r = _tag_push(c, tag, sha, remote)
                if r:
                    return r
    refspecs = specs or ([] if every or "--tags" in args else [c.branch] if c.branch else [])
    for spec in refspecs:
        src, _, dst = spec.lstrip("+").partition(":")
        if not src:  # ":branch" deletes
            r = _default_target(c, dst)
            if r:
                return r
            continue
        sha = core.gitout(c.top, "rev-parse", "--verify", "-q", f"{src}^{{commit}}")
        tag = (dst or src)[len("refs/tags/"):] if (dst or src).startswith("refs/tags/") else \
            src if not dst and _ref_sha(c.top, f"refs/tags/{src}") and not _ref_sha(c.top, f"refs/heads/{src}") else ""
        if tag:
            r = _tag_push(c, tag, sha, remote)
            if r:
                return r
            continue
        dst = (dst or (c.branch if src == "HEAD" else src)).replace("refs/heads/", "", 1)
        r = _default_target(c, dst)
        if r:
            return r
        held = _embargo_refusal(c, dst, sha, remote=remote) if sha else None
        if held:
            return held
        if not (evidence(c, src) or ci_passed):
            return no_evidence(c, "push", rev=src)
    return None


def git_commit_policy(args, cwd):
    """`dev git commit …`: Conventional Commit header, branch rules, attribution and the staged-secret scan."""
    c = ctx(cwd)
    msgs, i = [], 0
    while i < len(args):
        x = args[i]
        if x in ("-m", "--message") and i + 1 < len(args):
            msgs.append(args[i + 1])
            i += 2
            continue
        if x.startswith("--message="):
            msgs.append(x.split("=", 1)[1])
        elif x.startswith("-m") and len(x) > 2:
            msgs.append(x[2:])
        elif x in ("-F", "--file") and i + 1 < len(args):
            try:
                msgs.append(Path(cwd, args[i + 1]).read_text())
            except OSError:
                pass
            i += 2
            continue
        i += 1
    reuse = any(x.startswith(("--fixup", "--squash", "-C", "-c", "--reuse-message", "--reedit-message", "--no-edit"))
                for x in args)
    if c is not None:
        g = _branch_gate(c)
        if g:
            return g
    if msgs and not reuse:
        header = msgs[0].strip().split("\n")[0]
        v = commit_violation(c, header) if c is not None else message_violation(header)
        if v:
            return refuse(v)
    elif not msgs and not reuse and not ("--amend" in args) and not sys.stdin.isatty():
        return refuse("no message and no terminal for an editor", 'dev commit -m "type(scope): summary"')
    tracked = any(x in ("-a", "--all") or re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*", x) and not x.startswith("--")
                  for x in args)
    from . import gitrules
    why = gitrules.commit_problem(c.top if c is not None else cwd, "\n\n".join(msgs), all_tracked=tracked)
    return refuse(why) if why else None


_INTERACTIVE = {"rebase": ("-i", "--interactive"), "add": ("-i", "--interactive", "-p", "--patch", "-e", "--edit"),
                "commit": ("--interactive", "-p", "--patch"), "checkout": ("-p", "--patch"), "reset": ("-p", "--patch"),
                "restore": ("-p", "--patch"), "stash": ("-p", "--patch"), "clean": ("-i", "--interactive")}


def cmd_git(a) -> int:
    args = _strip_dashdash(list(a.args or []))
    cwd = a.git_dir or os.getcwd()
    if not args:
        return refuse("usage: dev git <git arguments> (options before the subcommand: dev git -- -c k=v …)")
    sub, rest = _git_sub(args)
    if sub == "stash" and (not rest or rest[0] in ("push", "save", "pop", "apply", "drop", "clear", "create",
                                                   "store") or rest[0].startswith("-")):
        return refuse("the stash is shared by every worktree of the repository",
                      "dev commit --wip saves your changes as a commit; dev commit --unwip restores them")
    if sub in _INTERACTIVE and any(x in _INTERACTIVE[sub] for x in rest) and not sys.stdin.isatty():
        return refuse(f"`git {sub} {' '.join(x for x in rest if x in _INTERACTIVE[sub])}` needs an interactive terminal")
    if sub == "push":
        ci_passed = "--ci-passed" in rest
        if ci_passed:
            rest = [x for x in rest if x != "--ci-passed"]
            args = [x for x in args if x != "--ci-passed"]
        r = git_push_policy(rest, cwd, ci_passed=ci_passed)
    elif sub == "commit":
        r = git_commit_policy(rest, cwd)
    else:
        r = None
    if r is not None:
        return r
    return EXEC(["git", *args], cwd=cwd)


def cmd_gh(a) -> int:
    args = _strip_dashdash(list(a.args or []))
    cwd = os.getcwd()
    if not args:
        return refuse("usage: dev gh <gh arguments>")
    ci_passed = "--ci-passed" in args
    args = [x for x in args if x != "--ci-passed"]
    c = ctx(cwd)
    head = args[:2]
    if args[:1] in (["pr"], ["issue"], ["release"]):  # what devkit publishes carries no AI attribution
        why = gitrules.attribution_problem(" ".join(args[1:]))
        if why:
            return refuse(why)
    if c is not None and c.provider == "github":
        if head == ["pr", "create"]:
            draft = "--draft" in args or "-d" in args
            if not (evidence(c) or ci_passed):
                why = draft_ci(c, c.branch, _ref_sha(c.top, "HEAD")) if draft else ""
                if not draft or why:
                    return no_evidence(c, "pr create", draft_ci=why)
            t = shellparse.opt_value(args[2:], ("--title", "-t"))
            v = pr_title_violation(c, t) if t else None
            if v:
                return refuse(v)
            body = shellparse.opt_value(args[2:], ("--body", "-b"))
            bf = shellparse.opt_value(args[2:], ("--body-file", "-F"))
            if bf and bf != "-":
                try:
                    body = Path(cwd, bf).read_text()
                except OSError:
                    body = None
            if body is not None and not draft:
                missing = body_problems(body, pr_template(c.top, lang_of())[0])
                if missing:
                    return refuse(f"PR body: {' and '.join(missing)} empty", "fill them, or open it with --draft")
            if "--fill" in args or "--fill-first" in args or "--fill-verbose" in args:
                info("gh fills the body from the commits; dev pr create uses the PR template instead")
        elif head == ["pr", "merge"]:
            if "--admin" in args:
                return refuse("--admin bypasses branch protection", "dev pr merge (checks and reviews first)")
            pos = shellparse.positionals(args[2:], {"-t", "--subject", "-b", "--body", "-F", "--body-file",
                                                "--match-head-commit", "-A", "--author-email", "-R", "--repo"})
            sel = pos[0] if pos else c.branch
            p, err = gh_json(["pr", "view", sel or "", "-R", c.slug, "--json", PR_FIELDS], c)
            if p is None:
                return fail(f"no PR for {sel}: {err}")
            why = merge_gate(c, p, auto="--auto" in args)
            if why:
                return refuse(f"not merging #{p['number']}: " + "; ".join(why))
            v = pr_title_violation(c, p.get("title", "")) if "--squash" in args or "-s" in args else None
            if v:
                return refuse(v)
        elif head == ["release", "create"]:
            if c.branch != c.default or _dirty(c.top, untracked=False):
                return refuse(f"release from a clean `{c.default}`", "dev release (checks, tag, notes)")
            if not (evidence(c) or ci_passed):
                return no_evidence(c, "release")
            pos = shellparse.positionals(args[2:], {"-t", "--title", "-n", "--notes", "-F", "--notes-file",
                                                    "--target", "-R", "--repo", "--discussion-category",
                                                    "--notes-start-tag"})
            if pos:
                from . import delivery
                bad = delivery.tag_violation(delivery.scope_for(c.top), pos[0], c.top)  # the tag gh would create
                if bad:
                    return refuse(bad)
    return EXEC(["gh", *args], cwd=cwd)


# --------------------------------------------------------------------------- registration

COMMAND_NAMES = ("branch", "commit", "rebase", "push", "pr", "run", "release", "issue", "git", "gh")


def _lang_arg(p):
    p.add_argument("--lang", help="language of the pull request text devkit writes (default: en-US)")


def register(add):
    """Add the git/GitHub commands. `add(name, fn, help)` returns an argparse subparser; handlers return exit codes."""
    p = add("branch", cmd_branch, "Branches: new (from an up-to-date origin/<default>) · rename · ls · clean · prune · "
                                  "embargo")
    sp = p.add_subparsers(dest="branch_cmd", metavar="new|rename|ls|clean|prune|embargo")
    sp.required = True
    q = sp.add_parser("new", help="create <type>/<topic> from an up-to-date origin/<default> and switch to it")
    q.add_argument("name", help="<type>/<topic>, e.g. feat/invoice-export")
    q.add_argument("--ticket", help="ticket key or issue number to put in front of the topic")
    q.add_argument("--base", help="start point (default origin/<default>)")
    q = sp.add_parser("rename", help="rename the current branch (harness names such as claude/…) before the first push")
    q.add_argument("name", help="<type>/<topic>")
    q.add_argument("--ticket")
    for name, h in (("ls", "local branches: upstream, ahead/behind, merged, PR, worktree"),
                    ("clean", "delete local branches that are merged or gone upstream (dry run without --apply)")):
        q = sp.add_parser(name, help=h)
        q.add_argument("--offline", action="store_true", help="no fetch and no GitHub lookups")
        q.add_argument("--json", action="store_true")
        if name == "clean":
            q.add_argument("--apply", action="store_true", help="delete them")
    q = sp.add_parser("prune", help="every local and remote branch with its state (merged and how, open PR, not "
                                    "merged, protected); --apply deletes the merged ones and their clean worktrees")
    q.add_argument("--apply", action="store_true", help="delete the merged branches nothing protects (the remote "
                                                         "branch, the local one and its clean worktree)")
    side = q.add_mutually_exclusive_group()
    side.add_argument("--remote", action="store_true", help="only the branches on origin")
    side.add_argument("--local", action="store_true", help="only the branches on this Mac (and their worktrees)")
    q.add_argument("--offline", action="store_true", help="no fetch and no GitHub lookups; remote branches stay")
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("embargo", help="keep a branch off the remote: a backup never pushes it (no branch: the list)")
    q.add_argument("branch", nargs="?", help="the branch (default with --lift: none; without a branch: list them)")
    q.add_argument("--why", help="why it stays off the remote (required to set one)")
    q.add_argument("--until", help="the step or date after which it may be public")
    q.add_argument("--lift", action="store_true", help="end the embargo of the branch")
    q.add_argument("--json", action="store_true")

    p = add("commit", cmd_commit, "Conventional Commit of the staged changes, -a (tracked) or the given paths; in a "
                                  "crew lane, only the staged files inside its scope (the others stay staged)")
    p.add_argument("-m", "--message", action="append", help="header `type(scope): summary`; more -m add paragraphs")
    p.add_argument("--why", help="first paragraph of the body: why the change is needed (the commit template)")
    p.add_argument("--cause", help="the root cause, as `Root cause: …` right after the why; required for fix and "
                                   "revert commits, at least 15 characters, never a placeholder such as tbd")  # devkit: allow-stub help
    p.add_argument("--body", action="append", help="a body paragraph (repeat for more): what changed (after --why), "
                                                   "or the reason without --why")
    p.add_argument("--verified", help="last paragraph of the body: how you verified it, as `Verified: …`")
    p.add_argument("--refs", action="append", help="trailer `Refs:`, an issue (#12), a URL or a ticket key (repeat for "
                                                   "more); default: the ticket of the task started on this branch")
    p.add_argument("--breaking", help="trailer `BREAKING CHANGE:`: what breaks and how to move to the new behavior")
    p.add_argument("-a", "--all", action="store_true", help="stage every tracked change first (in a crew lane, those "
                                                            "inside its scope)")
    p.add_argument("--amend", action="store_true", help="amend HEAD (keeps its message without -m)")
    p.add_argument("--wip", action="store_true", help="save everything as a WIP commit (instead of git stash)")
    p.add_argument("--unwip", action="store_true", help="undo the WIP commit at HEAD, keeping its changes")
    p.add_argument("paths", nargs="*", help="commit only these paths")

    p = add("rebase", cmd_rebase, "Fetch and rebase the current branch on origin/<default> (fast-forward on it)")
    p.add_argument("--base", help="rebase onto this ref instead of origin/<default>")
    p.add_argument("--continue", dest="cont", action="store_true")
    p.add_argument("--abort", action="store_true")
    p.add_argument("--skip", action="store_true")

    p = add("push", cmd_push, "Push the current branch once: naming, WIP, freshness, embargoes, local-CI evidence")
    p.epilog = "Local CI evidence: `dev ci --run` records it for a tree. " + HOST_RULE
    p.add_argument("--force-with-lease", action="store_true", help="after a rebase or amend, on your own branch")
    p.add_argument("--ci-passed", action="store_true", help="attest that the full local suite passed on this tree")
    p.add_argument("--allow-behind", action="store_true", help="first push although origin/<default> moved on")
    p.add_argument("--dry-run", action="store_true")

    p = add("pr", cmd_pr, "Pull requests (GitHub): create · view · ls · checks · merge · ready · comment · review · diff")
    sp = p.add_subparsers(dest="pr_cmd", metavar="create|view|ls|checks|merge|ready|comment|review|diff")
    sp.required = True
    q = sp.add_parser("create", help="open the PR of the pushed branch, body from the PR template")
    q.add_argument("--title", help="Conventional Commit title (default: the first commit, else the branch)")
    q.add_argument("--base", help="base branch (default: the repository default)")
    q.add_argument("--draft", action="store_true", help="open as a draft (empty sections allowed); the default "
                   "with delivery.draft_pr")
    q.add_argument("--ready", action="store_true", help="ready for review although delivery.draft_pr opens drafts")
    q.add_argument("--fill", action="store_true", help="fill from the commits and the template (the default)")
    q.add_argument("--body-file", help="your own body (devkit checks it); - reads stdin")
    q.add_argument("--edit", action="store_true", help="edit the pre-filled body in $EDITOR first")
    q.add_argument("--ci-passed", action="store_true", help="attest that the local suite passed on HEAD")
    q.add_argument("--dry-run", action="store_true", help="print the title and the pre-filled body")
    _lang_arg(q)
    q = sp.add_parser("view", help="one-line state of a PR")
    q.add_argument("number", nargs="?")
    q.add_argument("--body", action="store_true")
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("ls", help="your PRs and PRs waiting for your review")
    q.add_argument("--all", action="store_true", help="also the other open PRs")
    q.add_argument("--all-projects", action="store_true", help="across projects (registry cache + review search)")
    q.add_argument("--offline", action="store_true", help="with --all-projects: cache only")
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("checks", help="check summary and failing jobs with trimmed logs; --watch waits for the result")
    q.add_argument("number", nargs="?")
    q.add_argument("--watch", action="store_true", help="gh pr checks --watch; prints only the final result")
    q.add_argument("--fail-fast", action="store_true", help="with --watch: stop at the first failure")
    q.add_argument("--interval", type=int, default=30, help="with --watch: seconds between refreshes (default 30)")
    q.add_argument("--timeout", type=int, default=90, help="with --watch: minutes (default 90)")
    q.add_argument("--lines", type=int, default=25, help="log lines per failing job")
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("merge", help="merge with the repository's method when checks pass and reviews allow")
    q.add_argument("number", nargs="?")
    q.add_argument("--squash", dest="method", action="store_const", const="squash")
    q.add_argument("--merge", dest="method", action="store_const", const="merge")
    q.add_argument("--rebase", dest="method", action="store_const", const="rebase")
    q.add_argument("--auto", action="store_true",
                   help="let GitHub merge once the checks and reviews the base branch requires pass, which can be "
                        "before every job ends; refused while checks run that nothing on GitHub waits for")
    q.add_argument("--on-local-evidence", action="store_true",
                   help="merge past the checks GitHub never started for an account limit (billing, spending limit), "
                        "on the evidence of a passed local dev ci --run for the PR's head tree, when the head "
                        "contains its base as origin has it now (a push to an unprotected base between that check "
                        "and the merge still lands unchecked: --match-head-commit pins only the head); needs --why, "
                        "which the audit trail records; refused when a check ran and failed")
    q.add_argument("--why", help="why the PR merges on local CI evidence, which the audit trail records (with "
                                 "--on-local-evidence)")
    q.add_argument("--keep-branch", action="store_true",
                   help="keep the branch after the merge; a repository that deletes merged branches "
                        "(delete_branch_on_merge) still deletes the remote one, so only the local branch stays")
    q.add_argument("--dry-run", action="store_true")
    q = sp.add_parser("ready", help="mark a draft ready for review: the one CI run (title, body and local CI checked)")
    q.add_argument("number", nargs="?")
    q.add_argument("--ci-passed", action="store_true", help="attest that the local suite passed on HEAD")
    _lang_arg(q)
    for name in ("comment", "review"):
        q = sp.add_parser(name, help="comment on a PR" if name == "comment" else "approve, request changes or comment")
        q.add_argument("number", nargs="?")
        q.add_argument("-m", "--message", help="text")
        q.add_argument("--body-file")
        if name == "review":
            g = q.add_mutually_exclusive_group(required=True)
            g.add_argument("--approve", dest="verdict", action="store_const", const="approve")
            g.add_argument("--request-changes", dest="verdict", action="store_const", const="request-changes")
            g.add_argument("--comment", dest="verdict", action="store_const", const="comment")
    q = sp.add_parser("diff", help="files changed with +/− (default) or the full patch")
    q.add_argument("number", nargs="?")
    q.add_argument("--stat", action="store_true", help="per-file +/− (the default)")
    q.add_argument("--patch", action="store_true")
    q.add_argument("--name-only", action="store_true")
    q.add_argument("--json", action="store_true")

    p = add("run", cmd_run, "CI runs: ls (any host) · view [id] --failed · rerun <id> --flaky \"reason\"")
    sp = p.add_subparsers(dest="run_cmd", metavar="ls|view|rerun")
    sp.required = True
    q = sp.add_parser("ls", help="recent runs of this branch (live progress: dev ci status --watch)")
    q.add_argument("--branch")
    q.add_argument("--all-branches", action="store_true")
    q.add_argument("--limit", type=int, default=8)
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("view", help="a run's failing jobs; --failed adds the trimmed failing-step logs")
    q.add_argument("id", nargs="?")
    q.add_argument("--failed", action="store_true")
    q.add_argument("--lines", type=int, default=30)
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("rerun", help="re-run failed jobs of a run, only for a proven flaky test (recorded)")
    q.add_argument("id")
    q.add_argument("--flaky", metavar="REASON", help="the flaky test and the evidence (required)")
    q.add_argument("--all-jobs", action="store_true")

    p = add("release", cmd_release, "Tag and publish a release from a verified default branch (CalVer by default)")
    p.add_argument("version_word", nargs="?", metavar="VERSION", help="the version, as --version takes it")
    p.add_argument("--version", help="YY.MM.PATCH (default: the next CalVer) or X.Y.Z for other schemes")
    p.add_argument("--notes-file", help="release notes (default: the CHANGELOG section, else generated)")
    p.add_argument("--ci-passed", action="store_true", help="attest that the local suite passed on HEAD")
    p.add_argument("--sign", action="store_true", help="signed tag (default: git config tag.gpgSign)")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--prerelease", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--why", metavar="REASON", help="release although work items of the merged branches are still "
                                                   "open (recorded in the audit and the output)")

    p = add("issue", cmd_issue, "Issues (GitHub): ls · view · create")
    sp = p.add_subparsers(dest="issue_cmd", metavar="ls|view|create")
    sp.required = True
    q = sp.add_parser("ls")
    q.add_argument("--mine", action="store_true", help="assigned to you")
    q.add_argument("--label", action="append")
    q.add_argument("--state", default="open", choices=["open", "closed", "all"])
    q.add_argument("--limit", type=int, default=20)
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("view")
    q.add_argument("number")
    q.add_argument("--comments", action="store_true")
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("create")
    q.add_argument("--title", required=True)
    q.add_argument("--body")
    q.add_argument("--body-file")
    q.add_argument("--label", action="append")
    q.add_argument("--assignee")
    q.set_defaults(message=None)

    p = add("git", cmd_git, "git with devkit's policy checks (push and commit get the dev push/commit rules)")
    p.add_argument("-C", dest="git_dir", metavar="DIR", help="run in DIR")
    p.add_argument("args", nargs=argparse.REMAINDER, help="git arguments")
    p = add("gh", cmd_gh, "gh with devkit's policy checks (pr create/merge and release create are gated)")
    p.add_argument("args", nargs=argparse.REMAINDER, help="gh arguments")
    return list(COMMAND_NAMES)
