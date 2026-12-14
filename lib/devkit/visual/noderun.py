# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""One run of a node driver that starts a browser, so that no browser outlives it.

Playwright starts Chromium detached, in a process group of its own, with its profile under TMPDIR, so stopping node
alone leaves the browser running, with its DevTools port and its profile. `run` gives the driver a session of its own
and TMPDIR in a private folder: a new 0700 folder, deleted when the run ends, or the caller's own. When the driver
does not end within its timeout, fails, or is interrupted, `stop` stops every process group whose command line or
environment names that folder: the browser's, which names its profile there, and the capture's detector, started
detached with TMPDIR inside it, even after a failed driver left it to launchd. While the driver is not reaped, it
also stops the driver's own group and the group of each of its children; a reaped driver's pid may already be
another process's.

The marks (judge.py), the comparison (compare.py), and the crawl and the walk (map.py) run their drivers through it;
store.py's capture runs capture.cjs the same way.

Interface:

  run(args, stdin="", *, timeout, cwd=None, env=None, tmpdir=None, prefix="devkit-node-", within=None)
      -> subprocess.CompletedProcess (text); raises subprocess.TimeoutExpired once the driver is stopped, OSError
      when it does not start, and ValueError, before it starts, when `tmpdir` is not a new, empty folder of this
      user's below the temporary folder, devkit's scratch folder, or its state folder. `cwd` defaults to the folder;
      `env` to this process's environment, with TMPDIR set.
  stop(proc, folder)     SIGKILL to each process group that names `folder` as a path, in a command line or an
                         environment, and, while `proc` is not reaped, to its group and its children's; ValueError,
                         before it stops anything, when `folder` is not absolute or is the root
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile

from .. import core, identity

STOP_WAIT = 10  # seconds for a stopped driver to end and close its output


def _as_path(folder) -> re.Pattern:
    """The run's folder as a path on a command line: where an argument or an option's value (after `=`) starts, and
    followed by `/` or the argument's end. Raises ValueError for a folder that is not absolute, or is the root: a
    relative or empty one would name the paths of any process on this Mac."""
    path = os.path.normpath(folder) if isinstance(folder, str) and os.path.isabs(folder) else None
    if path is None or os.path.dirname(path) == path:
        raise ValueError(f"A node run's folder must be an absolute folder below the root, not {folder!r}.")
    # Playwright joins the profile's path to TMPDIR, which normalizes it as normpath does
    return re.compile(r"(?:^|[\s=])" + re.escape(path) + r"(?=/|\s|$)")


def _for_this_run(tmpdir) -> None:
    """Refuse (ValueError) a folder a caller gives as the run's unless devkit made it for this run: an absolute
    folder strictly below the temporary folder, devkit's scratch folder, or its state folder, a real folder and no
    link to one, owned by this user, and empty. stop() kills every process group whose command line or environment
    names the run's folder, so a shared folder such as $HOME would name processes this run never started."""
    _as_path(str(tmpdir))
    path = os.path.normpath(str(tmpdir))
    try:
        st = os.lstat(path)
    except OSError:
        raise ValueError(f"A node run's folder must exist, made for this run: {path} does not.") from None
    real = os.path.realpath(path)
    roots = {os.path.realpath(str(r)) for r in (tempfile.gettempdir(), core.TMP_ROOT, core.STATE)}
    if not stat.S_ISDIR(st.st_mode):
        why = "is a link or not a folder"
    elif st.st_uid != os.getuid():
        why = "belongs to another user"
    elif not any(real.startswith(root + os.sep) for root in roots):
        why = "is not below the temporary folder or devkit's scratch or state folder"
    elif os.listdir(path):
        why = "is not empty"
    else:
        return
    raise ValueError(f"A node run's folder must be a new, empty folder devkit made for this run, and {path} {why}. "
                     "Make one with tempfile.mkdtemp, or pass no folder and let the run make its own.")


def _processes() -> str:
    """Every process as `pid ppid pgid command`, each command followed by the environment it started with where ps
    shows it (macOS's -E, for this user's processes), else the command alone; "" when ps cannot list them. A process
    the run started inherits TMPDIR, which names the run's folder, even when its command line does not."""
    for flags in (["-A", "-E", "-ww"], ["-A", "-ww"]):
        try:
            # an environment can hold bytes that are not UTF-8
            done = subprocess.run(["ps", *flags, "-o", "pid=,ppid=,pgid=,command="], capture_output=True, text=True,
                                  errors="replace", timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout
    return ""


def stop(proc, folder: str) -> None:
    """Stop every process group that holds a process whose command line or environment names the run's folder as a
    path: the browser, which Playwright starts detached (a group of its own), with its profile in TMPDIR, and the
    design detector, which the capture starts detached with TMPDIR inside the folder, also after the driver failed
    and launchd took its children. While the driver is not reaped (`proc.returncode` is None), its pid is still its
    own: its process group and the group of each of its children are stopped too. Once it is reaped, that pid may be
    another process's, and nothing is matched by it. A browser that outlived its driver would keep its DevTools port
    open. A folder that is not absolute is refused (ValueError) before anything is stopped."""
    named = _as_path(folder)
    own = proc.returncode is None
    groups = {proc.pid} if own else set()
    # listed before the driver is stopped: once it ends, its children are no longer its own
    for line in _processes().splitlines():
        parts = line.split(None, 3)
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            continue
        if (own and int(parts[1]) == proc.pid) or (len(parts) == 4 and named.search(parts[3])):
            groups.add(int(parts[2]))
    for group in groups - {0, 1, os.getpgrp()}:
        try:
            os.killpg(group, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def run(args, stdin: str = "", *, timeout, cwd=None, env=None, tmpdir=None, prefix: str = "devkit-node-",
        within=None) -> subprocess.CompletedProcess:
    """`args` run with `stdin` as input, in a session of their own, with TMPDIR set to `tmpdir` (kept) or to a new
    0700 folder under `within` (deleted when the run ends). A run that does not end in `timeout` seconds, that
    fails, or that is interrupted stops with every process it started, the browser included. A `tmpdir` devkit did
    not make for this run (_for_this_run: new, empty, this user's, below a temporary folder) is refused (ValueError)
    before the driver starts, since stop() finds what the run started by it."""
    own = tmpdir is None
    if not own:
        _for_this_run(tmpdir)
    # mkdtemp makes the folder 0700, readable by this user alone; under a relative `within` it names it relatively
    folder = os.path.abspath(tempfile.mkdtemp(prefix=prefix, dir=None if within is None else str(within))) if own \
        else str(tmpdir)
    try:
        environ = identity.detached_env({**(os.environ if env is None else env), "TMPDIR": folder})  # for no call
        proc = subprocess.Popen(list(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=environ, cwd=str(cwd or folder), start_new_session=True)
        try:
            stdout, stderr = proc.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            stop(proc, folder)
            try:
                proc.communicate(timeout=STOP_WAIT)
            except subprocess.TimeoutExpired:
                pass
            raise
        except BaseException:
            stop(proc, folder)
            raise
        if proc.returncode != 0:
            stop(proc, folder)
        return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
    finally:
        if own:
            shutil.rmtree(folder, ignore_errors=True)
