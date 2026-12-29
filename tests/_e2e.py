# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Helpers of the installer's end-to-end tests (tests/test_installer_e2e.py). Standard library only, Python 3.9.

- Terminal: a pseudo-terminal (Python's pty module) that a program runs in as its controlling terminal, as in
  Terminal, Ghostty or iTerm2. The test reads the screen and types keys when a text appears, as a person does.
- Parents: the parent processes devkit sees (tests/_e2e_hook.py), as each kind of terminal starts the shell.
- build_origin: a repository made from this working tree's devkit, with two annotated release tags (an older one
  and this VERSION), a branch with a commit after the newest release, and a bin/dev that loads tests/_e2e_hook.py.
- sandboxed: a command under macOS's sandbox-exec, with test_fresh_install's profile: no Homebrew, agents,
  launchctl, open, osascript or security from this Mac, no writes to the real home folder, no network.
"""
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_fresh_install import GIT_ENV, SANDBOX, SKIP, sandbox_profile  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HOOK = Path(__file__).resolve().parent / "_e2e_hook.py"
VERSION = (ROOT / "VERSION").read_text().strip()


def older(version: str) -> str:
    """A release older than `version` (YY.MM.PATCH): the patch before it, or the last month's first release."""
    yy, mm, patch = (int(x) for x in version.split("."))
    if patch:
        return f"{yy}.{mm}.{patch - 1}"
    return f"{yy}.{mm - 1}.0" if mm > 1 else f"{yy - 1}.12.0"


OLD = older(VERSION)


def git(cwd, *args) -> str:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, env=GIT_ENV)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


ENTRY_HOOK = (
    'if os.environ.get("DEVKIT_E2E_HOOK"):  # the installer\'s end-to-end tests: tests/_e2e_hook.py\n'
    '    _e2e = {"__name__": "_e2e_hook"}\n'
    '    with open(os.environ["DEVKIT_E2E_HOOK"]) as _f:\n'
    '        exec(compile(_f.read(), os.environ["DEVKIT_E2E_HOOK"], "exec"), _e2e)\n'
    '    _e2e["apply"]()\n')


def build_origin(root: Path) -> Path:
    """The fixture's upstream at root/origin: vOLD, then vVERSION on main, then branch `next` one commit after it."""
    src = root / "origin"
    shutil.copytree(str(ROOT), str(src), ignore=SKIP, symlinks=True)
    entry = src / "bin" / "dev"
    code = entry.read_text()
    anchor = "from devkit.cli import main"
    assert code.count(anchor) == 1, "bin/dev changed: the end-to-end hook has no place to go"
    entry.write_text(code.replace(anchor, ENTRY_HOOK + anchor))
    git(src, "init", "-q", "-b", "main")
    for version in (OLD, VERSION):
        (src / "VERSION").write_text(version + "\n")
        git(src, "add", "-A")
        git(src, "commit", "-q", "-m", version)
        git(src, "tag", "-a", "v" + version, "-m", "v" + version)
    git(src, "checkout", "-q", "-b", "next")
    (src / "NEXT.md").write_text("work after the newest release\n")
    git(src, "add", "-A")
    git(src, "commit", "-q", "-m", "after the release")
    git(src, "checkout", "-q", "main")
    return src


def sandboxed(profile_dir: Path, *argv) -> list:
    """argv under sandbox-exec; the Python that runs these tests may start."""
    real_home = os.path.realpath(os.path.expanduser("~"))
    py = [sys.executable, os.path.realpath(sys.executable), os.path.realpath(sys.base_prefix)]
    profile = Path(profile_dir) / "sandbox.sb"
    profile.write_text(sandbox_profile(real_home, py))
    return [SANDBOX, "-f", str(profile), *map(str, argv)]


def sandbox_available() -> bool:
    return sys.platform == "darwin" and os.access(SANDBOX, os.X_OK)


# --------------------------------------------------------------------------- the parents each terminal gives a shell

def _entry(pid, line, argv=None, exe=None):
    return [pid, line, argv, exe]


ZSH = _entry(990001, "-zsh", ["-zsh"], "/bin/zsh")
GHOSTTY_APP = "/Applications/Ghostty.app/Contents/MacOS/ghostty"
ITERM_APP = "/Applications/iTerm.app/Contents/MacOS/iTerm2"
LOGIN = "/usr/bin/login"
TERMINAL_APP = "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"


class Parents:
    """Parent chains, nearest first. login runs as root: the kernel keeps its arguments from every other user (argv
    null) and gives only its executable, as on a real Mac (proc_args None, exe_path '/usr/bin/login')."""
    GHOSTTY = [ZSH, _entry(990002, "/usr/bin/login -flp ada /bin/bash --noprofile --norc -c exec -l /bin/zsh",
                           exe=LOGIN),
               _entry(990003, GHOSTTY_APP, [GHOSTTY_APP], GHOSTTY_APP)]
    ITERM2 = [ZSH, _entry(990002, "/usr/bin/login -fpl ada /Applications/iTerm.app/Contents/MacOS/ShellLauncher "
                                  "--launch_shell", exe=LOGIN),
              _entry(990003, ITERM_APP, [ITERM_APP], ITERM_APP)]
    TERMINAL = [ZSH, _entry(990002, "login -pf ada", exe=LOGIN), _entry(990003, TERMINAL_APP, [TERMINAL_APP], TERMINAL_APP)]
    # Claude Code started in a Ghostty tab: an agent among the parents, so nobody answers
    AGENT_IN_GHOSTTY = [_entry(990010, "claude", ["claude"], "/Users/ada/.local/share/claude/versions/2.1.0/claude"),
                        *GHOSTTY]
    # a program outside the system volume that the kernel does not confirm: it may be an agent, and counts as one
    UNCONFIRMED = [ZSH, _entry(990004, "/Users/ada/.local/bin/helper --serve"),
                   _entry(990003, GHOSTTY_APP, [GHOSTTY_APP], GHOSTTY_APP)]

    @staticmethod
    def env(chain) -> dict:
        return {"DEVKIT_E2E_HOOK": str(HOOK), "DEVKIT_E2E_PARENTS": json.dumps(chain)}


# --------------------------------------------------------------------------- the terminal

ESCAPES = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>78DEHMc]")
KEY = {"enter": b"\r", "ctrl-c": b"\x03", "esc": b"\x1b", "down": b"\x1b[B", "up": b"\x1b[A", "q": b"q"}


def _take_terminal():
    """In the child, after setsid: the pseudo-terminal on stdout becomes its controlling terminal (/dev/tty)."""
    import fcntl
    import termios
    fcntl.ioctl(1, termios.TIOCSCTTY, 0)


class Terminal:
    """One program in a pseudo-terminal of its own (100 x 40). `script` (bytes): stdin is a pipe that carries it, as
    `curl … | bash` runs; else stdin is the terminal too."""

    def __init__(self, argv, env, cwd, script=None, cols=100, rows=40):
        import fcntl
        import pty
        import struct
        import termios
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.proc = subprocess.Popen([str(a) for a in argv], stdin=subprocess.PIPE if script is not None else slave,
                                     stdout=slave, stderr=slave, env=env, cwd=str(cwd), start_new_session=True,
                                     preexec_fn=_take_terminal)
        os.close(slave)
        if script is not None:
            self.proc.stdin.write(script)
            self.proc.stdin.close()
        self.raw, self.seen, self.closed = b"", 0, False

    @property
    def screen(self) -> str:
        """Everything the program wrote, without colors and cursor movement."""
        return ESCAPES.sub("", self.raw.decode("utf-8", "replace").replace("\r\n", "\n"))

    def _read(self, wait=0.2) -> bool:
        if self.closed:
            return False
        if not select.select([self.master], [], [], wait)[0]:
            return True
        try:
            chunk = os.read(self.master, 65536)
        except OSError:  # every process that had the terminal has exited
            chunk = b""
        if not chunk:
            self.closed = True
            return False
        self.raw += chunk
        return True

    def expect(self, *texts, timeout=60.0) -> str:
        """Wait until the screen shows one of `texts` after the last one found; returns it. AssertionError with the
        screen when the program ends first or the time runs out."""
        deadline = time.monotonic() + timeout
        while True:
            screen = self.screen
            hits = [(screen.find(t, self.seen), t) for t in texts if screen.find(t, self.seen) >= 0]
            if hits:
                at, text = min(hits)
                self.seen = at + len(text)
                return text
            if time.monotonic() > deadline:
                raise AssertionError(f"the screen never showed {texts!r} within {timeout:.0f} s:\n{screen[-4000:]}")
            if not self._read() and self.proc.poll() is not None:
                raise AssertionError(f"the program ended (exit {self.proc.returncode}) before the screen showed "
                                     f"{texts!r}:\n{screen[-4000:]}")

    def reading(self, timeout=30.0):
        """Wait until the program waits for a line: install.sh reads each answer with `head -n 1` in the background.
        A key typed before that reader starts can be lost, as it would be for a person who types faster than the
        prompt appears; a person reads the prompt first."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            r = subprocess.run(["/usr/bin/pgrep", "-g", str(self.proc.pid), "-x", "head"], capture_output=True)
            if r.returncode == 0:
                return
            self._read(0.05)
        raise AssertionError(f"the program never waited for an answer:\n{self.screen[-2000:]}")

    def type(self, *keys):
        """Type keys: names of KEY, or bytes, or text."""
        for k in keys:
            os.write(self.master, KEY.get(k, k) if isinstance(k, str) else k)
            time.sleep(0.05)  # one key per read, as a person types; the TUI reads keys one at a time

    def wait(self, timeout=60.0) -> int:
        """Read until the program and its children close the terminal; its exit code."""
        deadline = time.monotonic() + timeout
        while self._read() and time.monotonic() < deadline:
            pass
        try:
            return self.proc.wait(max(1.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            self.stop()
            raise AssertionError(f"still running after {timeout:.0f} s:\n{self.screen[-4000:]}")

    def stop(self):
        """Kill the program's whole session (a child waiting for input too)."""
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            pass

    def close(self):
        if self.proc.poll() is None:
            self.stop()
        try:
            os.close(self.master)
        except OSError:
            pass



class Orphan(Terminal):
    """A program in a pseudo-terminal whose only parent is launchd, as a person's login shell: an older release has
    no end-to-end hook, so its devkit reads this Mac's real parents, and the test run (an agent's, maybe) must not be
    one of them. Two forks: the first child exits at once, so the second is handed to launchd; it starts a session
    of its own on the terminal and runs `argv` under /bin/sh, which writes the exit code to a file."""

    def __init__(self, argv, env, cwd, cols=100, rows=40):
        import fcntl
        import pty
        import struct
        import termios
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        name = os.ttyname(slave)
        self.rcfile = Path(env["TMPDIR"]) / f"rc-{time.monotonic_ns()}"
        line = " ".join(_quote(a) for a in argv) + f"; echo $? > {_quote(self.rcfile)}"
        pid = os.fork()
        if pid == 0:
            try:
                if os.fork():
                    os._exit(0)
                os.setsid()
                fd = os.open(name, os.O_RDWR)  # a session leader's first terminal is its controlling terminal
                fcntl.ioctl(fd, termios.TIOCSCTTY, 0)
                for i in (0, 1, 2):
                    os.dup2(fd, i)
                os.chdir(str(cwd))
                os.execve("/bin/sh", ["/bin/sh", "-c", line], env)
            finally:
                os._exit(99)
        os.waitpid(pid, 0)
        os.close(slave)
        self.raw, self.seen, self.closed, self.proc = b"", 0, False, None

    def wait(self, timeout=60.0) -> int:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._read(0.3)
            if self.rcfile.exists() and self.rcfile.read_text().strip():
                while self._read(0.2):
                    if self.closed:
                        break
                    if not select.select([self.master], [], [], 0)[0]:
                        break
                return int(self.rcfile.read_text().strip())
        raise AssertionError(f"still running after {timeout:.0f} s:\n{self.screen[-4000:]}")

    def expect(self, *texts, timeout=60.0) -> str:
        deadline = time.monotonic() + timeout
        while True:
            screen = self.screen
            hits = [(screen.find(t, self.seen), t) for t in texts if screen.find(t, self.seen) >= 0]
            if hits:
                at, text = min(hits)
                self.seen = at + len(text)
                return text
            if time.monotonic() > deadline or (self.rcfile.exists() and not self._read(0.3)):
                raise AssertionError(f"the screen never showed {texts!r}:\n{screen[-4000:]}")
            self._read()

    def stop(self):
        pass  # the program ends with its terminal: close() hangs it up

    def close(self):
        try:
            os.close(self.master)
        except OSError:
            pass


def _quote(s) -> str:
    return "'" + str(s).replace("'", "'\\''") + "'"


# --------------------------------------------------------------------------- a Mac for the installer

# GitHub CLI: signed in when STUB_GH_SIGNED_IN exists; `gh auth login` signs in, or with STUB_GH_LOGIN=fail-once
# fails the first time with an error line, with STUB_GH_LOGIN=fail every time. Its user answers as gh does with --jq (the login) or without (JSON).
GH = """#!/bin/sh
echo "gh $*" >> "$STUB_LOG"
case "$1 $2 $3" in
  "auth login --help") echo "  -c, --clipboard   Copy one-time OAuth device code to clipboard"; exit 0 ;;
esac
case "$1 $2" in
  "--version ") echo "gh version 2.80.0 (2026-10-01)"; exit 0 ;;
  "auth status") [ -f "$STUB_GH_SIGNED_IN" ]; exit $? ;;
  "auth login")
    echo "! First copy your one-time code: 4F2A-9C1D" >&2
    if [ "${STUB_GH_LOGIN:-}" = fail ]; then echo "error: authorization denied" >&2; exit 1; fi
    if [ "${STUB_GH_LOGIN:-}" = fail-once ] && [ ! -f "$STUB_GH_SIGNED_IN.tried" ]; then
      touch "$STUB_GH_SIGNED_IN.tried"; echo "error: device code expired" >&2; exit 1
    fi
    touch "$STUB_GH_SIGNED_IN"; exit 0 ;;
esac
[ -f "$STUB_GH_SIGNED_IN" ] || { echo "gh: not signed in" >&2; exit 4; }
case "$1 $2" in
  "auth token") echo gho_e2e_test ;;
  "auth setup-git") exit 0 ;;
  "config get") echo "" ;;
  "repo view") [ -d "$STUB_GITHUB/$3.git" ] || { echo "GraphQL: Could not resolve to a Repository" >&2; exit 1; }
               echo '{"name":"'"${3#*/}"'","visibility":"PRIVATE"}' ;;
  "repo create") git init -q --bare -b main "$STUB_GITHUB/$3.git" ;;
  "repo clone") git clone -q "file://$STUB_GITHUB/$3.git" "$4" ;;
  "api user") case "$*" in *"--jq .login"*) echo ada ;;
                *) echo '{"login":"ada","id":1,"name":"Ada","email":"ada@example.com"}' ;; esac ;;
  *) echo "gh: the end-to-end stand-in has no answer for: $*" >&2; exit 1 ;;
esac
"""
# Claude Code, signed in, with a plugin and MCP registry of its own in $STUB_CLAUDE_STATE (JSON): marketplaces,
# installed plugins (devkit's is copied from its marketplace folder into ~/.claude/plugins/cache, as Claude Code does)
# and MCP servers. Everything else it is asked answers 0.
CLAUDE = r"""#!PYTHON -I
import json, os, shutil, sys
from pathlib import Path
a = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("claude " + " ".join(a) + "\n")
state = Path(os.environ["STUB_CLAUDE_STATE"])
st = json.loads(state.read_text()) if state.exists() else {"marketplaces": {}, "plugins": [], "mcp": {}}
save = lambda: state.write_text(json.dumps(st))
home = Path(os.environ["HOME"])
if a[:1] == ["--version"]:
    print("2.1.0 (Claude Code)")
elif a[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max",
                      "email": "ada@example.com"}))
elif a[:3] == ["plugin", "marketplace", "list"]:
    print("\n".join(f"  ❯ {n}\n    Source: {s}" for n, s in st["marketplaces"].items()))
elif a[:3] == ["plugin", "marketplace", "add"]:
    src = a[3]
    name = json.loads((Path(src) / ".claude-plugin" / "marketplace.json").read_text())["name"] \
        if src.startswith("/") else src.split("/")[-1]
    st["marketplaces"][name] = src
    save()
elif a[:3] == ["plugin", "marketplace", "remove"]:
    st["marketplaces"].pop(a[3], None)
    save()
elif a[:2] == ["plugin", "list"]:
    entries = [{"id": p, "installPath": str(home / ".claude/plugins/cache" / p.split("@")[1] / p.split("@")[0] / "1")}
               for p in st["plugins"]]
    print(json.dumps(entries) if "--json" in a else "\n".join(f"  ❯ {p}" for p in st["plugins"]))
elif a[:2] == ["plugin", "install"]:
    pid = a[2]
    if pid == "devkit@firefly-devkit":
        dest = home / ".claude/plugins/cache/firefly-devkit/devkit/1"
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(Path(st["marketplaces"]["firefly-devkit"]) / "plugin", dest)
    if pid not in st["plugins"]:
        st["plugins"].append(pid)
    save()
    cfg = home / ".claude" / "settings.json"
    doc = json.loads(cfg.read_text()) if cfg.exists() else {}
    doc.setdefault("enabledPlugins", {})[pid] = True
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps(doc, indent=2))
elif a[:2] == ["plugin", "uninstall"]:
    st["plugins"] = [p for p in st["plugins"] if p != a[2]]
    save()
elif a[:2] == ["mcp", "get"]:
    sys.exit(0 if a[2] in st["mcp"] else 1)
elif a[:2] == ["mcp", "add"]:
    name = [w for w in a[2:] if not w.startswith("-") and w not in ("user", "http")][0]
    st["mcp"][name] = a[2:]
    save()
    cj = home / ".claude.json"
    doc = json.loads(cj.read_text()) if cj.exists() else {}
    rest = a[a.index("--") + 1:] if "--" in a else []
    doc.setdefault("mcpServers", {})[name] = {"type": "stdio", "command": rest[0], "args": rest[1:]} if rest else \
        {"type": "http", "url": a[-1]}
    cj.write_text(json.dumps(doc, indent=2))
elif a[:2] == ["mcp", "remove"]:
    st["mcp"].pop(a[-1], None)
    save()
elif a[:2] == ["plugin", "validate"]:
    print(json.dumps({"valid": True, "errors": [], "warnings": []}) if "--json" in a else "Validation passed")
"""
# `open`: records its arguments; STUB_OPEN_RC sets its exit code.
# launchctl: the scheduled jobs load (recorded), as on a Mac where launchd answers
LAUNCHCTL = '#!/bin/sh\necho "launchctl $*" >> "$STUB_LOG"\nexit 0\n'
OPEN = '#!/bin/sh\necho "open $*" >> "$STUB_LOG"\nexit "${STUB_OPEN_RC:-0}"\n'
DEVKIT_REL = Path("Development") / "fireflysoftwaresolutions" / "devkit"


class Mac:
    """A temporary Mac under `root`: HOME, stand-ins for uname, sysctl, sw_vers, brew, gh and open (and the run's for
    codex and claude), a Homebrew prefix whose python3 is the one running these tests, and Claude Desktop's app
    folder, which only exists when a test makes it."""

    def __init__(self, root: Path, origin: Path):
        from test_install import STUBS
        self.root, self.origin = Path(root), Path(origin)
        self.home, self.stubs, self.prefix = self.root / "home", self.root / "stubs", self.root / "brew"
        self.devkit, self.tmp = self.home / DEVKIT_REL, self.root / "tmp"
        for d in (self.home, self.stubs, self.prefix / "bin", self.tmp):
            d.mkdir(parents=True, exist_ok=True)
        stubs = dict({k: STUBS[k] for k in ("uname", "sysctl", "sw_vers", "brew")}, gh=GH, open=OPEN,
                     launchctl=LAUNCHCTL, claude=CLAUDE.replace("PYTHON", sys.executable))
        for name, body in stubs.items():
            (self.stubs / name).write_text(body)
            (self.stubs / name).chmod(0o755)
        py = self.prefix / "bin" / "python3"
        py.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        py.chmod(0o755)
        self.log, self.signed_in = self.root / "calls.log", self.root / "gh-signed-in"
        self.app = self.root / "Applications" / "Claude.app"
        self.github = self.root / "github"
        self.github.mkdir()

    def env(self, parents=None, **extra) -> dict:
        import _sandbox
        base = dict(GIT_ENV, HOME=str(self.home), PATH="/usr/bin:/bin:/usr/sbin:/sbin", TERM="xterm-256color",
                    LANG="en_US.UTF-8", USER=os.environ.get("USER", "ada"), LOGNAME=os.environ.get("USER", "ada"),
                    SHELL="/bin/zsh", TMPDIR=str(self.tmp), PYTHONUNBUFFERED="1", STUB_LOG=str(self.log),
                    STUB_PREFIX=str(self.prefix), STUB_GH_SIGNED_IN=str(self.signed_in),
                    DEVKIT_REPO=f"file://{self.origin}", DEVKIT_TEST_BREW_PATHS=f"{self.root}/no/brew:{self.root}/no/b",
                    DEVKIT_TEST_GH_LIMIT="20", GH_PROMPT_DISABLED="1", HOMEBREW_NO_AUTO_UPDATE="1",
                    GH_CONFIG_DIR=str(self.home / ".config" / "gh"), DEVKIT_E2E_CLAUDE_APP=str(self.app),
                    STUB_GITHUB=str(self.github), STUB_CLAUDE_STATE=str(self.root / "claude-state.json"),
                    # git reaches GitHub in the stand-in's folder of bare repositories (the handoff repository)
                    GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"url.file://{self.github}/.insteadOf",
                    GIT_CONFIG_VALUE_0="https://github.com/")
        # the global git config is the temporary HOME's own, where the Git identity step writes
        base.pop("GIT_CONFIG_GLOBAL", None)
        for k in ("DEVKIT_HOME", "DEVKIT_REF", "NO_COLOR", "CI", "GH_TOKEN", "DEVKIT_JOB", "CLAUDECODE",
                  "CLAUDE_CODE_ENTRYPOINT", "CODEX_HOME", "CODEX_SANDBOX", "TERM_PROGRAM"):
            base.pop(k, None)
        base.update(Parents.env(Parents.TERMINAL if parents is None else parents))
        base.update({k: str(v) for k, v in extra.items()})
        # this Mac's stand-ins only: Claude Code (signed in) and no Codex
        return _sandbox.env(base, stubs=[self.stubs], run=False)

    def seed_skills(self):
        """The skill sources as an earlier, finished download leaves them (setup.SKILLS_SRC, each marked whole), so
        the skills step installs from them without the network: each skill a SKILL.md; a pinned npx call written
        as its upstream writes it (@latest, with the options skills.json requires)."""
        import hashlib
        doc = json.loads((ROOT / "config" / "skills.json").read_text())
        for src in doc["sources"]:
            dest = self.home / ".local/share/devkit/skills-src" / f"{src['repo'].replace('/', '__')}@{src['ref'][:12]}"
            for name, rel in src["skills"].items():
                (dest / rel).mkdir(parents=True, exist_ok=True)
                calls = "".join(f"\nRun `npx -y {pkg}@latest {' '.join((src.get('npx_flags') or {}).get(pkg, []))} "
                                f"search`.\n" for pkg in (src.get("pin_npx") or {}))
                (dest / rel / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {name}\n---\n{calls}")
            (dest / ".devkit-complete").write_text(src["ref"])
            if "impeccable" in src["skills"]:  # its engine, downloaded and verified by that earlier run
                plat = f"darwin-{'arm64' if os.uname().machine == 'arm64' else 'x64'}"
                engine = b"#!/bin/sh\necho impeccable engine stand-in\n"
                scripts = dest / src["skills"]["impeccable"] / "scripts"
                scripts.mkdir(parents=True, exist_ok=True)
                (scripts / "VERSION").write_text("1.0.0\n")
                (scripts / "impeccable").write_text("#!/bin/sh\nexit 0\n")
                (scripts / "engine-checksums.txt").write_text(
                    f"1.0.0 impeccable-{plat} {hashlib.sha256(engine).hexdigest()}\n")
                kept = self.home / ".local/share/devkit/engines/impeccable/1.0.0" / f"impeccable-{plat}"
                kept.parent.mkdir(parents=True, exist_ok=True)
                kept.write_bytes(engine)

    def argv(self, *argv) -> list:
        return sandboxed(self.root, *argv)

    def pipe(self, *args, timeout=300, **env):
        """`curl … | bash -s -- args` with no terminal at all (a session of its own, as in CI) -> (exit, output)."""
        p = subprocess.run(self.argv("/bin/bash", "-s", "--", *args), input=(ROOT / "install.sh").read_bytes(),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env(**env), cwd=str(self.home),
                           timeout=timeout, start_new_session=True)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def run(self, *argv, timeout=600, **env) -> subprocess.CompletedProcess:
        """A command with no terminal, output captured, in a session of its own."""
        return subprocess.run(self.argv(*argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, env=self.env(**env), cwd=str(self.home),
                              timeout=timeout, start_new_session=True)

    def dev(self, *args, **kw) -> subprocess.CompletedProcess:
        return self.run(sys.executable, "-I", "-S", self.devkit / "bin" / "dev", *args, **kw)

    def terminal(self, *argv, script=None, parents=None, **env) -> Terminal:
        return Terminal(self.argv(*argv), self.env(parents, **env), self.home, script=script)

    def installer_in_terminal(self, *args, parents=None, **env) -> Terminal:
        """`curl … | bash -s -- args` typed in a terminal: the script on stdin, the terminal on /dev/tty."""
        return self.terminal("/bin/bash", "-s", "--", *args, script=(ROOT / "install.sh").read_bytes(),
                             parents=parents, **env)

    def calls(self) -> list:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def record(self) -> dict:
        f = self.home / ".local" / "share" / "devkit" / "install.json"
        return json.loads(f.read_text()) if f.exists() else {}

    def at(self) -> str:
        """Where the checkout is: its release tag, else its branch, else ''."""
        return git(self.devkit, "tag", "--points-at", "HEAD", "--list", "v*") or \
            git(self.devkit, "branch", "--show-current")

    def clone_at(self, ref: str):
        """The checkout as install.sh leaves it: a clone of the origin, detached at `ref`."""
        self.devkit.parent.mkdir(parents=True, exist_ok=True)
        git(self.root, "clone", "-q", "--no-checkout", f"file://{self.origin}", str(self.devkit))
        made = git(self.devkit, "branch", "--show-current")
        git(self.devkit, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", f"{ref}^{{commit}}")
        if made:
            git(self.devkit, "branch", "-q", "-D", made)

    def changed(self) -> list:
        """What exists in HOME besides the checkout and the installer's log: devkit's state, agents' settings."""
        out = []
        for dirpath, dirs, files in os.walk(self.home):
            rel = Path(dirpath).relative_to(self.home)
            if str(rel).startswith(str(DEVKIT_REL)):
                dirs[:] = []
                continue
            out += [str(rel / f) for f in files if not str(rel).startswith(".local/state/devkit/logs")]
        return sorted(out)


def next_version(version: str) -> str:
    yy, mm, patch = (int(x) for x in version.split("."))
    return f"{yy}.{mm}.{patch + 1}"


NEXT = next_version(VERSION)


def newest_release_tag(src: Path, version: str) -> str:
    """v<version> when that tag exists, else the newest release tag below it: on a release branch VERSION already
    names the release that is not tagged yet."""
    key = lambda v: tuple(int(x) for x in v.split("."))  # noqa: E731
    tags = [t[1:] for t in git(src, "tag", "--list", "v*").split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    older_or_same = [t for t in tags if key(t) <= key(version)]
    if not older_or_same:
        raise AssertionError(f"no release tag at or below v{version} in {src}")
    return "v" + max(older_or_same, key=key)


def build_release_origin(root: Path) -> Path:
    """The upstream for updates from real older releases: this repository's history with every release tag, then
    this working tree's devkit committed on top of the newest release tag (v<VERSION>, or the one before it on a
    release branch) as the next release, v<NEXT>, on main."""
    src = root / "releases"
    if src.exists():  # a build that failed halfway: start again rather than fail every later test on the folder
        shutil.rmtree(str(src))
    git(root, "clone", "-q", "--no-checkout", "--no-local", str(ROOT), str(src))
    for ref in git(src, "for-each-ref", "--format=%(refname)", "refs/remotes").split():
        git(src, "update-ref", "-d", ref)
    git(src, "remote", "remove", "origin")
    git(src, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", newest_release_tag(src, VERSION))
    git(src, "rm", "-rq", "--cached", ".")
    for item in src.iterdir():
        if item.name != ".git":
            shutil.rmtree(str(item)) if item.is_dir() and not item.is_symlink() else item.unlink()
    shutil.copytree(str(ROOT), str(src), ignore=SKIP, symlinks=True, dirs_exist_ok=True)
    entry = src / "bin" / "dev"
    entry.write_text(entry.read_text().replace("from devkit.cli import main", ENTRY_HOOK + "from devkit.cli import main", 1))
    (src / "VERSION").write_text(NEXT + "\n")
    git(src, "add", "-A")
    git(src, "commit", "-q", "-m", NEXT)
    git(src, "checkout", "-q", "-B", "main")
    git(src, "tag", "-a", "v" + NEXT, "-m", "v" + NEXT)
    return src
