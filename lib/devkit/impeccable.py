# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev impeccable <verb> [args…]`: run the impeccable engine devkit installed, without a shell.

The impeccable skill's launcher (scripts/impeccable, a sh script) runs the engine it finds beside the path it was run
by. When the shell runs a typed path, it can reach another file than the one its words name (a link, `..` after `cd`,
a quoted `~`, a glob, a folder moved earlier in the same command), so devkit trusts no typed launcher path. This
command does the launcher's job from devkit's own paths instead:

1. The engine is `<devkit's skills folder>/impeccable/scripts/bin/<os>-<arch>/impeccable` (setup.SKILLS_SHARE) with no
   link below that folder: never a path from the current folder, an argument or the environment.
2. The install record of the skills step (setup.engines_record()) names that file, and the file's SHA-256 matches the
   record. It is checked before every run, on the bytes read from one open descriptor, and the file must still be
   that same file (device, inode, size and times) just before it starts.
3. The engine runs with an argument list (no shell), in the caller's folder, with the environment the launcher gives
   it: IMPECCABLE_SKILL_DIR, the skill folder, and IMPECCABLE_SELF, the name it prints in the commands it suggests
   (`dev impeccable`); plus devkit's SETTINGS: no update check, no telemetry, DO_NOT_TRACK, no sign-in offer, no hook
   wiring (IMPECCABLE_HOOK_DISABLED) and no switch sync (IMPECCABLE_NO_SWITCH_SYNC). Only an explicit 0 or false that the
   developer sets in their own terminal turns either of the last two back on, and devkit then leaves that variable out;
   in an agent's session the opt-out stays, and an empty value counts as unset.
   IMPECCABLE_CRITIQUE_META, the critique's scores as JSON, passes through as data. Every other IMPECCABLE_* variable
   is dropped: IMPECCABLE_BIN picks another engine, and the others move its downloads, caches and plugins.

An engine that fails these checks is refused with the fix, `dev install --only skills`. So is, for every caller, any
first word that is no verb the impeccable skill runs (ALLOWED, plus logout), the skill's hooks and designer verbs
(SKILL_REFUSED), and --trust-hooks on any verb: the other verbs install, update or link impeccable, wire its hooks,
sign in, connect a service or sync its switches. The verbs the skill runs and their words are the caller's: the engine
runs them for any caller, in the caller's folder."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import stat
import subprocess

from . import core, ui

FIX = "dev install --only skills"
SELF = "dev impeccable"
# IMPECCABLE_HOOK_DISABLED keeps `context` from wiring the engine's hooks into ~/.claude/settings.json, and
# IMPECCABLE_NO_SWITCH_SYNC keeps it from syncing its switches with its account service; IMPECCABLE_NO_SIGN_IN_OFFER
# keeps newer engines from offering an account sign-in, which installs what devkit's checksum does not cover
SETTINGS = {"IMPECCABLE_NO_UPDATE_CHECK": "1", "IMPECCABLE_NO_TELEMETRY": "1", "IMPECCABLE_HOOK_DISABLED": "1",
            "IMPECCABLE_NO_SWITCH_SYNC": "1", "IMPECCABLE_NO_SIGN_IN_OFFER": "1", "DO_NOT_TRACK": "1"}
OWN_VARS = ("IMPECCABLE_HOOK_DISABLED", "IMPECCABLE_NO_SWITCH_SYNC")  # a developer's explicit 0 or false (OPT_BACK_IN)
OPT_BACK_IN = ("0", "false")  # in the developer's own terminal (core.set_by_developer), turns that feature back on:
#     devkit leaves the variable out (switch sync reads any value set, 0 included, as off); an empty or any other value,
#     or any value in an agent's session, keeps devkit's 1
# The engine verbs the impeccable skill runs (its SKILL.md and reference/ at the pinned commit), except the ones that wire
# hooks or connect a service (SKILL_REFUSED), and `logout`, the way out of a sign-in that `dev doctor` names. devkit runs
# no other verb for any caller: the others install, update or link
# impeccable outside devkit's pinned copy (install, update, skills, link), wire hooks into the agents' settings (hooks,
# hook-admin), sign in or connect a service (login, loop, designer), or sync switches and agent lines (switches…,
# agent-lines-refresh). The engine takes its first word as the verb, and a path, URL or option there as a detect target;
# the skill always names `detect`, so such a first word is refused too.
ALLOWED = frozenset((
    "audit-storage", "build-phase", "comp-diff", "comp-spec", "component-review", "concept-seed", "context",
    "critique-storage", "design-compact", "detect", "detect-csp", "doctor", "embed-prompt", "first-viewport",
    "font-fetch", "font-match", "generate-image", "ignores", "measure", "motion-capture", "pin", "serve-question",
    "shot", "signals", "surface-brief", "world",
    "live", "live-accept", "live-commit-manual-edits", "live-complete", "live-generate", "live-inject", "live-insert",
    "live-poll", "live-resume", "live-server", "live-status", "live-wrap",
    "logout", "--help", "-h", "--version", "-v"))
TRUST_HOOKS = "--trust-hooks"  # lets the engine wire hooks into the agents' settings, on any verb that takes it
SKILL_REFUSED = {"hooks": "wires hooks into your agents' settings",  # verbs the skill runs that devkit refuses anyway
                 "designer": "connects a service (Impeccable's Loop app)"}

class Refused(core.Refusal):
    """Why `dev impeccable` does not run the engine."""


def _identity(st) -> tuple:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def verified_engine() -> tuple:
    """(engine path, skill folder, the engine's identity) of the engine devkit installed, checked as steps 1 and 2 of
    the module's docstring say; raises Refused otherwise."""
    from . import setup
    plat = setup.engine_platform()
    if not plat:
        u = os.uname()
        raise Refused(f"impeccable has no engine for this platform ({u.sysname} {u.machine})")
    record = setup.engines_record()
    rec = core.read_json(record, {})
    rec = rec.get("impeccable") if isinstance(rec, dict) else None
    digest = str(rec.get("sha256") or "") if isinstance(rec, dict) else ""
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Refused(f"{core.tilde(record)} has no record of the impeccable engine, so its digest cannot be checked")
    skill = os.path.join(os.path.realpath(setup.SKILLS_SHARE), "impeccable")
    engine = os.path.join(skill, "scripts", "bin", plat, "impeccable")
    named = setup.SKILLS_SHARE / "impeccable" / "scripts" / "bin" / plat / "impeccable"
    if os.path.realpath(named) != engine:
        raise Refused(f"{core.tilde(named)} leads to {core.tilde(os.path.realpath(named))} through a link, and devkit "
                      f"runs only the engine in its own skills folder")
    if os.path.realpath(str(rec.get("engine") or "")) != engine:
        raise Refused(f"the install record names the engine {core.tilde(str(rec.get('engine') or '?'))}, not the one "
                      f"in devkit's skills folder ({core.tilde(engine)})")
    try:
        fd = os.open(engine, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as e:
        raise Refused(f"{core.tilde(engine)} cannot be read ({e.strerror or e})") from None
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise Refused(f"{core.tilde(engine)} is not a regular file")
        h = hashlib.sha256()
        for chunk in iter(lambda: os.read(fd, 1 << 20), b""):
            h.update(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if _identity(after) != _identity(before):
        raise Refused(f"{core.tilde(engine)} changed while its digest was checked")
    if h.hexdigest() != digest:
        raise Refused(f"{core.tilde(engine)} has the SHA-256 {h.hexdigest()[:12]}…, but the install record says "
                      f"{digest[:12]}…")
    return engine, skill, _identity(after)


# The IMPECCABLE_* variables that carry data for one command and never a path, an engine or a place to download from:
# the skill's critique step passes its scores to `critique-storage write` in IMPECCABLE_CRITIQUE_META (JSON).
DATA_VARS = ("IMPECCABLE_CRITIQUE_META",)


def engine_env(skill, environ=None) -> dict:
    """The engine's environment (step 3 of the module's docstring): `environ` (default: this process's) without any
    IMPECCABLE_* variable but the data ones (DATA_VARS), plus the launcher's two variables and devkit's settings, without
    an OWN_VARS variable the developer set to an explicit 0 or false (OPT_BACK_IN) in their own terminal."""
    src = os.environ if environ is None else environ
    env = {k: v for k, v in src.items() if not k.startswith("IMPECCABLE_") or k in DATA_VARS}
    env.update(IMPECCABLE_SKILL_DIR=str(skill), IMPECCABLE_SELF=SELF, **SETTINGS)
    back_on = [k for k in OWN_VARS if str(src.get(k, "")).strip().lower() in OPT_BACK_IN]
    if back_on and core.set_by_developer(environ):  # an agent's session keeps devkit's opt-out whatever it set
        for k in back_on:
            del env[k]
    return env


def refusal(args) -> str:
    """Why devkit runs the engine with `args` for no caller, or '' when it runs them: --trust-hooks on any verb, a verb
    of the skill that devkit refuses anyway (SKILL_REFUSED), or a first word that is no verb the skill runs (ALLOWED)."""
    if any(a == TRUST_HOOKS or a.startswith(TRUST_HOOKS + "=") for a in args):
        return f"{TRUST_HOOKS} lets impeccable wire hooks into your agents' settings, so devkit runs no verb with it"
    if args and args[0] in SKILL_REFUSED:
        return (f"the impeccable skill runs `{args[0]}`, but devkit refuses it because it {SKILL_REFUSED[args[0]]}, for "
                "every caller")
    if args and args[0] not in ALLOWED:
        return (f"`{args[0]}` is not one of the verbs the impeccable skill runs, so devkit runs it for no caller: the "
                "others install, update or link impeccable outside devkit's pinned copy, wire its hooks, sign in, "
                "connect a service, or sync its switches")
    return ""


def _wait(proc) -> int:
    """The engine's exit code, as a shell reports it (128 + the signal that ended it). A Ctrl-C reaches the engine
    too, since it runs in the same process group: dev waits for it to end, and ends it at a second Ctrl-C."""
    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        try:
            rc = proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            rc = proc.wait()
    return rc if rc >= 0 else 128 - rc


def run(args, cwd=None) -> int:
    """Run the verified engine with the words `args` in `cwd` (default: the current folder) -> its exit code, or 1
    when the verb is refused or the engine cannot be verified or started (the reason and the fix on stderr)."""
    args = [str(a) for a in args]
    why = refusal(args)
    if why:
        ui.err(f"dev impeccable: {why}. devkit installs and updates impeccable: run `{FIX}`.")
        return 1
    try:
        here = cwd or os.getcwd()
    except OSError as e:
        ui.err(f"dev impeccable: the current folder cannot be read ({e.strerror or e}); run it from your project")
        return 1
    try:
        engine, skill, identity = verified_engine()
        if _identity(os.stat(engine, follow_symlinks=False)) != identity:
            raise Refused(f"{core.tilde(engine)} changed after its digest was checked")
    except (Refused, OSError) as e:
        ui.err(f"dev impeccable: {e}. Reinstall the engine with `{FIX}`.")
        return 1
    try:
        proc = subprocess.Popen([engine, *args], cwd=here, env=engine_env(skill))
    except OSError as e:
        ui.err(f"dev impeccable: {core.tilde(engine)} did not start ({e.strerror or e}). Reinstall the engine with "
               f"`{FIX}`.")
        return 1
    return _wait(proc)


def cmd_impeccable(a) -> int:
    return run(a.args or [])


def register(add):
    p = add("impeccable", cmd_impeccable, "Run the impeccable design engine devkit installed: devkit's own copy, its "
                                          "digest checked before every run, no shell")
    p.add_argument("args", nargs=argparse.REMAINDER, help="the verb and its arguments, passed to the engine as they "
                                                          "are: context, detect, doctor, init, live, …")
