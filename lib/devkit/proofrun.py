# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""What a `dev` command records of its own run, for the crew gates.

The gates read a proof's exit code from the member's transcript, which holds the exit code of the whole shell call:
inside a pipe, a redirect, a compound command or a time limit wrapper that is not the proof's own. So a command that
can be a proof writes its own result as it ends: its arguments, folder, exit code and the lines that say what it
verified, under the tool call that ran it. The gates then take that record for a call whose text names the proof
(gates._attempts), and refuse the call as before when there is none: the command was killed, never ran, or its call
carried no call token.

    recording(argv)              the context manager cli.main runs a proof command in; `.rc` is set before it leaves
    results(sid, caller)         {tool_use_id: [record, …]} of one caller's calls, oldest first

A record is written only by a process whose call token devkit verified (identity, how "token"), so it names the call and
the caller that ran it; a project's own code, which devkit runs without the token, writes none. It is a file of this
user's state like every other record: it protects against a mistake, not against a program that forges state.
The gates take no record from a lane whose calls name this file, audit each proof a record met, and show it to the
reviewer, who can run the proof again."""
from __future__ import annotations

import json
import os
import re
import sys
import time

COMMANDS = frozenset({"test", "ci", "sec", "docs", "plan", "visual"})  # the commands a crew procedure names as proofs
NAME = ".results.jsonl"  # in the session's folder of the call ledger, whose readers skip dot-files
KEEP = 2_000_000  # characters of output read for the record; past it the run says nothing about its result
FILE_MAX = 8_000_000  # bytes the file may reach before it starts anew
TAIL = 40  # last lines kept
# the lines the gates judge a run by, wherever they stand in the output (gates._verification_eligible, _partial,
# _not_started)
_TELLING = re.compile(r"no passing tests|nothing to run|nothing proven|not proven|cannot be proven|inconclusive|"
                      r"no tests (?:found|ran)|0 test\(s\) passed|skipped by their runner|expected failures with|"
                      r"without the change|does not test the change|^\W*partial: |not started: ", re.I)


class _Tee:
    """A stream that passes everything on and keeps a copy of the text."""

    def __init__(self, stream, kept: list):
        self._stream, self._kept = stream, kept

    def write(self, text):
        if self._kept[0] is not None:
            self._kept[1] += len(text)
            if self._kept[1] > KEEP:
                self._kept[0] = None
            else:
                self._kept[0].append(text)
        return self._stream.write(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def __getattr__(self, name):  # flush, isatty, fileno, buffer, encoding: the real stream's
        return getattr(self._stream, name)


_COLOR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def summary(text, errors="", want_json=False) -> str:
    """The part of a run's output the gates read: of a JSON result, the fields they judge; of text, the telling lines
    and the last ones, with secrets redacted. `text`: what it wrote to its standard output, the only place a JSON
    result is read from; `errors`: its error stream, where a notice (a busy record) can come before the result. None
    (too long to keep) reads as inconclusive, and so does a run asked for JSON (`want_json`) that gave none."""
    from . import audit, core
    if text is None or errors is None:
        return "verification is inconclusive: the output was too long to keep"
    try:
        data = core.load_json(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        def run(r):
            return {k: r.get(k) for k in ("passed", "failed", "crash", "zero") if r.get(k)} if isinstance(r, dict) else {}
        out = {k: data[k] for k in ("top", "exit") if k in data}
        out["partial"] = bool(data.get("partial"))
        if isinstance(data.get("runs"), list):
            out["runs"] = [run(r) for r in data["runs"]]
        if isinstance(data.get("steps"), list):
            out["steps"] = [{"runs": [run(r) for r in s.get("runs") or []]} for s in data["steps"] if isinstance(s, dict)]
        if isinstance(data.get("tests"), list):
            out["tests"] = [{"verdict": str(t.get("verdict") or "")[:60]} if isinstance(t, dict) else {}
                            for t in data["tests"]]
            out["skipped"] = bool(data.get("skipped"))
        if isinstance(data.get("advice"), str):
            out["advice"] = data["advice"][:300]
        return json.dumps(out)
    lines = _COLOR.sub("", f"{text}\n{errors}").splitlines()
    if want_json:
        lines.append("verification is inconclusive: its JSON result could not be read")
    first = [ln[:300] for ln in lines[:-TAIL] if _TELLING.search(ln)][:TAIL]
    return audit.redact("\n".join(first + [ln[:300] for ln in lines[-TAIL:]]))


class recording:
    """Runs a proof command's body with its output copied, and records its result when it leaves; `rc` is the exit code
    the caller sets. Does nothing for a command that is no proof, or whose call devkit did not verify by its token."""

    def __init__(self, argv):
        self.argv, self.rc, self.sid = [str(a) for a in argv], None, ""

    def __enter__(self):
        try:
            self._start()
        except Exception:  # noqa: BLE001 - a record that cannot start leaves the command as it is
            self.sid = ""
        return self

    def _start(self):
        from . import identity
        if self.argv[:1] == [] or self.argv[0] not in COMMANDS or not os.environ.get(identity.CALL_VAR):
            return
        who = identity.speaker(argv=self.argv)
        token = identity.parse_token(os.environ[identity.CALL_VAR])
        if who.how != "token" or not token:
            return
        self.sid, self.tid, self.caller = who.session, token[0], who.lane
        self.cwd, self.at, self.kept = os.getcwd(), time.time(), ([[], 0], [[], 0])  # one copy per stream
        self.streams = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = _Tee(sys.stdout, self.kept[0]), _Tee(sys.stderr, self.kept[1])

    def __exit__(self, *exc):
        if not self.sid:
            return False
        sys.stdout, sys.stderr = self.streams
        try:
            text, errors = (None if k[0] is None else "".join(k[0]) for k in self.kept)
            _append(self.sid, {"tid": self.tid, "caller": self.caller, "argv": self.argv, "cwd": self.cwd,
                               "exe": os.path.realpath(sys.argv[0] or ""), "rc": self.rc, "ts": round(self.at, 3),
                               "ended": round(time.time(), 3), "output": summary(text, errors, "--json" in self.argv)})
        except Exception:  # noqa: BLE001 - without a record the gates refuse the call, as they did before
            pass
        return False


def _append(sid: str, rec: dict):
    """One line, in one write, to the session's file, never through a link."""
    from . import identity
    folder = identity.ledger_folder(sid)
    try:
        fd = os.open(NAME, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            if os.fstat(fd).st_size > FILE_MAX:
                os.ftruncate(fd, 0)
            os.write(fd, (json.dumps(rec) + "\n").encode())
        finally:
            os.close(fd)
    finally:
        os.close(folder)


# a call that names the results file or its folder: a record could have been written by hand (gates.crew_gates)
NAMED = re.compile(r"\.results\.|results\.jsonl|devkit/calls/")


def results(sid: str, caller: str) -> dict:
    """{tool_use_id: [record, …]} of the runs `caller`'s calls recorded in session `sid`, oldest first; {} when there
    are none or they cannot be read."""
    import stat
    from . import core, identity
    if not sid or not caller:
        return {}
    try:
        folder = identity.ledger_folder(sid)
    except OSError:
        return {}
    try:
        fd = os.open(NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return {}
    finally:
        os.close(folder)
    out = {}
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            return {}
        for line in fh.read(FILE_MAX * 2).decode("utf-8", "replace").splitlines():
            try:
                rec = core.load_json(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("caller") == caller and isinstance(rec.get("tid"), str) \
                    and isinstance(rec.get("argv"), list) and all(isinstance(a, str) for a in rec["argv"]) \
                    and type(rec.get("rc")) is int:
                out.setdefault(rec["tid"], []).append(rec)
    return out
