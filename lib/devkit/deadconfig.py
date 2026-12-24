# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`.devkit/dead-code.json`, the one place that configures `dev dead` for a repository, committed with its code:

  version    1
  leave_out  paths whose code is not reported ("old/", "web/generated/*.ts"); what they use still counts as used
  accepted   {finding id: {file, kind, name, code, why, baseline}}: what the team keeps, each with its reason; `code`
             is a digest of the code the reason was given for, and `baseline` marks what `--baseline` accepted

Without the file nothing is left out and nothing is accepted. A broken file, an unknown setting, a reason that is
missing or a path that matches nothing is a ConfigError that names the line: a setting is never ignored in silence."""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from . import core

FILE = ".devkit/dead-code.json"
VERSION = 1
ABOUT = "What dev dead leaves out, and the dead code this team keeps, each with its reason. See docs/dead-code.md of devkit."
_ENTRY = {"file": str, "kind": str, "name": str, "code": str, "why": str, "baseline": bool}


class ConfigError(ValueError):
    pass


class _Twice(Exception):
    pass


def _pairs(rows):
    out = {}
    for k, v in rows:
        if k in out:
            raise _Twice(k)
        out[k] = v
    return out


def _line(text: str, key: str, nth: int = 1, after: int = 0) -> int:
    """The line of the `nth` time `key` stands there as a JSON string, from offset `after` on."""
    at = after
    for _ in range(nth):
        hit = text.find(json.dumps(key, ensure_ascii=False), at)
        if hit < 0:
            break
        at = hit + 1
    return text.count("\n", 0, max(0, at - 1)) + 1


def left_out(rel: str, patterns) -> bool:
    """`old/` holds everything below that folder; anything else is a path or a pattern of the whole path."""
    return any(rel.startswith(p) if p.endswith("/") else fnmatch.fnmatchcase(rel, p) for p in patterns)


def load(top, files=None) -> dict:
    """{"leave_out": [...], "accepted": {...}} of a repository. `files`: its files, to hold each path to one of them."""
    path = Path(str(top), FILE)
    empty = {"leave_out": [], "accepted": {}}
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return empty
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"{FILE}:1: it cannot be read: {type(e).__name__}") from None

    def bad(line, why):
        raise ConfigError(f"{FILE}:{line}: {why}")
    try:
        core.load_json(text)  # refuses what is nested too deep to read
        d = json.loads(text, object_pairs_hook=_pairs)  # and this finds a key given twice
    except _Twice as e:
        bad(_line(text, str(e), 2), f"{e} is there twice; keep one")
    except ValueError as e:
        bad(getattr(e, "lineno", 1), f"it is no valid JSON: {getattr(e, 'msg', e)}")
    if not isinstance(d, dict):
        bad(1, "it must be a JSON object")
    for k in d:
        if k not in ("about", "version", "leave_out", "accepted"):
            bad(_line(text, k), f"{k} is no setting; the settings are version, leave_out and accepted")
    if d.get("version") != VERSION or isinstance(d.get("version"), bool):
        bad(_line(text, "version") if "version" in d else 1, f"version must be {VERSION}")
    out, rows = d.get("leave_out", []), d.get("accepted", {})
    if not isinstance(out, list) or not all(isinstance(p, str) for p in out):
        bad(_line(text, "leave_out"), "leave_out must be a list of paths")
    start = text.find('"leave_out"')
    for p in out:
        line = _line(text, p, after=start)
        if not p.strip() or p.startswith(("/", "~", "./")) or ".." in p.split("/") or "\\" in p:
            bad(line, f"{p or 'an empty path'} is no path inside the repository, such as old/ or web/*.ts")
        if not p.strip("*/."):
            bad(line, f"{p} would leave out everything")
        if files is not None and not any(left_out(f, [p]) for f in files):
            bad(line, f"{p} matches no file; take it out")
    if not isinstance(rows, dict):
        bad(_line(text, "accepted"), "accepted must be an object: a finding's id, then its entry")
    for k, e in rows.items():
        line = _line(text, k)
        if not re.fullmatch(r"[0-9a-f]{8}", k):
            bad(line, f"{k} is no finding's id; dev dead --all lists them")
        if not isinstance(e, dict):
            bad(line, f"{k} must be an object with {', '.join(_ENTRY)}")
        for name in e:
            if name not in _ENTRY:
                bad(line, f"{name} is no field of an accepted finding")
        for name, kind in _ENTRY.items():
            if name not in e and name != "baseline" or name in e and not isinstance(e[name], kind):
                bad(line, f"{k} needs {name}")
            if kind is str and not e[name].strip():
                bad(line, f"{k} needs {name}: it is empty")
    return {"leave_out": list(out), "accepted": rows}


def save(top, settings: dict):
    """One line per accepted finding, in the order of the files, so that two branches rarely touch the same line."""
    rows = settings["accepted"]
    order = sorted(rows, key=lambda k: (rows[k]["file"], k))
    body = ",\n".join(f"  {json.dumps(k)}: {json.dumps(rows[k], ensure_ascii=False, sort_keys=True)}" for k in order)
    path = Path(str(top), FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_if_changed(path, f'{{"about": {json.dumps(ABOUT)},\n "version": {VERSION},\n "leave_out": '
                                f'{json.dumps(settings["leave_out"], ensure_ascii=False)},\n "accepted": {{\n{body}\n }}}}\n')
