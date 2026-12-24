# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev ext`: the third-party plugins, skills and MCP servers devkit installs for Claude Code and Codex (spec
P-fym583l7sg1).

  catalog()   every extension devkit manages, after layering: team ∪ user.add − user.remove − retired
  observe()   what is installed, read from the agents' own files (no process, no network: hooks may call it)
  status()    one row per extension for `dev ext ls` and `dev doctor`, with its drift
  plan()      the commands that bring this machine to the catalog (retire, for now)
  apply()     a thin executor for plan(): runs each command through the injected runner and audits it

The team layer is config/claude/plugins.json, config/codex/plugins.json and config/skills.json; `meta` there says why
each entry is here, its license and its upstream, and `retired` lists what `dev install` removes. Ids are
`plugin:<agent>:<name@marketplace>`, `skill:<agent>:<name>` and `mcp:<agent>:<name>`.

Pins: `sha` (a 40-hex commit), `version` (an exact npm or PyPI version), `observed` (a vendor marketplace plugin:
devkit records what got installed), `url` (a remote MCP server: nothing local to pin) and `local` (devkit's own).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, urlparse

from . import core

KINDS = ("plugin", "skill", "mcp")
AGENTS = ("claude", "codex")
LOCAL_MARKETPLACES = frozenset({"firefly-devkit"})
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
NPM_EXACT = core.configschema.NPM_EXACT
PYPI_EXACT = core.configschema.PYPI_EXACT
STATE_WORD = {"plugin": "installed", "skill": "linked", "mcp": "added"}
UNPINNED = frozenset({"observed", "url"})


class ExtError(core.Refusal, ValueError):
    """An extension entry that breaks a rule; the message names the entry and the rule."""


@dataclass(frozen=True)
class Ext:
    id: str
    kind: str
    agent: str
    name: str
    source: str
    pin: str
    pin_kind: str
    license: str
    why: str
    layer: str
    required: bool
    enabled: bool
    group: str = ""
    upstream: str = ""
    spec: dict = field(default_factory=dict, compare=False, hash=False)  # what installs it: mcp spec, skill source


@dataclass(frozen=True)
class Homes:
    """Where the agents keep what they installed. Tests pass temporary ones."""
    claude: Path
    codex: Path
    agents_skills: Path
    skills_share: Path
    claude_json: Path
    apps: tuple = (Path("/Applications/ChatGPT.app"), Path("/Applications/Codex.app"))  # the Codex app


def homes() -> Homes:
    return Homes(claude=core.CLAUDE_HOME, codex=core.CODEX_HOME, agents_skills=core.AGENTS_HOME / "skills",
                 skills_share=core.HOME / ".local" / "share" / "devkit" / "skills",
                 claude_json=core.HOME / ".claude.json")


def lock_file() -> Path:
    return core.STATE / "ext-lock.json"


# --------------------------------------------------------------------------- the catalog

def team() -> dict:
    """The team layer, from the devkit copy that runs (the pinned install)."""
    from .setup import load_conf
    return {"claude": load_conf("claude/plugins.json"), "codex": load_conf("codex/plugins.json"),
            "skills": load_conf("skills.json")}


def user_layer(cfg: dict = None) -> dict:
    """The developer's overlay (`ext` in devkit's configuration), with every list present."""
    raw = (core.CFG if cfg is None else cfg).get("ext") or {}
    raw = raw if isinstance(raw, dict) else {}
    return {k: list(raw.get(k) or []) for k in ("add", "remove", "disable", "enable")}


def skill_groups(cfg: dict = None) -> set:
    return set(((core.CFG if cfg is None else cfg).get("skills") or {}).get("groups") or [])


def plugin_id(agent: str, pid: str) -> str:
    return f"plugin:{agent}:{pid}"


def _team_ref(agent: str, ref: str) -> str:
    """A team `retired` or `meta` key (`name@marketplace` or `mcp:<name>`) as a catalog id."""
    return f"mcp:{agent}:{ref[4:]}" if ref.startswith("mcp:") else plugin_id(agent, ref)


def retired_ids(t: dict) -> set:
    return {_team_ref(agent, r) for agent in AGENTS for r in ((t.get(agent) or {}).get("retired") or [])}


# a local MCP server runs through npx or uvx, and the pin binds the package they run: the first word after the
# runner's options (uvx: or its --from). Only options that cannot add or swap a package come before it.
MCP_RUNNERS = core.configschema.MCP_RUNNERS
CODE_ENV = core.configschema.CODE_ENV


def mcp_pin(eid: str, spec: dict) -> tuple:
    """Use the pure configuration contract for MCP source pinning."""
    try:
        return core.configschema.mcp_pin(eid, spec)
    except core.configschema.SchemaError as exc:
        raise ExtError(str(exc)) from None


def _plugin(agent, pid, meta, layer, enabled) -> Ext:
    name, _, market = pid.partition("@")
    local = market in LOCAL_MARKETPLACES
    return Ext(id=plugin_id(agent, pid), kind="plugin", agent=agent, name=name, source=market,
               pin="" if not local else core.VERSION, pin_kind="local" if local else "observed",
               license=str(meta.get("license") or ""), why=str(meta.get("why") or ""), layer=layer,
               required=bool(meta.get("required")), enabled=enabled, upstream=str(meta.get("upstream") or ""),
               spec={"id": pid})


def _mcp(agent, name, spec, meta, layer) -> Ext:
    eid = f"mcp:{agent}:{name}"
    kind_, pin, source, upstream = mcp_pin(eid, spec)
    return Ext(id=eid, kind="mcp", agent=agent, name=name, source=source, pin=pin, pin_kind=kind_,
               license=str(meta.get("license") or ""), why=str(meta.get("why") or ""), layer=layer,
               required=bool(meta.get("required")), enabled=True, upstream=str(meta.get("upstream") or upstream),
               spec={k: v for k, v in spec.items() if k in ("command", "args", "url", "env")})


def _skill(agent, name, src, rel, layer) -> Ext:
    return Ext(id=f"skill:{agent}:{name}", kind="skill", agent=agent, name=name, source=src["repo"],
               pin=src["ref"], pin_kind="sha", license=str(src.get("license") or ""),
               why=str(src.get("why") or src.get("_why") or ""), layer=layer, required=bool(src.get("required")),
               enabled=True, group=str(src.get("group") or ""), upstream=src["repo"],
               spec={"repo": src["repo"], "ref": src["ref"], "path": rel,
                     "paths": list((src.get("skills") or {name: rel}).values())})  # every skill its pin moves


def _user_items(item) -> list:
    """The Ext entries of one overlay `add` item; ExtError for a floating ref, an unpinned MCP server, an http URL, a
    missing license or why."""
    if not isinstance(item, dict):
        raise ExtError(f"ext.add: {item!r} is not an object")
    kind = item.get("kind")
    label = f"ext.add {kind or '?'} {item.get('name') or item.get('id') or '?'}"
    if kind not in KINDS:
        raise ExtError(f"{label}: kind must be one of {', '.join(KINDS)}")
    for key in ("license", "why"):
        if not str(item.get(key) or "").strip():
            raise ExtError(f"{label}: needs a {key}")
    meta = {"license": item["license"], "why": item["why"]}
    if kind == "plugin":
        agent, pid = item.get("agent"), str(item.get("id") or "")
        if agent not in AGENTS or not re.match(r"^[\w.][\w.\-]*@[\w.][\w.\-]*$", pid):
            raise ExtError(f"{label}: a plugin needs agent (claude or codex) and id name@marketplace (not starting "
                           f"with a dash)")
        return [_plugin(agent, pid, meta, "user", True)]
    name = str(item.get("name") or "")
    # never a word that reads as an option; and a name is a folder in the shared skills folder, so never `.`, `..`
    # or a hidden one, and ASCII: APFS ignores Unicode normalization, so two spellings of one name open one folder
    if not re.fullmatch(r"\w[\w.\-]*", name, re.ASCII):
        raise ExtError(f"{label}: needs a name of ASCII letters, digits, dot, dash or underscore that starts with a "
                       f"letter, digit or underscore (not a dot or a dash)")
    agents = item.get("agents") or list(AGENTS)
    if not set(agents) <= set(AGENTS):
        raise ExtError(f"{label}: agents must be claude and/or codex")
    if kind == "mcp":
        spec = {k: item[k] for k in ("command", "args", "url", "env") if k in item}
        return [_mcp(a, name, spec, meta, "user") for a in agents]
    repo, ref, path = str(item.get("repo") or ""), str(item.get("ref") or ""), str(item.get("path") or "")
    if not re.match(r"^[\w.\-]+/[\w.\-]+$", repo):
        raise ExtError(f"{label}: a skill needs repo owner/name")
    if not SHA_RE.match(ref):
        raise ExtError(f"{label}: a skill needs ref, a full 40-character commit SHA (not a tag, branch or short SHA)")
    if not path or path.startswith("/") or ".." in Path(path).parts:
        raise ExtError(f"{label}: a skill needs path, relative to the repository")
    src = {"repo": repo, "ref": ref, "license": item["license"], "why": item["why"]}
    return [_skill(a, name, src, path, "user") for a in agents]


def _devkits_skill_names() -> set:
    """The skill names devkit itself puts in the shared skills folder, which no overlay skill may take: the skills in
    devkit's own tree, and playwright-cli (the packages step installs it there)."""
    from . import setup
    return set(setup.local_skills(core.DEVKIT_HOME)) | {"playwright-cli"}


def catalog(t: dict, user: dict = None, groups=None) -> list:
    """Every extension devkit manages, after layering. `groups`: the skill groups this Mac installs ({"all"} for
    every group; None for every group too). Raises ExtError on an invalid entry."""
    user = {k: list((user or {}).get(k) or []) for k in ("add", "remove", "disable", "enable")}
    out = []
    for agent in AGENTS:
        conf = t.get(agent) or {}
        meta = conf.get("meta") or {}
        off = list(conf.get("disabled") or [])
        for pid in list(conf.get("plugins") or []) + [p for p in off if p not in (conf.get("plugins") or [])]:
            out.append(_plugin(agent, pid, meta.get(pid) or {}, "team", pid not in off))
        for name, spec in (conf.get("mcp") or {}).items():
            out.append(_mcp(agent, name, spec, meta.get(f"mcp:{name}") or {}, "team"))
    # one skill name is one folder in the shared skills directory for both agents: two sources with the same name
    # would replace each other's files (and the second would inherit what devkit trusts the first for, such as
    # impeccable's engine), so a name belongs to one source, whatever its group or agents; APFS ignores case, so
    # names are compared casefolded (Playwright-CLI is the playwright-cli folder)
    named = {}  # casefolded name -> (the name as skills.json spells it, its repository)
    for src in (t.get("skills") or {}).get("sources") or []:
        for name in src.get("skills") or {}:
            if name.casefold() in named:
                raise ExtError(f"skills.json: the skill {name} comes from both {named[name.casefold()][1]} and "
                               f"{src.get('repo')}; one name is one folder, so keep one source for it")
            named[name.casefold()] = (name, src.get("repo"))
    for src in (t.get("skills") or {}).get("sources") or []:
        g = src.get("group")
        if g and groups is not None and g not in groups and "all" not in groups:
            continue
        if not SHA_RE.match(str(src.get("ref") or "")):
            raise ExtError(f"skills.json {src.get('repo')}: ref must be a full 40-character commit SHA")
        for name, rel in (src.get("skills") or {}).items():
            for agent in src.get("agents") or AGENTS:
                out.append(_skill(agent, name, src, rel, "team"))
    retired = retired_ids(t)
    out = [e for e in out if e.id not in retired]
    required = {e.id for e in out if e.required}  # from the team layer, before an overlay entry can replace one
    added = [e for item in user["add"] for e in _user_items(item)]
    reserved = {n.casefold(): n for n in _devkits_skill_names()} if any(e.kind == "skill" for e in added) else {}
    mine = {}
    for e in added:
        if e.kind != "skill":
            continue
        key = e.name.casefold()
        if key in reserved:
            raise ExtError(f"ext.add skill {e.name}: devkit puts its own skill {reserved[key]} in that folder, and one "
                           f"name is one folder for both agents (in any case); give yours another name")
        if key in named:
            raise ExtError(f"ext.add skill {e.name}: the team's skill {named[key][0]} (from {named[key][1]}) has that "
                           f"name, and one name is one folder for both agents (in any case); give yours another name, "
                           f"or change the team entry on a branch of the devkit checkout (dev ext add --team)")
        if mine.setdefault(key, (e.name, e.source)) != (e.name, e.source) or \
                sum(1 for x in added if x.id == e.id) > 1:
            raise ExtError(f"ext.add skill {e.name}: the overlay names it twice; keep one entry")
    ids = {e.id for e in added}
    # a user entry replaces a team one with the same id (`dev ext add` refuses that; a hand-written overlay may), and
    # a required team entry stays required
    out = [e for e in out if e.id not in ids] + [Ext(**{**asdict(e), "required": True}) if e.id in required else e
                                                 for e in added]
    removed = set(user["remove"]) - required
    off, on = set(user["disable"]) - required, set(user["enable"])
    result = []
    for e in out:
        if e.id in removed:
            continue
        if e.id in off or e.id in on:
            e = Ext(**{**asdict(e), "enabled": e.id not in off})
        result.append(e)
    return result


# --------------------------------------------------------------------------- what is installed

def profile_catalog(t: dict, user: dict = None, groups=None) -> list:
    """Validated inventory with installation choices applied, retaining deselected entries."""
    from . import profiles
    user = user_layer() if user is None else user
    entries = catalog(t, user, groups)
    try:
        profiles.resolve(core.CFG)
    except ValueError as e:
        raise ExtError(str(e)) from e
    enabled = set(user.get("enable") or [])
    return [Ext(**{**asdict(e), "enabled": e.enabled and profiles.extension_selected(
        core.CFG, e.kind, e.name, e.agent, explicit=e.layer == "user" or e.id in enabled,
        required=e.required)}) for e in entries]


def mcp_inventory(agent: str, t: dict = None, user: dict = None) -> dict:
    """Validated ownership candidates by name, including removed or replaced specifications."""
    t = team() if t is None else t
    user = user_layer() if user is None else user
    entries = catalog(t, {}, None)
    try:
        entries += catalog(t, {**user, "remove": []}, None)
    except ExtError:
        pass  # an invalid overlay never establishes ownership
    candidates = {}
    for e in entries:
        if e.agent == agent and e.kind == "mcp":
            specs = candidates.setdefault(e.name, [])
            if e.spec not in specs:
                specs.append(dict(e.spec))
    return candidates


def skill_applicability(agent: str, groups=None) -> dict:
    """Known skill names mapped to their installation applicability; unknown task skills remain required."""
    t, user = team(), user_layer()
    base = catalog(t, {}, None)
    try:
        inventory = catalog(t, user, None)
        chosen = profile_catalog(t, user, skill_groups() if groups is None else groups)
    except ExtError:
        inventory = base
        chosen = profile_catalog(t, {}, skill_groups() if groups is None else groups)
    known = {e.name for e in base + inventory if e.agent == agent and e.kind == "skill"}
    on = {e.name for e in chosen if e.agent == agent and e.kind == "skill" and e.enabled}
    return {name: name in on for name in known}

def _read_json(path: Path):
    """An agent's JSON file (its settings, a repository's .claude/settings.json, its plugin records) -> its value
    (core.load_json), or None when it cannot be read: a session start reads them, and a repository's are a
    teammate's."""
    try:
        return core.load_json(path.read_text())
    except (OSError, ValueError):
        return None


def _version_key(v: str):
    return tuple(int(x) if x.isdigit() else -1 for x in re.split(r"[.\-+]", v))


def _toml_sections(text: str) -> dict:
    """The top-level `[a.b]` sections of a TOML file and their `key = value` lines (values as raw text). Enough for
    the plugin and MCP tables Codex writes; not a TOML parser."""
    out, cur = {}, None
    for ln in text.splitlines():
        s = ln.strip()
        m = re.match(r"^\[([^\[\]]+)\]\s*(?:#.*)?$", s)
        if m:
            cur = m.group(1).strip()
            out.setdefault(cur, {})
            continue
        m = re.match(r"^([A-Za-z0-9_\-\"]+)\s*=\s*(.+)$", s)
        if m and cur is not None:
            out[cur][m.group(1).strip('"')] = m.group(2).strip()
    return out


# Codex's MCP servers, read from the `mcp_servers` region of config.toml so that a form the reader does not know
# fails closed. TOML can write a server in many ways (dotted and quoted keys, inline tables, keys at the root or under
# `[mcp_servers]`, quoted names); the reader reads only the one-line `bare_key = value` lines under a
# `[mcp_servers.<name>]` header or its sub-tables, with a value JSON reads (a basic string, a number, true or false,
# an array of them) or a literal string. Every other line in the region is unread: one it can give to a server takes
# that server out of the app's; one it cannot (a multi-line string, a header or root key it cannot parse) takes them
# all. A server's digest is the raw text of its lines, so any change to them shows. On Python 3.11+ tomllib reads the
# file too, and a server it reads differently, or one only it sees, is unread as well.
_TOML_PART = r'(?:[A-Za-z0-9_-]+|"[^"\\\n]*"|\'[^\'\n]*\')'
_TOML_KEY = rf"{_TOML_PART}(?:[ \t]*\.[ \t]*{_TOML_PART})*"
_TOML_HEADER = re.compile(rf"^[ \t]*(\[\[?)[ \t]*({_TOML_KEY})[ \t]*(\]\]?)[ \t]*(?:#.*)?$")
_TOML_PAIR = re.compile(rf"^[ \t]*({_TOML_KEY})[ \t]*=[ \t]*(.*?)[ \t]*$")
_TOML_TAIL = re.compile(r"^[ \t]*(?:#.*)?$")
UNREAD_DETAIL = ("Codex's config.toml writes it in a form devkit does not read ({where}), so devkit cannot tell what "
                 "runs: write it as `codex mcp add` does, or remove it")


def _toml_parts(key: str) -> tuple:
    return tuple(p[1:-1] if p[:1] in "\"'" else p for p in re.findall(_TOML_PART, key))


def _toml_value(text: str):
    """A one-line value the reader reads, or _UNREAD."""
    m = re.match(r"^'([^'\n]*)'(.*)$", text)
    if m:
        return m.group(1) if _TOML_TAIL.match(m.group(2)) else _UNREAD
    try:
        v, end = json.JSONDecoder().raw_decode(text)  # where the value ends: a comment may follow it
        v = core.load_json(text[:end])  # nested deeper than core.JSON_MAX_DEPTH: a form the reader does not read
    except (ValueError, RecursionError, MemoryError):
        return _UNREAD
    plain = (lambda x: isinstance(x, (str, bool, int)) or (isinstance(x, float) and x == x and abs(x) != float("inf"))
             or (isinstance(x, list) and all(plain(y) for y in x)))
    return v if plain(v) and _TOML_TAIL.match(text[end:]) else _UNREAD


_UNREAD = object()


_DELIMS = ('"""', "'''")


def _string_end(s: str, delim: str, start: int) -> int:
    """The index just after the delimiter that closes a multi-line string in `s`, from `start` (a basic string's
    escapes skipped; up to two more quotes are its content), or -1."""
    i = start
    while i < len(s):
        if delim == '"""' and s[i] == "\\":
            i += 2
            continue
        if s.startswith(delim, i):
            e = i + 3
            while e < len(s) and e < i + 5 and s[e] == delim[0]:
                e += 1
            return e
        i += 1
    return -1


def _toml_owner(path):
    """Whom a line in table `path` belongs to: a server's name, "" for the region with no server (the root,
    `[mcp_servers]`, or after a header the reader cannot parse: path None), None for a table outside the region."""
    if path is None or len(path) < 2 and path in ((), ("mcp_servers",)):
        return ""
    return path[1] if path[0] == "mcp_servers" else None


def codex_mcp_servers(text: str) -> tuple:
    """-> ({name: {"table", "raw", "unread"}}, loose): each server's table as read, its raw lines and the lines of it
    the reader does not read ("line 12"), and the unread lines of the region no server owns."""
    servers, loose, cur, inside = {}, [], (), None
    srv = (lambda name: servers.setdefault(name, {"table": {}, "raw": [], "unread": []}))

    def unread(who, where, s):
        if who:
            srv(who)["raw"].append(s)
            srv(who)["unread"].append(where)
        elif who == "":
            loose.append(where)

    for n, ln in enumerate(text.splitlines(), 1):
        s, where = ln.strip(), f"line {n}"
        if inside:  # in a multi-line string: its lines belong to the key that opened it
            unread(inside[1], where, s)
            end = _string_end(s, inside[0], 0)
            if end >= 0:
                inside = None
                if any(d in s[end:] for d in _DELIMS):
                    loose.append(where)
                    cur = None
            continue
        if not s or s.startswith("#"):
            continue
        m = _TOML_PAIR.match(ln)
        if any(d in s for d in _DELIMS):
            value = m.group(2) if m else ""
            d = next((x for x in _DELIMS if value.startswith(x)), None)
            if not d:  # a delimiter inside another value, or in an array: where the string ends is not plain
                loose.append(where)
                cur = None
                continue
            who = _toml_owner(None if cur is None else cur + _toml_parts(m.group(1)))
            unread(who, where, s)
            end = _string_end(value, d, 3)
            if end < 0:
                inside = (d, who)
            elif any(x in value[end:] for x in _DELIMS):
                loose.append(where)
                cur = None
            continue
        if s.startswith("["):
            h = _TOML_HEADER.match(ln)
            if not h or len(h.group(1)) != len(h.group(3)):
                loose.append(where)  # a header the reader cannot parse may name the region
                cur = None
                continue
            cur = _toml_parts(h.group(2))
            who = _toml_owner(cur)
            if who:
                srv(who)["raw"].append(s)
                if h.group(1) == "[[" or "\"" in h.group(2) or "'" in h.group(2):
                    srv(who)["unread"].append(where)
                table = srv(who)["table"]
                for part in cur[2:]:  # a sub-table exists once its header does, as TOML reads it
                    table = table.setdefault(part, {}) if isinstance(table, dict) else None
            elif who == "" and h.group(1) == "[[":
                loose.append(where)
            continue
        if not m or cur is None:  # a value's continuation, or a line the reader does not know
            unread(_toml_owner(cur), where, s)
            continue
        key = _toml_parts(m.group(1))
        who = _toml_owner(cur + key)
        if not who:
            if who == "":
                loose.append(where)  # `mcp_servers = {…}`: an inline table of servers
            continue
        entry = srv(who)
        entry["raw"].append(s)
        value = _toml_value(m.group(2))
        table = entry["table"]
        for part in cur[2:]:
            table = table.setdefault(part, {}) if isinstance(table, dict) else None
        if len(cur) < 2 or len(key) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", m.group(1).strip()) \
                or value is _UNREAD or not isinstance(table, dict):
            entry["unread"].append(where)
            continue
        table[key[0]] = value
    _toml_check(text, servers, loose)
    return servers, loose


def _toml_check(text: str, servers: dict, loose: list):
    """On Python 3.11+, tomllib's reading of the region must match the line reader's."""
    try:
        import tomllib
    except ImportError:  # Python 3.9 and 3.10: the line reader alone, which fails closed
        return
    try:
        real = tomllib.loads(text).get("mcp_servers", {})
    except tomllib.TOMLDecodeError:
        loose.append("the file is not valid TOML")
        return
    except (RecursionError, MemoryError):  # a value nested past what tomllib can read: none of the region is read
        loose.append("the file nests a value too deep to read")
        return
    if not isinstance(real, dict):
        loose.append("mcp_servers is no table")
        return
    for name in set(real) - set(servers):
        loose.append(f"a server only TOML sees ({len(name)} characters)")
    for name, entry in servers.items():
        if not entry["unread"] and real.get(name) != entry["table"]:
            entry["unread"].append("TOML reads it differently")


def _args_version(args) -> str:
    for a in args or []:
        m = NPM_EXACT.match(str(a)) or PYPI_EXACT.match(str(a))
        if m:
            return m.group(2)
    return ""


def synced_plugins(h: Homes) -> dict:
    """The plugins Claude Code synced from the signed-in claude.ai account, by catalog id (`<name>@synced`): they load
    in every terminal session beside the installed ones, with their hooks and servers, and have no install record.
    Claude Code keeps one folder per account; its manifest.json lists what is on, each by its folder (`<name>`, or
    `<name>~g<generation>` after an update), and the plugin's own manifest has the name and version Claude Code
    shows. That record is not documented, so anything unexpected in it lists nothing."""
    account = (_read_json(h.claude_json) or {}).get("oauthAccount")
    ids = [account.get(k) for k in ("organizationUuid", "accountUuid")] if isinstance(account, dict) else []
    if not ids or not all(isinstance(i, str) and SYNCED_PART.match(i) for i in ids):
        return {}
    base = h.claude / "plugins" / "synced" / "_".join(ids)
    doc = _read_json(base / "manifest.json")
    entries = doc.get("plugins") if isinstance(doc, dict) else None
    settings = _read_json(h.claude / "settings.json")
    on = settings.get("enabledPlugins") if isinstance(settings, dict) else None
    on = on if isinstance(on, dict) else {}
    out = {}
    for e in entries if isinstance(entries, list) else []:
        folder = e.get("name") if isinstance(e, dict) else None
        if not isinstance(folder, str) or not SYNCED_PART.match(folder):
            continue
        updated = base / f"{folder}~g{e.get('generation')}"
        path = updated if updated.is_dir() else base / folder
        meta = _read_json(path / ".claude-plugin" / "plugin.json")
        name = meta.get("name") if isinstance(meta, dict) else None
        if isinstance(name, str) and SYNCED_PART.match(name):
            out[plugin_id("claude", f"{name}@synced")] = {
                "installed": True, "synced": True, "version": str(meta.get("version") or ""), "sha": "",
                "path": str(path), "enabled": on.get(f"{name}@synced")}
    return out


def official_market(h: Homes) -> str:
    """The folder of Claude Code's own copy of its official marketplace, or "" when Claude Code does not update that
    marketplace's plugins itself: another repository has the name, or auto-update is off for it or for all."""
    known = _read_json(h.claude / "plugins" / "known_marketplaces.json")
    entry = known.get(OFFICIAL_MARKET) if isinstance(known, dict) else None
    source = entry.get("source") if isinstance(entry, dict) else None
    if not isinstance(source, dict) or source.get("repo") != f"anthropics/{OFFICIAL_MARKET}":
        return ""
    settings = _read_json(h.claude / "settings.json")
    settings = settings if isinstance(settings, dict) else {}
    env = settings.get("env") if isinstance(settings.get("env"), dict) else {}
    if any(str(env.get(k) or "0") != "0" for k in AUTOUPDATE_OFF) and not env.get("FORCE_AUTOUPDATE_PLUGINS"):
        return ""
    declared = settings.get("extraKnownMarketplaces")
    declared = declared.get(OFFICIAL_MARKET) if isinstance(declared, dict) else None
    auto = next((d["autoUpdate"] for d in (declared, entry) if isinstance(d, dict) and "autoUpdate" in d), True)
    return str(h.claude / "plugins" / "marketplaces" / OFFICIAL_MARKET) if auto else ""


def _official_update(name: str, o: dict) -> bool:
    """Whether Claude Code's copy of its official marketplace has what is installed: the same files in the plugin's
    folder there, or, for a plugin kept in a repository of its own, the installed commit in the catalog."""
    if not o.get("market"):
        return False
    market = Path(o["market"])
    doc = _read_json(market / ".claude-plugin" / "marketplace.json")
    plugins = doc.get("plugins") if isinstance(doc, dict) else None
    entry = next((e for e in plugins if isinstance(e, dict) and e.get("name") == name), {}) \
        if isinstance(plugins, list) else {}
    source = entry.get("source")
    if isinstance(source, dict):
        return bool(o.get("sha")) and source.get("sha") == o["sha"]
    if not isinstance(source, str) or not source.startswith("./") or ".." in source.split("/"):
        return False
    theirs = market / source
    return theirs.is_dir() and content_digest(theirs) == content_digest(o["path"])


def _skill_names_in(folder: str) -> set:
    try:
        return {p.parent.name for p in Path(folder).glob("skills/*/SKILL.md")} if folder else set()
    except OSError:
        return set()


def twin_plugins(observed: dict) -> list:
    """[(copy, original, shared skills)]: two Claude Code plugins that are on and share two skills or more, at least
    half of the smaller one's. Each skill then loads twice, under two names. A synced plugin is the copy, since the
    account still gives it to chat and Cowork when it is off here."""
    on = {}
    for rid, o in observed.items():
        if rid.startswith("plugin:claude:") and o.get("installed") and o.get("enabled") is not False:
            names = _skill_names_in(o.get("path") or "")
            if names:
                on[rid.split(":", 2)[2]] = names
    out = []
    ids = sorted(on, key=lambda i: (not i.endswith("@synced"), i))
    for n, a in enumerate(ids):
        for b in ids[n + 1:]:
            shared = len(on[a] & on[b])
            if shared >= 2 and 2 * shared >= min(len(on[a]), len(on[b])):
                out.append((a, b, shared))
    return out


def observe(h: Homes = None) -> dict:
    """What is installed now, by catalog id: {"installed", "version", "sha", "enabled", "ref", "path"}; a skill folder
    devkit did not put in an agent's skills folder has "unmanaged", and a managed skill whose folder is not devkit's
    copy has "foreign"; a Codex plugin that Codex's last remembered answer names at its cached version has "remote"
    (codex_remote_file), and `app` "account" when Codex installs it by default for the account. Reads only files
    (the agents' and that answer), so it is fast and safe in a hook."""
    h = h or homes()
    out = {}
    inst = (_read_json(h.claude / "plugins" / "installed_plugins.json") or {}).get("plugins") or {}
    enabled = (_read_json(h.claude / "settings.json") or {}).get("enabledPlugins") or {}
    official = official_market(h)
    for pid, entries in inst.items():
        rows = [e for e in (entries if isinstance(entries, list) else []) if isinstance(e, dict)]
        e = next((x for x in rows if x.get("scope") == "user"), rows[0] if rows else None)
        if e:
            name, _, market = str(pid).partition("@")
            version = str(e.get("version") or "")
            path = str(e.get("installPath") or h.claude / "plugins" / "cache" / market / name / version)
            out[plugin_id("claude", pid)] = {"installed": True, "version": version,
                                             "sha": str(e.get("gitCommitSha") or ""), "path": path,
                                             "enabled": enabled.get(pid) if pid in enabled else None}
            if official and market == OFFICIAL_MARKET:
                out[plugin_id("claude", pid)]["market"] = official
    out.update(synced_plugins(h))
    for name, spec in ((_read_json(h.claude_json) or {}).get("mcpServers") or {}).items():
        spec = spec if isinstance(spec, dict) else {}
        out[f"mcp:claude:{name}"] = {"installed": True, "version": _args_version(spec.get("args")),
                                     "url": spec.get("url") or "", "command": str(spec.get("command") or "")}
    try:
        text = (h.codex / "config.toml").read_text()
    except (OSError, UnicodeDecodeError):
        text = ""
    toml = _toml_sections(text)
    cache = h.codex / "plugins" / "cache"
    remote, remote_current, remote_codex = _remote_answer()
    if cache.is_dir():
        for market in sorted(p for p in cache.iterdir() if p.is_dir()):
            for plug in sorted(p for p in market.iterdir() if p.is_dir()):
                versions = sorted((v.name for v in plug.iterdir() if v.is_dir()), key=_version_key)
                if not versions:
                    continue
                pid = f"{plug.name}@{market.name}"
                flag = (toml.get(f'plugins."{pid}"') or {}).get("enabled")
                o = {"installed": True, "version": versions[-1], "sha": "", "path": str(plug / versions[-1]),
                     "enabled": None if flag is None else flag == "true"}
                if market.name == RUNTIME:
                    o["app"] = "record"  # the app downloads it, so only dev install's record vouches for it
                elif market.name == BUNDLED and _bundled(h.apps, plug.name):
                    # the app copies its bundled plugin into the cache, so a copy of the bundle's files vouches
                    # for itself; one the app rewrote, or anyone changed, only once dev install recorded it
                    o["app"] = "bundle" if _bundle_copy(h.apps, plug.name, plug / versions[-1]) else "record"
                said = remote.get(pid)
                if isinstance(said, dict) and str(said.get("version") or "") == versions[-1]:
                    # Codex's own answer names this plugin at this version as one of its remote catalog
                    o["remote"] = {"policy": str(said.get("install_policy") or ""), "current": remote_current,
                                   "codex": remote_codex}
                    if o["remote"]["policy"] == INSTALLED_BY_DEFAULT and "app" not in o:
                        o["app"] = "account"
                out[plugin_id("codex", pid)] = o
    servers, loose = codex_mcp_servers(text)
    for name, entry in servers.items():
        tbl = entry["table"]
        args = tbl.get("args") if isinstance(tbl.get("args"), list) else []
        cmd = tbl.get("command") if isinstance(tbl.get("command"), str) else ""
        url = tbl.get("url") if isinstance(tbl.get("url"), str) else ""
        o = {"installed": True, "version": _args_version(args), "url": url, "command": cmd,
             "args": [str(a) for a in args],
             "spec": "sha256:" + hashlib.sha256("\n".join(entry["raw"]).encode()).hexdigest()}
        env = tbl.get("env") if isinstance(tbl.get("env"), dict) else {}
        passed = tbl.get("env_vars") if isinstance(tbl.get("env_vars"), list) else []  # taken from Codex's own
        if entry["unread"]:
            o["unread"] = entry["unread"][0]
        elif not loose and _app_server(cmd, set(env) | {str(v) for v in passed}, h.apps):
            o["app"] = "record"  # only dev install's record of its table vouches for it
        out[f"mcp:codex:{name}"] = o
    if loose:  # a line no server owns could change any of them, so none is the app's, and the file is drift
        out[CONFIG_ROW] = {"installed": True, "version": "", "url": "", "command": "", "unread": loose[0]}
    skill_homes = (("claude", h.claude / "skills"), ("codex", h.agents_skills))
    if h.skills_share.is_dir():
        for d in sorted(p for p in h.skills_share.iterdir() if p.is_dir()):
            try:
                first = (d / ".devkit-source").read_text().split()
            except OSError:
                continue
            repo, _, ref = first[0].rpartition("@") if first else ("", "", "")
            for agent, home in skill_homes:
                linked = (home / d.name / "SKILL.md").exists()
                o = {"installed": linked, "ref": ref, "repo": repo}
                if linked and os.path.realpath(home / d.name) != os.path.realpath(d):
                    o["foreign"] = True  # the agent loads another folder under devkit's skill name
                    o["path"] = os.path.realpath(home / d.name)
                out[f"skill:{agent}:{d.name}"] = o
    share = os.path.realpath(h.skills_share) + os.sep
    for agent, home in skill_homes:  # skill folders devkit did not put there
        try:
            entries = sorted(home.iterdir()) if home.is_dir() else []
        except OSError:
            entries = []
        for p in entries:
            sid = f"skill:{agent}:{p.name}"
            if sid in out or not (p / "SKILL.md").exists():
                continue
            if (os.path.realpath(p) + os.sep).startswith(share):
                continue  # devkit's own folder, such as playwright-cli from the packages step
            out[sid] = {"installed": True, "unmanaged": True, "path": str(p)}
    return out


# What the agents write into a plugin's folder while they run: left out of its digest. A runtime file outside these
# names is a change.
RUNTIME_FILES = frozenset({".in_use", ".orphaned_at", "__pycache__", ".DS_Store"})


def content_digest(path) -> str:
    """sha256 of a plugin's install folder (every file's relative path and bytes, every link's target, in a fixed
    order; RUNTIME_FILES left out), so the lock does not rest on version and SHA fields an agent can rewrite. '' when
    the folder is missing."""
    root = Path(path)
    if not root.is_dir():
        return ""
    h = hashlib.sha256()
    for dp, dns, fns in os.walk(root):
        keep = []
        for name in sorted(dns):
            p = Path(dp, name)
            if name in RUNTIME_FILES:
                continue
            if p.is_symlink():  # os.walk does not enter it: its target is the content
                h.update(f"{p.relative_to(root).as_posix()} L {os.readlink(p)}\n".encode())
            else:
                keep.append(name)
        dns[:] = keep
        for name in sorted(fns):
            if name in RUNTIME_FILES:
                continue
            p = Path(dp, name)
            rel = p.relative_to(root).as_posix()
            try:
                body = f"L {os.readlink(p)}" if p.is_symlink() else f"F {hashlib.sha256(p.read_bytes()).hexdigest()}"
            except OSError as e:
                body = f"E {type(e).__name__}"
            h.update(f"{rel} {body}\n".encode())
    return "sha256:" + h.hexdigest()


def _folder_stamp(path) -> str:
    """A cheap mark of a folder's state: each file's path, size, dates and inode, nothing read. The change date (ctime)
    is the system's own, so an edit that puts back the size and the modification date still changes the mark."""
    root, h = Path(path), hashlib.sha256()
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in RUNTIME_FILES)
        for name in sorted(fns) + dns:
            if name in RUNTIME_FILES:
                continue
            p = Path(dp, name)
            try:
                s = p.lstat()
                mark = "dir" if name in dns and not p.is_symlink() else \
                    f"{s.st_mode} {s.st_size} {s.st_mtime_ns} {s.st_ctime_ns} {s.st_ino}"
            except OSError as e:
                mark = type(e).__name__
            h.update(f"{p.relative_to(root).as_posix()} {mark}\n".encode())
    return h.hexdigest()


def read_lock(path: Path = None) -> dict:
    doc = _read_json(path or lock_file())
    return doc if isinstance(doc, dict) else {}


# --------------------------------------------------------------------------- status rows

def _row(e: Ext, layer: str = None) -> dict:
    r = asdict(e)
    r.pop("spec", None)
    r["layer"] = layer or e.layer
    return r


# What ships with the Codex app, listed with layer `agent`. Agents can write Codex's plugin cache and its
# config.toml, so a folder name, a path prefix or a program's place in the bundle proves nothing. observe() marks an
# entry `app` when the app may vouch for it: `bundle` for a cached plugin of its bundled marketplace whose files are
# all byte-equal to the bundle's, which needs nothing more; `record` for a plugin of its runtime marketplace,
# a bundled plugin the app rewrote, and an MCP server that runs from the bundle's Resources with no interpreter and no
# environment that loads other code: those count as the app's only once `dev install` recorded them, and it names
# each the first time. The record holds a version and file digest, or a server's raw text, so a later change is drift.
# A server written in a form the reader does not read is never the app's. Claude Code ships none.
BUNDLED, RUNTIME = "openai-bundled", "openai-primary-runtime"
OFFICIAL_MARKET = "claude-plugins-official"  # Anthropic's: Claude Code updates its plugins itself by default
AUTOUPDATE_OFF = ("DISABLE_UPDATES", "DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
SYNCED_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # an account id or a plugin name: one folder name
CONFIG_ROW = "mcp:codex:(config.toml)"  # what no server owns in config.toml's mcp_servers region
# programs that run whatever code their arguments, input or environment name: never the app's own server
APP_INTERPRETERS = re.compile(r"^(?:node(?:js)?[\d.]*|bun|deno|python[\d.]*w?|ruby|perl[\d.]*|php|lua|osascript|env|"
                              r"corepack|npx|npm|pnpm|yarn|uvx?|codex|claude|(?:ba|z|da|k|c|tc|fi)?sh)$", re.I)
OUTSIDE_DETAIL = {"plugin": "installed, but not in devkit's catalog: dev ext add it, or remove it",
                  "mcp": "an MCP server devkit does not manage: dev ext add it, or remove it",
                  "skill": "a skill folder devkit did not put there: dev ext add it, or remove the folder"}


def _bundle_dirs(apps, name: str) -> list:
    if name in ("", ".", "..") or "/" in name:
        return []
    dirs = (Path(app) / "Contents" / "Resources" / "plugins" / BUNDLED / "plugins" / name for app in apps)
    return [d for d in dirs if d.is_dir()]


def _bundled(apps, name: str) -> bool:
    """The app bundle itself holds the bundled marketplace's plugin `name`."""
    return bool(_bundle_dirs(apps, name))


def _bundle_copy(apps, name: str, path) -> bool:
    """The cached plugin at `path` is a copy of the bundle's plugin `name`: it holds at least one file, every
    entry in it is a regular file (no link), and each is byte-equal to the bundle's file at the same path (the app
    copies a subset). Sizes first, so a changed file costs no read."""
    root = Path(path)
    files = []
    for dp, dns, fns in os.walk(root):
        for d in dns:
            if Path(dp, d).is_symlink():
                return False
        for f in fns:
            p = Path(dp, f)
            if p.is_symlink() or not p.is_file():
                return False
            files.append(p.relative_to(root))
    if not files:
        return False
    for src in _bundle_dirs(apps, name):
        pairs = [(root / rel, src / rel) for rel in files]
        try:
            if all(b.is_file() and a.stat().st_size == b.stat().st_size for a, b in pairs) and \
                    all(a.read_bytes() == b.read_bytes() for a, b in pairs):
                return True
        except OSError:
            continue
    return False


def _app_server(cmd: str, env_keys, apps) -> bool:
    """An MCP server the app runs from its own bundle: the command, resolved (links, `..`), is a file in the
    bundle's Resources (Contents/MacOS holds the Electron binary, which runs as node); it is no interpreter, agent or
    package runner, whose arguments say what runs; and its environment loads no other code."""
    if not os.path.isabs(cmd):
        return False
    real = os.path.realpath(cmd)
    if any(APP_INTERPRETERS.match(os.path.basename(p)) for p in (cmd, real)):
        return False
    if any(CODE_ENV.match(k) or k.upper() == "ELECTRON_RUN_AS_NODE" for k in env_keys):
        return False
    return os.path.isfile(real) and any(
        real.startswith(os.path.realpath(Path(app) / "Contents" / "Resources") + os.sep) for app in apps)


def _app_drift(o: dict, lk: dict) -> list:
    """What changed in an entry that ships with the app since `dev install` recorded it (none before it did)."""
    if not lk:
        return []
    if "spec" in o:
        return [] if lk.get("spec") == o["spec"] else [
            {"kind": "changed", "detail": "its command, arguments or environment changed outside devkit"}]
    if lk.get("version") != o.get("version"):
        return [{"kind": "changed", "detail": f"{_vs(lk)} → {_vs(o)} outside devkit", "from": _vs(lk), "to": _vs(o)}]
    if o.get("path") and content_digest(o["path"]) != lk.get("digest"):
        return [{"kind": "changed", "detail": f"the files of {_vs(o)} changed outside devkit (same version)",
                 "from": _vs(lk), "to": _vs(o)}]
    return []


def _project_value(v) -> tuple:
    """(on, file) of one project setting: project_plugins() gives {"on", "file"}; a plain bool is the shared file."""
    if isinstance(v, dict):
        return bool(v.get("on")), str(v.get("file") or ".claude/settings.json")
    return bool(v), ".claude/settings.json"


def _extra_row(rid: str, layer: str, why: str, state: str, o: dict, enabled: bool, drift: list) -> dict:
    """A row for an entry outside the catalog: retired, installed outside devkit, or enabled by a project."""
    kind, agent, name = rid.split(":", 2)
    return {"id": rid, "kind": kind, "agent": agent, "name": name.partition("@")[0], "source": name.partition("@")[2],
            "pin": "", "pin_kind": "", "license": "", "why": why, "layer": layer, "required": False,
            "enabled": enabled, "group": "", "upstream": "", "state": state, "version": str(o.get("version") or ""),
            "sha": str(o.get("sha") or ""), "locked": None, "drift": drift}


def status(cat: list, observed: dict, lock: dict = None, project: dict = None, retired=(),
           managed: dict = None) -> list:
    """One row per catalog entry, plus retired entries still installed, entries installed outside the catalog (both
    agents: plugins, MCP servers and skill folders), what ships with the agent's app, and project-enabled plugins
    outside the catalog. Each row has `state`, `enabled` (after the managed and project layers), `version`, `sha` and
    `drift` (kinds: missing, pin, changed, enabled, required-off, retired, not-in-catalog). `project`:
    project_plugins(); `managed`: the managed-settings lock's enabledPlugins, which a project cannot override."""
    lock, project, managed = lock or {}, project or {}, managed or {}
    rows = []
    for e in cat:
        o = observed.get(e.id) or {}
        r = _row(e)
        installed = bool(o.get("installed"))
        r["state"] = STATE_WORD[e.kind] if installed else "missing"
        r["version"], r["sha"] = str(o.get("version") or ""), str(o.get("sha") or "")
        lk = lock.get(e.id) or {}
        r["locked"] = {"version": lk.get("version", ""), "sha": lk.get("sha", "")} if lk else None
        drift = []
        if not installed and e.enabled:
            drift.append({"kind": "missing", "detail": f"not {STATE_WORD[e.kind]}"})
        if installed and e.kind == "skill" and o.get("ref") and o["ref"] != e.pin:
            drift.append({"kind": "pin", "detail": f"{o['ref'][:8]} installed, {e.pin[:8]} pinned"})
        if installed and e.kind == "skill" and o.get("foreign"):
            drift.append({"kind": "changed", "detail": "the agent's folder for it is not devkit's copy: dev install "
                                                       "links it again"})
        if installed and e.kind == "mcp" and e.pin_kind == "version" and o.get("version") and o["version"] != e.pin:
            drift.append({"kind": "pin", "detail": f"{o['version']} installed, {e.pin} pinned"})
        if installed and o.get("unread"):  # devkit cannot tell what runs
            drift.append({"kind": "changed", "detail": UNREAD_DETAIL.format(where=o["unread"])})
        if installed and e.pin_kind == "observed" and lk:
            if (lk.get("version"), lk.get("sha") or r["sha"]) != (r["version"], r["sha"]):
                drift.append(_kept_current(lk, o) if o.get("remote") or _official_update(e.name, o) else
                             {"kind": "changed", "detail": f"{_vs(lk)} → {_vs(r)} outside devkit",
                              "from": _vs(lk), "to": _vs(r)})
            elif lk.get("digest") and "path" in o and content_digest(o["path"]) != lk["digest"]:
                drift.append({"kind": "changed", "detail": f"the files of {_vs(r)} changed outside devkit (same "
                                                           f"version and SHA)", "from": _vs(lk), "to": _vs(r)})
        if installed and e.kind == "plugin" and o.get("enabled") is not None and bool(o["enabled"]) != e.enabled:
            drift.append({"kind": "enabled", "detail": f"{'on' if o['enabled'] else 'off'} in the agent's settings, "
                                                       f"{'on' if e.enabled else 'off'} in devkit's"})
        on, where = e.enabled, ""
        pid = e.spec.get("id") if e.agent == "claude" and e.kind == "plugin" else None
        if pid in managed:
            on, r["layer_on"] = bool(managed[pid]), "managed"
        elif pid in project:  # the project's own value, from the file that sets it
            on, where = _project_value(project[pid])
            r["layer_on"] = "project"
        if e.required and not installed:
            drift.append({"kind": "required-off", "detail": "required, but not installed"})
        elif e.required and not on:
            drift.append({"kind": "required-off", "detail": f"required, but off in this project's {where}" if where
                          else "required, but off"})
        elif e.required and o.get("enabled") is False:
            drift.append({"kind": "required-off", "detail": "required, but off in the agent's settings"})
        r["enabled"] = on
        r["drift"] = drift
        rows.append(r)
    listed = {e.id for e in cat}
    for rid in sorted(set(retired) - listed):
        o = observed.get(rid) or {}
        if o.get("installed"):
            rows.append(_extra_row(rid, "retired", "retired from devkit's defaults",
                                   STATE_WORD.get(rid.split(":")[0], "installed"), o, False,
                                   [{"kind": "retired", "detail": "still installed: dev install removes it"}]))
            listed.add(rid)
    for rid in sorted(observed):  # what is installed outside the catalog
        o = observed[rid]
        if rid in listed or not o.get("installed") or rid.count(":") < 2:
            continue
        kind, agent, name = rid.split(":", 2)
        if kind not in OUTSIDE_DETAIL or (kind == "skill" and not o.get("unmanaged")):
            continue  # a managed skill of a group this Mac does not install: the skills step's business
        if o.get("synced"):  # turned on for the person's own claude.ai account: shown, never asked about
            rows.append(_extra_row(rid, "account", "synced from your claude.ai account; turn it off there, or here "
                                                   f"with claude plugin disable {name}", "synced", o,
                                   o.get("enabled") is not False, []))
            listed.add(rid)
            continue
        app, lk = (o.get("app") if agent == "codex" else ""), lock.get(rid)
        if app == "account":  # Codex's own answer: installed by default for the account, at this very version
            rows.append(_extra_row(rid, "agent", "installed by default for the ChatGPT account", STATE_WORD[kind], o,
                                   o.get("enabled") is not False,
                                   [_kept_current(lk, o)] if lk and lk.get("version") != o.get("version") else []))
        elif app == "bundle" or (app and lk):  # what the bundle's own files or dev install's record vouch for
            rows.append(_extra_row(rid, "agent", f"ships with the {agent} app", STATE_WORD[kind], o,
                                   o.get("enabled") is not False, _app_drift(o, lk)))
        else:
            detail = UNREAD_DETAIL.format(where=o["unread"]) if o.get("unread") else OUTSIDE_DETAIL[kind]
            rows.append(_extra_row(rid, "outside", "installed outside devkit", STATE_WORD[kind], o,
                                   o.get("enabled") is not False, [{"kind": "not-in-catalog", "detail": detail}]))
        listed.add(rid)
    for pid, v in sorted(project.items()):
        rid = plugin_id("claude", pid)
        on, where = _project_value(v)
        if on and rid not in listed:
            rows.append(_extra_row(rid, "project", f"enabled by this project's {where}", "project", {}, True,
                                   [{"kind": "not-in-catalog", "detail": f"this project's {where} enables a plugin "
                                                                         f"devkit does not manage"}]))
    return rows


def _vs(d: dict) -> str:
    v, s = str(d.get("version") or ""), str(d.get("sha") or "")[:7]
    return " ".join(x for x in (v, s) if x) or "?"


def _kept_current(lk: dict, o: dict) -> dict:
    """The drift of a plugin its agent updated itself: a remote catalog plugin of Codex, at the version Codex's own
    answer names, or one of Claude Code's official marketplace (_official_update). A change to review before
    accepting it (dev ext update --apply), not a fault. A Codex one is unchecked when Codex's newest answer could not
    reach the remote catalog."""
    remote = o.get("remote") or {}
    if not remote and o.get("market"):
        return {"kind": "kept-current", "detail": f"{_vs(lk)} → {_vs(o)}, kept current by Claude Code; review before "
                                                  f"accepting", "from": _vs(lk), "to": _vs(o)}
    how = KEPT_CURRENT + "; review before accepting" if remote.get("current") else f"not checked: {UNREACHABLE}"
    m = re.match(r"(\d+)\.(\d+)", str(remote.get("codex") or ""))
    if m and (int(m.group(1)), int(m.group(2))) < CODEX_SIGNED_REMOTE:
        how += (f"; Codex {remote['codex']} installs remote plugins without a signature check (0.174 and later "
                f"check it): brew upgrade --cask codex")
    return {"kind": "kept-current", "detail": f"{_vs(lk)} → {_vs(o)}, {how}", "from": _vs(lk), "to": _vs(o)}


def pin_text(r: dict) -> str:
    """The PIN column: the pin kind and what it fixes; ⚠ for what devkit cannot pin."""
    k = r.get("pin_kind")
    if k == "sha":
        return f"sha {str(r.get('pin'))[:8]}"
    if k == "version":
        return f"version {r.get('pin')}"
    if k == "url":
        return f"⚠ url {urlparse(str(r.get('pin'))).hostname or r.get('pin')}"
    if k == "observed":
        lk = r.get("locked") or {}
        seen = _vs(lk) if lk else _vs(r)
        return f"⚠ observed {seen}" if seen != "?" else "⚠ observed (not installed)"
    if k == "local":
        return f"local {r.get('pin')}"
    return "-"


PROJECT_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")  # the later one wins, as in Claude Code


def project_plugins(cwd: str = None) -> dict:
    """`enabledPlugins` of the project's own Claude settings (the shared .claude/settings.json and the personal
    .claude/settings.local.json, which wins) -> {name@marketplace: {"on", "file"}}."""
    try:
        top = core.gitout(cwd or os.getcwd(), "rev-parse", "--show-toplevel")
    except OSError:  # the folder was removed
        top = ""
    if not top:
        return {}
    out = {}
    for rel in PROJECT_SETTINGS:
        doc = _read_json(Path(top) / rel)
        ep = doc.get("enabledPlugins") if isinstance(doc, dict) else None
        for k, v in (ep.items() if isinstance(ep, dict) else ()):
            if isinstance(k, str):
                out[k] = {"on": bool(v), "file": rel}
    return out


def managed_plugins() -> dict:
    """`enabledPlugins` of devkit's managed-settings drop-in (`dev config lock`, root-owned): what no project or user
    setting overrides. {} when the lock is off."""
    from . import policy
    doc = _read_json(policy.MANAGED_FILE)
    ep = doc.get("enabledPlugins") if isinstance(doc, dict) else None
    return {k: bool(v) for k, v in ep.items() if isinstance(k, str)} if isinstance(ep, dict) else {}


# --------------------------------------------------------------------------- plan and apply

def _retire_argv(rid: str) -> list:
    kind, agent, name = rid.split(":", 2)
    if kind == "plugin":
        return ["claude", "plugin", "uninstall", name, "-s", "user"] if agent == "claude" else \
            ["codex", "plugin", "remove", name]
    if kind == "mcp":
        return ["claude", "mcp", "remove", "-s", "user", name] if agent == "claude" else \
            ["codex", "mcp", "remove", name]
    return []  # a skill: the skills step unlinks what it no longer manages


def plan(cat: list, observed: dict, retired=()) -> list:
    """(verb, id, argv) to bring this machine to the catalog: each retired entry that is still installed and that no
    overlay keeps."""
    keep = {e.id for e in cat}
    acts = []
    for rid in sorted(set(retired) - keep):
        argv = _retire_argv(rid)
        if argv and (observed.get(rid) or {}).get("installed"):
            acts.append(("retire", rid, argv))
    return acts


def apply(actions: list, run, audit=None, lock_path: Path = None) -> list:
    """Run each planned command (`run(argv, timeout)` -> (rc, out, err)), write one `ext.<verb>` audit record per
    entry and drop retired entries from the lock. -> (ok, message) per action."""
    if audit is None:
        from . import audit as _audit
        audit = _audit.record
    msgs, gone = [], []
    for verb, eid, argv in actions:
        rc, out, err = run(argv, timeout=300)
        ok = rc == 0
        command_digest = hashlib.sha256(json.dumps(argv, ensure_ascii=True).encode()).hexdigest()
        result_digest = hashlib.sha256(json.dumps([rc, out, err], ensure_ascii=True).encode()).hexdigest()
        detail = f"command sha256:{command_digest}; result sha256:{result_digest}"
        audit(f"ext.{verb}", eid, detail, "ok" if ok else f"exit {rc}")
        msgs.append((ok, f"{verb} {eid}" + ("" if ok else f" failed (exit {rc}); check the provider's permissions "
                                           "and extension configuration, then retry")))
        if ok and verb == "retire":
            gone.append(eid)
    if gone:
        def drop(doc):
            for i in gone:
                doc.pop(i, None)
        _edit_lock(drop, lock_path)
    return msgs


def retire(agent: str, run, h: Homes = None, t: dict = None, user: dict = None) -> list:
    """`dev install`: uninstall this agent's retired entries that are still installed and that no overlay keeps.
    -> apply()'s (ok, message) list."""
    t = team() if t is None else t
    cat = catalog(t, user_layer() if user is None else user, None)
    acts = [a for a in plan(cat, observe(h), retired_ids(t)) if a[1].split(":")[1] == agent]
    return apply(acts, run)


def retired_plugin_keys(agent: str = "claude", t: dict = None, user: dict = None) -> set:
    """The `name@marketplace` keys of this agent's retired plugins that no overlay keeps: `enabledPlugins` drops
    them."""
    t = team() if t is None else t
    try:
        keep = {e.id for e in catalog(t, user_layer() if user is None else user, None)}
    except ExtError:  # an invalid overlay keeps nothing; settings are still written (dev config repair)
        keep = set()
    return {r.split(":", 2)[2] for r in retired_ids(t) - keep if r.startswith(f"plugin:{agent}:")}


def _edit_lock(fn, path: Path = None, errors: list = None) -> bool:
    """Change the lock under devkit's state lock; `fn` edits the document in place. -> False when the lock is busy or
    does not parse, so nothing was written; `errors` gets (the file, the error) for `_list_failure`."""
    from . import state
    try:
        state.update(path or lock_file(), fn, indent=2)
    except state.StateBusy as e:
        if errors is not None:
            errors.append((path or lock_file(), e))
        return False
    return True


EX_TEMPFAIL = 75  # sysexits.h: a temporary failure; the same command may work when run again
_EXIT_RANK = {0: 0, EX_TEMPFAIL: 1, 1: 2, 2: 3}  # what the developer must do, least to most: retry, fix, repair


def _worse(rc: int, code: int) -> int:
    """Of two exit codes, the one that asks more of the developer: a repair (2) outranks a failure (1), and both
    outrank a retry (EX_TEMPFAIL), so a command whose items failed in several ways says "run it again" only when
    running it again is all that is needed."""
    return code if _EXIT_RANK.get(code, 3) > _EXIT_RANK.get(rc, 3) else rc


def _list_failure(e, path, again: str) -> tuple:
    """(exit code, reason, fix) for a lock or acceptance list devkit could not write, shared by `dev ext update
    --apply` and `dev ext ack`, so the exit code tells a retry from a repair: another devkit process holding its lock
    is a retry (EX_TEMPFAIL, run `again` in a moment); a file that does not parse, is unsafe, too large or cannot be
    written needs a repair first (2). The error's class tells them apart (state.StateHeld is the retry), never its
    words. `again` is the command to run again."""
    from . import state
    name, text = core.tilde(path), str(e)
    if isinstance(e, state.StateHeld):
        return EX_TEMPFAIL, f"{name} is busy (another dev command writes it)", f"Run {again} again in a moment"
    if isinstance(e, state.StateCorrupt) or "does not parse" in text:
        return 2, f"{name} does not parse", (f"Look at it, repair it to a JSON object or move it aside (dev mv "
                                             f"{name} {name}.unreadable; dev audit --action ext.accept keeps what it "
                                             f"listed), then run {again}")
    if isinstance(e, OSError):
        return 2, f"{name} could not be written ({e.strerror or text})", (f"Free disk space or fix the file's "
                                                                           f"permissions, then run {again}")
    return 2, f"{name} is refused ({text})", (f"Make it a regular file you own, or move it aside, then run {again}")



# --------------------------------------------------------------------------- lock and drift (step 3)

REPORTED = ("changed", "kept-current", "pin", "required-off", "enabled", "retired",
            "not-in-catalog")  # `missing`: doctor's own checks


def drift_seen_file() -> Path:
    return core.STATE / "ext-drift.json"


def record_lock(agent: str, h: Homes = None, by: str = "dev install", t: dict = None, user: dict = None,
                path: Path = None, only: set = None, accept: bool = True, errors: list = None) -> int:
    """`dev install` and `dev ext update --apply`: record what this agent's vendor marketplace plugins, and what ships
    with its app, are now (or only the ids in `only`): version, SHA and a digest of their files; for an MCP
    server, a digest of its table. A later change outside devkit shows as drift. With `accept=False`, changes and
    first app records are left as drift. Each acceptance is audited and listed at session start and in `dev status`
    until `dev ext ack` acknowledges it. -> how many were recorded; `errors` gets (the file, the error) of a lock
    or acceptance list that could not be written (`_list_failure`)."""
    now = int(time.time())
    rows = _lockable(agent, h, t, user, only)
    count, accepted = [0], []

    def put(doc):
        writes = []  # (eid, new record, the acceptance's text or "")
        for eid, o in rows.items():
            new = {"pin": "observed", "version": o.get("version", ""), "sha": o.get("sha", ""),
                   "digest": content_digest(o["path"]) if o.get("path") else "", "at": now, "by": by}
            if "spec" in o:
                new["spec"] = o["spec"]
            lk = doc.get(eid)
            change = _lock_change(lk, new) if lk else ""
            first_app = bool(o.get("app") and not lk)
            what = f"{_app_line(agent, eid, o)}; first record by {by}" if first_app else \
                f"{_what(agent, eid, o)}{':' if 'spec' in o else ''} {change}; accepted by {by}" if change else ""
            writes.append((eid, new, what))
        if not accept:
            writes = [(eid, new, what) for eid, new, what in writes if not what]
        accepted[:] = [(eid, what) for eid, _, what in writes if what]
        # the acceptance list first, while the lock is held: an acceptance it cannot list is no acceptance (fail
        # closed), so the change stays as drift
        listed = _note_accepted(accepted, now, by, path, errors) if accepted else True
        for eid, new, what in writes:
            if what and not listed:
                continue
            doc[eid] = new
            count[0] += 1
    if not _edit_lock(put, path, errors):
        return 0
    return count[0]


def accepted_file(lock: Path = None) -> Path:
    """The acceptance list, next to the lock it belongs to (a temporary lock keeps its own list)."""
    return (lock or lock_file()).with_name("ext-accepted.json")


def _tty() -> str:
    for fd in (0, 1, 2):
        try:
            return os.ttyname(fd)
        except OSError:
            continue
    return ""


def _parents(limit: int = 8) -> list:
    """The parent processes' command lines, nearest first, each cut to 80 characters; [] when `ps` gives none."""
    try:
        chain = core._ancestry() or []
    except Exception:
        chain = []
    return [c if len(c) <= 80 else c[:79] + "…" for c in chain[:limit]]


def _note_accepted(items: list, now: int, by: str, lock: Path = None, errors: list = None) -> bool:
    """Add each accepted entry to the acceptance list and write one `ext.accept` audit record for it, with the
    terminal and the parent processes it was accepted from. Each entry names its record by an id
    reserved before the list is written, and the records are written only after the list is, so a list that cannot
    be written leaves the refusal alone in the trail. -> False when the list is busy, does not parse or cannot be
    written: then nothing is accepted, the refusal is audited, and `errors` gets (the list, the error)."""
    from . import audit, state
    tty, parents, terminal = _tty(), _parents(), core.set_by_developer()
    where = f"tty {tty or 'none'}; parents: {' ← '.join(parents) or 'unknown'}"
    if lock and Path(lock) != lock_file():
        where += f"; lock {lock}"
    ids = [audit.reserve_id() for _ in items]

    def add(doc):
        out = [{"id": eid, "what": what, "at": now, "by": by, "tty": tty, "parents": parents, "terminal": terminal,
                "record": rid} for (eid, what), rid in zip(items, ids)]
        # never trimmed: a flood of acceptances must not push an earlier one out of the developer's sight
        doc["pending"] = list(doc.get("pending") or []) + out
    try:
        state.update(accepted_file(lock), add, indent=1)
    except (state.StateBusy, OSError) as e:  # busy, unparsable, or not writable (a full disk): fail closed
        if errors is not None:
            errors.append((accepted_file(lock), e))
        for eid, what in items:
            audit.record("ext.accept", eid, f"{what}; not accepted: the acceptance list could not be written ({e}), "
                                            f"so it stays as drift; {where}", "refused")
        return False
    for (eid, what), rid in zip(items, ids):
        audit.record("ext.accept", eid, f"{what}; {where}", "accepted", reserved_id=rid)
    try:  # the developer sees it now, on the desktop, not only at the next session start: a security notice, which
        # DEVKIT_NO_NOTIFY and progress.notify do not turn off (an agent can set either)
        from . import progress
        more = f" (and {len(items) - 1} more)" if len(items) > 1 else ""
        progress.notify("extension accepted", f"{_shown(items[0][1])}{more}; tty {_shown(tty, 40) or 'none'}. "
                                              f"Not you? dev audit --action ext.accept", security=True)
    except Exception:
        pass
    return True


def pending_acceptances(lock: Path = None) -> list:
    """What was accepted since the developer last acknowledged (`dev ext ack`), oldest first."""
    doc = _read_json(accepted_file(lock))
    items = doc.get("pending") if isinstance(doc, dict) else None
    return [p for p in items or [] if isinstance(p, dict) and p.get("id")]


# Unicode's Default_Ignorable_Code_Point ranges (DerivedCoreProperties.txt): characters that render as nothing, such
# as the variation selectors, the combining grapheme joiner, the Hangul fillers and the tag characters
_IGNORABLE = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
              (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
              (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
              (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
_IGNORABLE_RE = re.compile("[" + "".join(f"{re.escape(chr(a))}-{re.escape(chr(b))}" for a, b in _IGNORABLE) + "]")


def _shown(text, width: int = 100) -> str:
    """One entry as the session line, `dev status` and the desktop notice show it, cut to about `width` characters:
    no control characters (an escape sequence must not redraw the terminal or hide the rest), no format characters
    (Unicode category Cf: the bidirectional controls that reorder what the developer reads, the zero-width ones that
    split a name invisibly, and the tag characters that carry text only a model reads), no lone surrogates (category
    Cs, which no program can be started with), and no other character Unicode says renders as nothing (_IGNORABLE:
    the variation selectors, the combining grapheme joiner, the Hangul fillers). Letters, marks, digits,
    punctuation and symbols of every script stay, so a name reads as written. Whitespace becomes one space. The audit
    trail keeps the full text."""
    s = "".join(c for c in str(text or "") if c.isspace() or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    s = re.sub(r"\s+", " ", _IGNORABLE_RE.sub("", s)).strip()
    return s if len(s) <= width else s[:width - 1].rstrip() + "…"


def accepted_text(items: list, limit: int = 4) -> str:
    def one(p):
        when = time.strftime("%d %b %H:%M", time.localtime(int(p.get("at") or 0)))
        return f"{_shown(p.get('what') or p['id'])} ({when}, tty {_shown(p.get('tty'), 40) or 'none'})"
    more = f"; and {len(items) - limit} more" if len(items) > limit else ""
    return "; ".join(one(p) for p in items[:limit]) + more


def made_in_a_terminal(p: dict) -> bool:
    """Whether an acceptance was made in the developer's terminal (core.set_by_developer when it was listed; a
    listing written before that was recorded says it by its tty)."""
    return bool(p["terminal"]) if "terminal" in p else bool(p.get("tty"))


def accepted_line(lock: Path = None):
    """Report acceptances until acknowledged; their audit records stay. One made outside a terminal (an agent's)
    stays until `dev ext ack` runs in a terminal, so the agent that made it cannot hide it."""
    items = pending_acceptances(lock)
    if not items:
        return None
    how = ("`dev ext ack` in a terminal acknowledges them (some were accepted outside one, so an agent's cannot)"
           if not all(made_in_a_terminal(p) for p in items) else "`dev ext ack` acknowledges them")
    return (f"devkit · extensions accepted since your last session: {accepted_text(items)}. Review unexpected "
            f"acceptances in the audit trail (`dev audit --action ext.accept`). {how}; "
            f"the audit trail retains the acceptance and acknowledgment.")


ACK_SHOWN_FOR = 24 * 3600  # seconds every session start shows the last `dev ext ack`


def last_ack_line(lock: Path = None):
    """The session start's line about the last `dev ext ack`, at every session start for ACK_SHOWN_FOR after it:
    when and from which terminal the acceptances were confirmed, so a confirmation the developer did not make shows.
    Shown once, an agent's own session start could use it up. None when there is none or it is older."""
    doc = _read_json(accepted_file(lock))
    last = doc.get("last_ack") if isinstance(doc, dict) else None
    if not isinstance(last, dict):
        return None
    try:
        at = int(last.get("at") or 0)
    except (TypeError, ValueError):
        at = 0
    if time.time() - at >= ACK_SHOWN_FOR:
        return None
    when = time.strftime("%d %b %H:%M", time.localtime(at))
    return (f"devkit · the last `dev ext ack` confirmed {int(last.get('count') or 0)} acceptance(s) on {when} from "
            f"tty {_shown(last.get('tty'), 40) or 'none'}. If that was not you, review `dev audit --action ext` and "
            f"the extensions it confirmed (`dev ext ls`).")


def _lock_change(lk: dict, new: dict) -> str:
    """How an entry's record differs from what it is now (`new`, as record_lock() writes it), or ''."""
    if "spec" in new:
        return "its command, arguments or environment changed" if lk.get("spec") != new["spec"] else ""
    if (lk.get("version"), lk.get("sha")) != (new.get("version", ""), new.get("sha", "")):
        return f"{_vs(lk)} → {_vs(new)}"
    if lk.get("digest") and new.get("digest") and new["digest"] != lk["digest"]:
        return f"{_vs(new)}: its files changed (same version and SHA)"
    return ""


def _what(agent: str, eid: str, o: dict) -> str:
    kind, _, rest = eid.split(":", 2)
    return f"{rest.partition('@')[0]} ({agent}{' app' if o.get('app') else ''} {kind})"


def _lockable(agent: str, h: Homes = None, t: dict = None, user: dict = None, only: set = None) -> dict:
    """{id: observed} of this agent's installed vendor marketplace plugins and of what ships with its app (observe()
    marks it `app`), outside the catalog (or only the ids in `only`)."""
    t = team() if t is None else t
    obs = observe(h)
    cat = catalog(t, user_layer() if user is None else user, None)
    out = {e.id: obs[e.id] for e in cat if e.agent == agent and e.pin_kind == "observed"
           and (obs.get(e.id) or {}).get("installed")}
    listed = {e.id for e in cat}
    out.update({rid: o for rid, o in obs.items() if o.get("app") and o.get("app") != "account" and o.get("installed")
                and rid not in listed and rid.split(":")[1:2] == [agent]})  # Codex's own answer vouches: no record
    return {k: v for k, v in out.items() if only is None or k in only}


def lock_changes(agent: str, h: Homes = None, t: dict = None, user: dict = None, path: Path = None) -> list:
    """What record_lock() would accept for this agent, one line per changed entry ("superpowers (claude plugin)
    7.0.0 bb92a77 → 7.0.1 414603b"), so `dev install` names it before it records it."""
    lock, out = read_lock(path), []
    for eid, o in sorted(_lockable(agent, h, t, user).items()):
        lk = lock.get(eid)
        if not lk:
            continue
        new = {"version": o.get("version", ""), "sha": o.get("sha", ""), **({"spec": o["spec"]} if "spec" in o else {}),
               "digest": content_digest(o["path"]) if o.get("path") and lk.get("digest") else ""}
        change = _lock_change(lk, new)
        if change:
            out.append(f"{_what(agent, eid, o)}{':' if 'spec' in o else ''} {change}")
    return out


def _new_app(agent: str, h: Homes = None, t: dict = None, user: dict = None, path: Path = None) -> dict:
    lock = read_lock(path)
    return {rid: o for rid, o in sorted(_lockable(agent, h, t, user).items()) if o.get("app") and rid not in lock}


def new_app_entries(agent: str, h: Homes = None, t: dict = None, user: dict = None, path: Path = None) -> list:
    """The names of what ships with the agent's app that record_lock() would record for the first time: from then
    on its record is what vouches for the runtime marketplace's plugins and the app's MCP servers."""
    return sorted(rid.split(":", 2)[2].partition("@")[0] for rid in _new_app(agent, h, t, user, path))


def _app_line(agent: str, rid: str, o: dict) -> str:
    """Describe an app entry without copying credentials from its command, URL, or environment."""
    if "spec" in o:
        configuration = {key: o.get(key) for key in ("command", "args", "url", "spec")}
        digest = hashlib.sha256(json.dumps(configuration, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
        return f"{_what(agent, rid, o)}: MCP configuration sha256:{digest}"
    return f"{_what(agent, rid, o)} {_vs(o)}"


def new_app_lines(agent: str, h: Homes = None, t: dict = None, user: dict = None, path: Path = None) -> list:
    """Name each new app entry with its version or configuration digest, never raw connection details."""
    return [_app_line(agent, rid, o) for rid, o in _new_app(agent, h, t, user, path).items()]


def report_drift(rows: list, audit=None, seen: Path = None) -> list:
    """Write one `ext.drift` audit record for each drift not reported before, and forget the drifts that ended.
    -> [(row, drift)] reported now."""
    from . import state
    if audit is None:
        from . import audit as _audit
        audit = _audit.record
    current = {f"{r['id']}|{d['kind']}|{d['detail']}": (r, d) for r in rows for d in r.get("drift") or []
               if d["kind"] in REPORTED}
    new = []

    def upd(doc):
        for k in [k for k in doc if k not in current]:
            doc.pop(k)
        for k, rd in current.items():
            if k not in doc:
                doc[k] = int(time.time())
                new.append(rd)
    try:
        state.update(seen or drift_seen_file(), upd, indent=1)
    except state.StateBusy:
        return []
    for r, d in new:
        audit("ext.drift", r["id"], f"{d['kind']}: {d['detail']}", "drift", layer=r.get("layer"))
    return new


def _remembered_digests(paths: list) -> dict:
    """{path: content_digest} of drifted folders, for the session start alone: a folder whose stamp (_folder_stamp) is
    the last one's keeps its last digest, so an unchanged one is not read again. No trust check uses these."""
    from . import state
    f = drift_seen_file().with_name("ext-digests.json")
    last = _read_json(f)
    last = last if isinstance(last, dict) else {}
    out, now = {}, {}
    for p in paths:
        stamp, was = _folder_stamp(p), last.get(p)
        known = isinstance(was, list) and len(was) == 2 and was[0] == stamp
        out[p] = was[1] if known else content_digest(p)
        now[p] = [stamp, out[p]]
    if any(last.get(p) != v for p, v in now.items()):
        try:  # the folders of this start last, so the oldest go first when the list is long
            state.update(f, lambda doc: dict(list({**{k: v for k, v in doc.items() if k not in now},
                                                   **now}.items())[-TOLD_MAX:]))
        except (state.StateBusy, OSError):
            pass  # read again next time
    return out


TOLD_MAX = 500  # told changes and folder digests kept: rows a session cannot see stay, so the lists need an end


def _untold(rows: list, observed: dict) -> set:
    """The drifts, as (id, detail), that no session on this Mac told in full yet; they count as told from now on. A
    drift is another one when what is installed differs at all: its version, commit, command, or any file. How devkit
    words it does not count. A told drift is forgotten only when its row is read without it, accepted or changed
    again: a session that does not see the row (another project's, an agent turned off, a record it cannot read)
    says nothing about it. When the list cannot be written, every drift is untold: rather twice than never."""
    from . import state
    current = {}
    digests = _remembered_digests([observed[r["id"]]["path"] for r in rows if (observed.get(r["id"]) or {}).get("path")
                                   and any(d["kind"] in REPORTED for d in r.get("drift") or [])])
    read = {r["id"] for r in rows if r.get("state") != "missing"}
    for r in rows:
        drifts = [d for d in r.get("drift") or [] if d["kind"] in REPORTED]
        o = observed.get(r["id"]) or {}
        mark = json.dumps([o.get(k) for k in ("version", "sha", "ref", "repo", "url", "command", "spec")]
                          + [digests.get(o.get("path"), "")])
        for d in drifts:
            what = f"{d['from']} → {d['to']}" if d.get("to") else f"{d['kind']}: {d['detail']}"
            key = hashlib.sha256(f"{what}|{mark}".encode()).hexdigest()[:16]
            current[f"{r['id']}|{key}"] = (r["id"], d["detail"])
    new = set()

    def upd(doc):
        for k in [k for k in doc if k not in current and k.rpartition("|")[0] in read]:
            doc.pop(k)
        for k in sorted((k for k in doc if k not in current), key=lambda k: doc[k])[:max(0, len(doc) - TOLD_MAX)]:
            doc.pop(k)
        for k, told in current.items():
            if k not in doc:
                doc[k] = int(time.time())
                new.add(told)
    try:
        state.update(drift_seen_file().with_name("ext-told.json"), upd, indent=1)
    except (state.StateBusy, OSError):
        return set(current.values())
    return new


def current_rows(cwd: str = None, h: Homes = None, observed: dict = None) -> list:
    t = team()
    return status(profile_catalog(t, user_layer(), skill_groups()), observe(h) if observed is None else observed,
                  read_lock(), project_plugins(cwd), retired_ids(t), managed_plugins())


def _selected_agent_rows(rows: list) -> list:
    agents = core.CFG.get("agents") or {}
    return [r for r in rows if agents.get(r["agent"], True)]


def drift_text(rows: list, limit: int = 4) -> str:
    items = [(r, d) for r in rows for d in r.get("drift") or [] if d["kind"] in REPORTED]
    if not items:
        return ""
    parts = [f"{r['name']} ({r['agent']} {r['kind']}) {d['detail']}" for r, d in items[:limit]]
    more = f"; and {len(items) - limit} more" if len(items) > limit else ""
    return "; ".join(parts) + more


def session_line(cwd: str = None, h: Homes = None):
    """The session start's line about extensions that changed outside devkit, or None. Files only: no process, no
    network. Writes each new drift's `ext.drift` record. Each change is told in full once on this Mac, all of them,
    and then only counted, with the command that lists them: nothing is accepted by being told. A required extension
    that is off is told in full every time."""
    observed = observe(h)
    try:
        rows = _selected_agent_rows(current_rows(cwd, h, observed))
    except ExtError as e:
        return f"devkit · the extension catalog is invalid: {e}. The developer fixes ~/.config/devkit/config.json (ext)."
    report_drift(rows)
    untold = _untold(rows, observed)
    full = [{**r, "drift": [d for d in r["drift"] if d["kind"] == "required-off" or (r["id"], d["detail"]) in untold]}
            for r in rows]
    text = drift_text(full, limit=len(rows) * len(REPORTED))
    before = sum(1 for r, f in zip(rows, full) if drift_text([r]) and not drift_text([f]))
    many = f"{before} extension{'' if before == 1 else 's'}"
    if not text:
        return (f"devkit · {many} still differ{'s' if before == 1 else ''} from what you accepted, as an earlier session "
                f"said: `dev ext ls` lists {'it' if before == 1 else 'them'}.") if before else None
    if before:
        text += f"; {many} told in an earlier session"
    return (f"devkit · extensions changed outside devkit: {text}. Review with `dev ext ls` and "
            f"`dev ext outdated <name>`, then accept with `dev install` or `dev ext update <name> --apply`. Trust "
            f"and integrity checks still apply.")


def status_needs(cwd: str = None) -> list:
    """`dev status`: extensions accepted since the developer's last acknowledgement, and extensions changed outside
    devkit, as "Needs you" items."""
    items = pending_acceptances()
    out = [{"kind": "devkit", "text": f"Extensions accepted since your last session: {accepted_text(items, 3)}.",
            "command": "dev ext ack"}] if items else []
    try:
        rows = _selected_agent_rows(current_rows(cwd))
    except ExtError as e:
        return out + [{"kind": "devkit", "text": f"the extension catalog is invalid: {e}", "command": "dev ext ls"}]
    report_drift(rows)
    text = drift_text(rows, limit=3)
    if text:
        out.append({"kind": "devkit", "text": f"Extensions changed outside devkit: {text}.", "command": "dev ext ls"})
    return out


def doctor_checks(cwd: str = None) -> list:
    """`dev doctor`'s Extensions group: (group, name, ok, detail, fix)."""
    g = "Extensions"
    try:
        rows = _selected_agent_rows(current_rows(cwd))
    except ExtError as e:
        return [(g, "catalog", False, str(e), "fix ext in ~/.config/devkit/config.json (dev config edit)")]
    report_drift(rows)

    def of(kind):
        return [(r, d) for r in rows for d in r.get("drift") or [] if d["kind"] == kind]

    def names(items):
        return ", ".join(f"{r['name']} ({r['agent']}): {d['detail']}" for r, d in items[:4])
    n = len(rows)
    unpinned = sum(1 for r in rows if r.get("pin_kind") in UNPINNED)
    out = [(g, "catalog", True, f"{n} extensions, {unpinned} unpinned (observed or url)", "")]
    for kind, name, fix in (
            ("required-off", "required extensions on", "dev install puts a missing one back; dev config lock keeps "
                                                        "required plugins on whatever a project's .claude/settings "
                                                        "say"),
            ("changed", "vendor plugins match the lock", "review with dev ext outdated <name>; accept with dev install "
                                                         "or dev ext update <name> --apply"),
            ("pin", "installed at their pins", "dev install --only skills,claude,codex"),
            ("enabled", "enabled as devkit says", "dev config repair"),
            ("retired", "retired extensions removed", "dev install --only claude,codex"),
            ("not-in-catalog", "installed extensions in the catalog", "dev ext add it, or remove it (a project "
                                                                      "plugin: from the project's .claude/settings "
                                                                      "files)")):
        items = of(kind)
        kept = of("kept-current") if kind == "changed" else []
        if kept and not items:  # Codex updated them itself: a warning to review, accepted only on purpose
            from .setup import DOCTOR_WARN
            out.append((g, name, DOCTOR_WARN, names(kept), "review with dev ext outdated <name>; accept with dev ext "
                                                           "update <name> --apply"))
            continue
        out.append((g, name, not items, "; ".join(x for x in (names(items), names(kept)) if x) or "none", fix))
    if (core.CFG.get("agents") or {}).get("claude", True):
        from .setup import DOCTOR_WARN
        twins = twin_plugins(observe())
        out.append((g, "plugin skills load once", DOCTOR_WARN if twins else True,
                    "; ".join(f"{a} repeats {n} skills of {b}" for a, b, n in twins[:4]) or "no plugin repeats another",
                    "; ".join(f"claude plugin disable {a}" + (" (chat and Cowork keep it)" if a.endswith("@synced")
                                                              else "") for a, _, _ in twins[:4])))
    return out


# --------------------------------------------------------------------------- what Codex says is installed
#
# `codex plugin list --json` is the contract; the text table is not (20,000 lines, and its marketplace ids change
# when the remote catalog cannot be reached). A cold read of the remote catalog takes about two minutes, a warm one
# about a second, and a read of one local marketplace (`-m`) makes no remote request. Each question is asked once per
# process, and a list that could not be read is a problem, never an empty list: callers say "could not read", not
# "0 of N" or "missing".

CODEX_LIST_TIMEOUT = 180  # a cold read of the remote catalog took 113 s (Codex 0.167.2)
CODEX_LOCAL_TIMEOUT = 30  # one local marketplace: no remote request
INSTALLED_BY_DEFAULT = "INSTALLED_BY_DEFAULT"
WITHDRAWN = "withdrawn from OpenAI's catalog"
UNREACHABLE = "remote catalog unreachable"
KEPT_CURRENT = "kept current by Codex"
CODEX_SIGNED_REMOTE = (0, 174)  # the first Codex that checks the signature of a remote plugin it installs


@dataclass(frozen=True)
class CodexPlugins:
    """One answer of `codex plugin list`. `plugins`: {pluginId: {"enabled", "version", "install_policy", "remote",
    "marketplace"}} of what is installed, `remote` when Codex says its source is the remote catalog; `offered`: the
    ids the catalog offers that are not installed (asked with --available); `problem`: why the list could not be read
    (a timeout, an exit code, no JSON list), with nothing read; `remote_unreachable`: Codex warned that it could not
    reach the remote catalog, so the answer lacks the remote plugins; `remote_marketplaces`: the marketplaces of the
    remote entries in the answer."""
    plugins: dict = field(default_factory=dict)
    offered: frozenset = frozenset()
    problem: str = None
    remote_unreachable: bool = False
    remote_marketplaces: frozenset = frozenset()

    @property
    def marketplaces(self) -> frozenset:
        """The marketplaces the answer names."""
        return frozenset(p["marketplace"] for p in self.plugins.values()) | \
            frozenset(pid.partition("@")[2] for pid in self.offered)


_CODEX_READS = {}
_CODEX_TIMED_OUT = {}  # (Codex home, runner) -> the binary whose whole list timed out in this process


def forget_codex_plugin_reads() -> None:
    """Forget the answers read so far, so the next question asks Codex again (after `dev install` changed plugins)."""
    _CODEX_READS.clear()
    _CODEX_TIMED_OUT.clear()


def codex_plugin_list(binary="codex", marketplace: str = None, available: bool = False, run=None) -> CodexPlugins:
    """What the Codex `binary` says is installed, read once per process (and per runner and Codex home): the whole
    list (up to CODEX_LIST_TIMEOUT), one `marketplace` alone (no remote request), or with `available` also what the
    catalog offers. A whole list that reached the remote catalog is remembered for observe() (codex_remote_file).
    The binaries of one Codex home share its remote catalog: once a whole list timed out, another binary's whole
    list is not read in the same process, so a cold catalog costs one wait."""
    run = run or core.sh
    home = str(core.CODEX_HOME)
    key = (str(binary), marketplace or "", bool(available), run, home)
    whole = not marketplace and not available
    if key not in _CODEX_READS:
        first = _CODEX_TIMED_OUT.get((home, run)) if whole else None
        if first:
            got = CodexPlugins(problem=f"codex plugin list timed out for {first}")
        else:
            got = _read_codex_plugins(str(binary), marketplace, available, run)
            if whole and str(got.problem or "").startswith("timed out"):
                _CODEX_TIMED_OUT[(home, run)] = str(binary)
            elif whole:
                _remember_remote(got, str(binary), run)
        _CODEX_READS[key] = got
    return _CODEX_READS[key]


def _timed_out(rc: int, err: str) -> bool:
    return rc == 127 and "timed out" in str(err or "")  # core.sh's answer for a command past its timeout


def _failure(rc: int, err: str) -> str:
    lines = [ln.strip() for ln in str(err or "").splitlines() if ln.strip()]
    return (lines[-1] if lines else f"exit {rc}")[:160]


def _unreachable(err: str) -> bool:
    return "remote marketplace" in str(err or "").lower()


def _read_codex_plugins(binary: str, marketplace, available: bool, run) -> CodexPlugins:
    timeout = CODEX_LOCAL_TIMEOUT if marketplace else CODEX_LIST_TIMEOUT
    scope = ["-m", marketplace] if marketplace else []
    rc, out, err = run([binary, "plugin", "list", "--json", *scope, *(["--available"] if available else [])],
                       timeout=timeout)
    if _timed_out(rc, err):  # never the text list after a timeout: it would wait as long again
        return CodexPlugins(problem=f"timed out after {timeout} s")
    try:
        doc = core.load_json(out) if str(out or "").strip() else None
    except ValueError:
        doc = None
    if doc is None and rc != 0 and not available:  # an older Codex without --json answers at once: its text table
        rc, text, err = run([binary, "plugin", "list", *scope], timeout=timeout)
        if _timed_out(rc, err):
            return CodexPlugins(problem=f"timed out after {timeout} s")
        if rc != 0:
            return CodexPlugins(problem=_failure(rc, err))
        return codex_plugins_from_text(text, err)
    if rc != 0:
        return CodexPlugins(problem=_failure(rc, err))
    if doc is None:
        return CodexPlugins(problem="its answer is not JSON")
    return codex_plugins_from_json(doc, err)


def _codex_entry(e: dict) -> tuple:
    """(pluginId, its record, whether its source is the remote catalog) of one entry of the JSON answer."""
    pid = e["pluginId"]
    src = e.get("source") if isinstance(e.get("source"), dict) else {}
    remote = src.get("source") == "remote"
    return pid, {"enabled": e.get("enabled") is True, "version": str(e.get("version") or ""),
                 "install_policy": str(e.get("installPolicy") or ""), "remote": remote,
                 "marketplace": str(e.get("marketplaceName") or pid.partition("@")[2])}, remote


def codex_plugins_from_json(doc, err: str = "") -> CodexPlugins:
    """The answer of `codex plugin list --json [--available]`: {"installed": [...], "available": [...]}."""
    if not isinstance(doc, dict) or not isinstance(doc.get("installed"), list):
        return CodexPlugins(problem="its answer has no list of installed plugins")
    plugins, offered, remote = {}, set(), set()
    for part, items in (("installed", doc["installed"]), ("available", doc.get("available"))):
        for e in items if isinstance(items, list) else []:
            if not isinstance(e, dict) or not isinstance(e.get("pluginId"), str) or "@" not in e["pluginId"]:
                continue
            pid, rec, is_remote = _codex_entry(e)
            if is_remote:
                remote.add(rec["marketplace"])
            if part == "installed" and e.get("installed") is not False:
                plugins[pid] = rec
            else:
                offered.add(pid)
    return CodexPlugins(plugins=plugins, offered=frozenset(offered), remote_unreachable=_unreachable(err),
                        remote_marketplaces=frozenset(remote))


def codex_plugins_from_text(text: str, err: str = "") -> CodexPlugins:
    """The text table of a Codex without --json: the installed rows of each marketplace's PLUGIN / STATUS / VERSION
    / SOURCE columns (a row without a header is split on runs of spaces). It tells no remote source and no policy."""
    plugins, cols = {}, None
    for line in str(text or "").splitlines():
        if line.startswith("Marketplace "):
            cols = None
            continue
        if line.startswith("PLUGIN") and "STATUS" in line:
            cols = [line.find(h) for h in ("STATUS", "VERSION", "SOURCE")]
            continue
        if not line.strip():
            continue
        if cols and min(cols) > 0:
            pid, status, version = (line[:cols[0]].strip(), line[cols[0]:cols[1]].strip(),
                                    line[cols[1]:cols[2]].strip())
        else:
            parts = re.split(r"\s{2,}", line.strip())
            pid, status = parts[0], parts[1] if len(parts) > 1 else ""
            version = parts[2] if len(parts) > 2 and not parts[2].startswith("/") else ""
        if "@" in pid and status.startswith("installed"):
            plugins[pid] = {"enabled": status == "installed, enabled", "version": version, "install_policy": "",
                            "remote": False, "marketplace": pid.partition("@")[2]}
    return CodexPlugins(plugins=plugins, remote_unreachable=_unreachable(err))


def _market(pid: str) -> str:
    return pid.partition("@")[2]


def codex_plugin_states(want, full: CodexPlugins, own: CodexPlugins = None, available=None) -> dict:
    """{pluginId: (state, reason)} of each wanted Codex plugin, from Codex's answers: `full` (the whole list), `own`
    (devkit's local marketplace alone, which never waits for the remote catalog) and `available` (the catalog with
    --available, or a function that reads it, asked only when a wanted remote plugin is absent). States: enabled,
    disabled, missing, withdrawn (the catalog Codex reached has no such plugin any more) and unchecked (the reason)."""
    out, absent = {}, []
    for pid in want:
        src = own if own is not None and not own.problem and _market(pid) in LOCAL_MARKETPLACES else full
        if src.problem:
            out[pid] = ("unchecked", f"could not read `codex plugin list`: {src.problem}")
        elif pid in src.plugins:
            out[pid] = ("enabled" if src.plugins[pid]["enabled"] else "disabled", "")
        elif src.remote_unreachable and _market(pid) not in src.marketplaces:
            out[pid] = ("unchecked", UNREACHABLE)
        else:
            out[pid] = ("missing", "")
            if _market(pid) not in LOCAL_MARKETPLACES:
                absent.append(pid)
    if absent and available is not None:
        av = available() if callable(available) else available
        if not av.problem:
            for pid in absent:
                if pid not in av.plugins and pid not in av.offered and _market(pid) in av.remote_marketplaces:
                    out[pid] = ("withdrawn", WITHDRAWN)
    return out


def codex_remote_file() -> Path:
    """Codex's last answer about its remote plugins, next to the extension lock: what observe() reads."""
    return lock_file().with_name("codex-remote-plugins.json")


def _remote_answer() -> tuple:
    """({pluginId: {"version", "install_policy"}}, whether the newest whole answer reached the remote catalog, the
    version of the Codex that gave it) from codex_remote_file(); ({}, False, "") when there is none. A file read,
    never a process: observe() runs in hooks."""
    doc = _read_json(codex_remote_file())
    plugins = doc.get("plugins") if isinstance(doc, dict) else None
    if not isinstance(plugins, dict):
        return {}, False, ""
    return plugins, doc.get("remote_unreachable") is False, str(doc.get("codex_version") or "")


def _remember_remote(got: CodexPlugins, binary: str, run) -> None:
    """Write the remote part of a whole answer for observe(), atomically. An answer that did not reach the remote
    catalog keeps the last one that did, marked as not current."""
    if got.problem:
        return
    f = codex_remote_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        if got.remote_unreachable:
            doc = _read_json(f)
            if isinstance(doc, dict) and not doc.get("remote_unreachable"):
                core.replace_text(f, json.dumps({**doc, "remote_unreachable": True}, indent=1) + "\n")
            return
        rc, v, _ = run([binary, "--version"], timeout=15)
        doc = {"checked_at": int(time.time()), "binary": binary,
               "codex_version": str(v).split()[-1] if rc == 0 and str(v).split() else "",
               "remote_unreachable": False,
               "plugins": {pid: {"version": p["version"], "install_policy": p["install_policy"]}
                           for pid, p in sorted(got.plugins.items()) if p["remote"]}}
        core.replace_text(f, json.dumps(doc, indent=1) + "\n")
    except OSError:
        pass



# --------------------------------------------------------------------------- outdated and update (step 4)

class UpstreamError(RuntimeError):
    """An upstream that could not be checked; the message is the reason."""


class NotThere(UpstreamError):
    """GitHub answered 404: what was asked for is not there, unlike an answer that could not be had."""


class Withdrawn(UpstreamError):
    """The catalog no longer has the plugin: nothing to update to; the message says how to take it out."""


class NotComparable(UpstreamError):
    """Nothing to compare, by design: the source gives no version (a marketplace entry without one, a registry
    devkit does not check yet, a local plugin), or the agent has not installed it (dev doctor reports that). No
    failure of `dev ext outdated`, unlike an upstream that could not be reached."""


def _sh(argv, timeout=15):
    return core.sh(argv, timeout=timeout)


def _in_repo_version(market: Path, rel: str) -> str:
    """The version in the .claude-plugin/plugin.json of a plugin that lives in the marketplace copy `market` at the
    relative `rel` ("./plugins/<name>"), or "". UpstreamError when `rel`, links resolved, leaves the copy."""
    root = os.path.realpath(market)
    target = os.path.realpath(os.path.join(root, rel))
    if not (target + os.sep).startswith(root + os.sep):
        raise UpstreamError(f"{rel} leaves the marketplace folder: its version is not read")
    doc = _read_json(Path(target) / ".claude-plugin" / "plugin.json")
    return str(doc.get("version") or "") if isinstance(doc, dict) else ""


class Upstream:
    """What upstream has now, through the developer's own `gh` and `npm` (15 s each). Tests inject a fake."""

    def __init__(self, run=None, timeout: int = 15, h: Homes = None):
        self.run, self.timeout, self.h = run or _sh, timeout, h

    def _json(self, argv):
        try:
            rc, out, err = self.run(argv, timeout=self.timeout)
        except Exception as e:  # a missing tool, a timeout the runner raises
            raise UpstreamError(f"{argv[0]}: {e}") from None
        if rc != 0:
            why = (err or out or f"exit {rc}").strip().splitlines()[-1][:160]
            raise (NotThere if "(HTTP 404)" in why else UpstreamError)(f"{' '.join(argv[:3])}: {why}")
        try:
            return json.loads(out)
        except ValueError:
            raise UpstreamError(f"{' '.join(argv[:3])}: not JSON") from None

    def latest(self, e: Ext) -> dict:
        """{"ref", "label", "link"} of what upstream has now: the default branch's commit (a skill: a repository's
        releases often follow another part of it), the npm version, or the marketplace copy's version."""
        if e.pin_kind == "sha":
            sha = str(self._json(["gh", "api", f"repos/{e.source}/commits/HEAD"]).get("sha") or "")
            if not SHA_RE.match(sha):
                raise UpstreamError(f"gh api repos/{e.source}: no commit SHA in the answer")
            return {"ref": sha, "label": "", "link": f"https://github.com/{e.source}/compare/{e.pin[:12]}...{sha[:12]}"}
        if e.pin_kind == "version":
            reg, _, pkg = e.upstream.partition(":")
            if reg != "npm":
                raise NotComparable(f"no upstream check for {reg or 'this registry'} packages yet")
            doc = self._json(["npm", "view", pkg, "version", "time", "repository", "--json"])
            repo = str((doc.get("repository") or {}).get("url") or "")
            m = re.search(r"github\.com[/:]([\w.\-]+/[\w.\-]+?)(?:\.git)?$", repo)
            link = f"https://github.com/{m.group(1)}/releases" if m else f"https://www.npmjs.com/package/{pkg}"
            return {"ref": str(doc.get("version") or ""), "label": "", "link": link,
                    "published": str((doc.get("time") or {}).get(str(doc.get("version")), ""))}
        if e.pin_kind == "observed" and e.agent == "claude":
            h = self.h or homes()
            f = h.claude / "plugins" / "marketplaces" / e.source / ".claude-plugin" / "marketplace.json"
            doc = _read_json(f)
            if not isinstance(doc, dict):
                raise UpstreamError(f"no copy of the {e.source} marketplace (claude plugin marketplace update)")
            p = next((x for x in doc.get("plugins") or [] if x.get("name") == e.name), None)
            if not p:
                raise UpstreamError(f"{e.name} is not in the {e.source} marketplace any more")
            src = p.get("source") if isinstance(p.get("source"), dict) else {}
            up = e.upstream or (str(src.get("url") or "").replace("https://github.com/", "").removesuffix(".git"))
            ref = str(p.get("version") or src.get("sha") or "")
            if not ref and isinstance(p.get("source"), str):  # a plugin that lives in the marketplace itself
                ref = _in_repo_version(f.parent.parent, p["source"])
            if not ref:
                raise NotComparable(f"the {e.source} marketplace copy gives no version for {e.name}")
            return {"ref": ref, "sha": str(src.get("sha") or ""), "label": "marketplace copy",
                    "link": f"https://github.com/{up}/releases" if up else ""}
        if e.pin_kind == "observed" and e.agent == "codex":
            return self._codex_latest(e)
        if e.pin_kind == "observed":
            raise UpstreamError("the remote catalog reports only the installed version")
        if e.pin_kind == "url":
            raise UpstreamError(f"remote server at {e.source}: nothing local to pin")
        raise UpstreamError("devkit's own: dev update --check")

    def _codex_latest(self, e: Ext) -> dict:
        """A Codex plugin of the remote catalog: Codex keeps it current itself, so the newest is the version Codex
        reports (codex_plugin_list); one the catalog Codex reached no longer has is Withdrawn."""
        pid = e.id.split(":", 2)[2]
        listed = codex_plugin_list(run=self.run)
        got = listed.plugins.get(pid)
        if got and got["remote"]:
            return {"ref": got["version"], "label": KEPT_CURRENT, "link": ""}
        if got:  # a local marketplace's plugin: no catalog to compare with
            raise NotComparable(f"{_market(pid)} is a local marketplace: nothing upstream to compare")
        state, why = codex_plugin_states([pid], listed, None,
                                         lambda: codex_plugin_list(available=True, run=self.run))[pid]
        if state == "withdrawn":
            raise Withdrawn(f'{WITHDRAWN}: dev ext remove {e.id} --why "{WITHDRAWN}"')
        if state == "unchecked":
            raise UpstreamError(why)
        raise NotComparable("not installed in Codex: dev install --only codex")

    def on_default_branch(self, e: Ext, sha: str) -> str:
        """GitHub's compare status of the default branch against `sha`: behind or identical when the default
        branch contains the commit; ahead or diverged for one it does not, such as a fork's commit GitHub serves
        under the parent repository's name."""
        branch = str(self._json(["gh", "api", f"repos/{e.source}"]).get("default_branch") or "")
        if not branch:
            raise UpstreamError(f"gh api repos/{e.source}: no default branch in the answer")
        return str(self._json(["gh", "api", f"repos/{e.source}/compare/{branch}...{sha}"]).get("status") or "")

    def compare(self, e: Ext, old: str, new: str, full: bool = False) -> dict:
        """Commits, changed files (and their paths) between two refs of a sha-pinned entry; with `full`, also the
        repository's license now."""
        out = {}
        if e.pin_kind == "sha":
            c = self._json(["gh", "api", f"repos/{e.source}/compare/{old}...{new}"])
            out["commits"] = int(c.get("total_commits") or 0)
            out["paths"] = [str(f.get("filename") or "") for f in c.get("files") or []]
            out["files"] = len(out["paths"])
            out["link"] = str(c.get("html_url") or f"https://github.com/{e.source}/compare/{old[:12]}...{new[:12]}")
            if full:
                try:
                    lic = self._json(["gh", "api", f"repos/{e.source}/license"])
                    out["license"] = str(((lic.get("license") or {}).get("spdx_id")) or "")
                except NotThere:  # GitHub reads the root only; a skill can say its license in its own folder
                    if e.kind != "skill":
                        raise
                    out["license"] = self._skills_license(e, new)
        return out

    def _skills_license(self, e: Ext, ref: str) -> str:
        """The license the skills of `e`'s source state in their own folders at `ref`, for a repository with none at
        its root: the one devkit's configuration records for the source, stated by every skill the pin moves. Raises
        UpstreamError, naming where it looked, when one states none, another, or one devkit cannot read as a known
        license."""
        want = _base_license(e.license)
        for path in e.spec.get("paths") or [e.spec["path"]]:
            path = str(path).strip("/")
            found = self._folder_licenses(e.source, path, ref)
            if not found:
                raise UpstreamError(f"no license found for {e.source} at {ref[:12]}: looked at the repository's root, "
                                    f"the front matter of {path}/SKILL.md and a license file in {path}")
            other = [f"{where} says {said}" for where, said in found if said.lower() != want.lower()]
            if other:
                raise UpstreamError(f"{e.source} has no license at its root, and {'; '.join(other)}: devkit records "
                                    f"{want or 'none'} for it in skills.json")
        return want

    def _folder_licenses(self, repo: str, path: str, ref: str) -> list:
        """[(where, the license it states)] of a skill's folder: the `license` lines of SKILL.md's front matter, and
        each license file. A front matter that only points at the license file adds nothing when that file is there."""
        def get(rel):
            return self._json(["gh", "api", f"repos/{repo}/contents/{quote(rel)}?ref={ref}"])

        def text(rel) -> str:
            try:
                return base64.b64decode(str(get(rel).get("content") or "")).decode("utf-8", "replace")
            except (AttributeError, ValueError):
                raise UpstreamError(f"gh api repos/{repo}/contents/{rel}: no file content in the answer") from None
        listed = get(path)
        listed = listed if isinstance(listed, list) else []
        names = sorted(str(f.get("name") or "") for f in listed if isinstance(f, dict))
        files = [n for n in names if _LICENSE_FILE.fullmatch(n)]
        out = []
        for said in _front_matter_licenses(text(f"{path}/SKILL.md")) if "SKILL.md" in names else []:
            if not (files and _SEE_FILE.fullmatch(said)):
                out.append((f"{path}/SKILL.md", said))
        return out + [(f"{path}/{n}", _license_of(text(f"{path}/{n}")) or "terms devkit does not recognize")
                      for n in files]


_LICENSE_FILE = re.compile(r"(?:licen[sc]e|copying)(?:\.(?:txt|md))?", re.I)
_SEE_FILE = re.compile(r"(?:complete terms in |see )licen[sc]e(?:\.(?:txt|md))?\.?", re.I)
# The words of the licenses a skill's own folder can carry, by the SHA-256 of _license_words: the whole text, so one
# with a term changed or added is none of them. Apache-2.0 with its appendix, and without.
_LICENSE_TEXTS = {
    "56959050891f7b737ac4e803051170c7197f02df73d80bd9a78d968e305bf558": "MIT",
    "46be4098b02dc4768c48449a6772bb67ddd1405e98a63f14d65943e9c10b5a99": "Apache-2.0",
    "95cef6332b35354c12f9d666ab9ff47002e6f7ef937924896882b2e0cdb7a0d6": "Apache-2.0",
}


def _license_words(text: str) -> str:
    """The words of a license text without its title and its copyright lines, which each project fills in. A copyright
    line that says anything about use stays, so terms cannot hide in it."""
    kept = [ln for ln in text.splitlines() if not re.fullmatch(r"\s*(?:the )?mit license(?: \(mit\))?\s*", ln, re.I) and
            not (re.match(r"\s*copyright (?:\(c\)|©|\d|\[)", ln, re.I) and not
                 re.search(r"\b(?:use|used|licen[sc]\w*|permi\w+|commercial\w*|only|not|may|must)\b", ln, re.I))]
    return " ".join(" ".join(kept).lower().split())


def _license_of(text: str) -> str:
    """The SPDX id of a license text whose words are exactly a known license's, or ""."""
    return _LICENSE_TEXTS.get(hashlib.sha256(_license_words(text).encode()).hexdigest(), "")


def _front_matter_licenses(text: str) -> list:
    """The value of each top-level `license:` line in a SKILL.md's front matter (none when it has no front matter)."""
    m = re.match(r"\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", text, re.S)
    values = re.findall(r"(?m)^license:[ \t]*(.*?)[ \t\r]*$", m.group(1)) if m else []
    return [re.sub(r"\s+#.*\Z", "", v).strip("\"'") or "nothing" for v in values]


def _base_license(text: str) -> str:
    return re.split(r" \(|;", str(text or ""))[0].strip()


def outdated(cat: list, upstream, name: str = None, agent: str = None, observed: dict = None) -> list:
    """One row per checked entry: {"id", "name", "kind", "agent", "current", "latest", "link", "status", "reason"};
    status is outdated, current, off-branch (a commit pin its repository's default branch does not contain, such as a
    fork's commit GitHub serves under the parent's name), unchecked (its upstream could not be reached; with the
    reason), not-comparable (nothing to compare by design; with the reason), withdrawn (gone from its catalog) or
    unpinned; a plugin its host keeps current is current at the host's version. Every commit pin
    is checked against its default branch, once per repository and commit, whether or not upstream moved. With
    `name`: also `detail` (commits, files, license change, host)."""
    picked = select(cat, name, agent) if name else [e for e in cat if not agent or e.agent == agent]
    observed = observe() if observed is None else observed
    rows, seen, compared, reach = [], {}, {}, {}
    for e in picked:
        if e.pin_kind == "local":
            continue
        o = observed.get(e.id) or {}
        cur = e.pin if e.pin_kind in ("sha", "version") else _vs(o) if e.pin_kind == "observed" else e.pin
        r = {"id": e.id, "name": e.name, "kind": e.kind, "agent": e.agent, "pin_kind": e.pin_kind,
             "current": cur, "latest": "", "link": "", "status": "", "reason": ""}
        if e.pin_kind == "url":
            r.update(status="unpinned", reason=f"remote server at {e.source}: nothing local to pin")
            rows.append(r)
            continue
        key = (e.pin_kind, e.source, e.upstream, e.name if e.pin_kind == "observed" else "", e.agent
               if e.pin_kind == "observed" else "")
        if key not in seen:
            try:
                seen[key] = upstream.latest(e)
            except UpstreamError as err:
                seen[key] = err
        up = seen[key]
        if isinstance(up, UpstreamError):  # the same upstream failed for an entry before: the same reason
            r.update(status="withdrawn" if isinstance(up, Withdrawn) else "not-comparable"
                     if isinstance(up, NotComparable) else "unchecked", reason=str(up))
            rows.append(r)
            continue
        latest = up["ref"]
        r.update(latest=latest, latest_sha=up.get("sha", ""), label=up.get("label", ""), link=up.get("link", ""))
        if e.pin_kind == "sha":
            rk = (e.source, e.pin)
            if rk not in reach:
                try:
                    reach[rk] = upstream.on_default_branch(e, e.pin)
                except UpstreamError as err:
                    reach[rk] = UpstreamError(f"could not check that {e.pin[:12]} is on {e.source}'s default branch "
                                              f"({err})")
            where = reach[rk]
            if isinstance(where, UpstreamError):
                r.update(status="unchecked", reason=str(where))
                rows.append(r)
                continue
            if where not in ("behind", "identical"):
                r.update(status="off-branch", reason=f"{e.pin[:12]} is not on {e.source}'s default branch (GitHub "
                                                     f"compare: {where or 'no status'}): pin a commit of the default "
                                                     f"branch")
                rows.append(r)
                continue
        if e.pin_kind == "observed":
            same = latest in (o.get("version"), o.get("sha")) or (up.get("sha") and up["sha"] == o.get("sha"))
            r["status"] = "current" if same else "outdated"
        else:
            r["status"] = "current" if latest == e.pin else "outdated"
        if e.pin_kind == "sha" and r["status"] == "outdated":  # one comparison per repository and pair of refs
            ck = (e.source, e.pin, latest, bool(name))
            if ck not in compared:
                try:
                    compared[ck] = upstream.compare(e, e.pin, latest, full=bool(name))
                except UpstreamError as err:
                    compared[ck] = {"error": str(err)}
            d = dict(compared[ck])
            if "error" not in d:
                prefix = str(e.spec.get("path") or "").rstrip("/") + "/"
                d["skill_files"] = sum(1 for p in d.get("paths") or [] if p.startswith(prefix))
                if not d["skill_files"]:
                    r.update(status="current", reason=f"upstream moved {d.get('commits', 0)} commit(s); this "
                                                      f"skill's folder did not change")
            r["detail"] = d
            r["link"] = d.get("link") or r["link"]
        if name and r["status"] == "outdated":
            d = r.setdefault("detail", {})
            if d.get("license") and _base_license(d["license"]) != _base_license(e.license):
                d["license_change"] = f"{_base_license(e.license)} → {d['license']}"
        rows.append(r)
    return rows


def select(cat: list, name: str, agent: str = None, kinds=None) -> list:
    """The entries a name selects: a full id, or a short name (or name@marketplace) for every match of one kind.
    ExtError when nothing matches or the name matches two kinds."""
    if name in {e.id for e in cat}:
        return [e for e in cat if e.id == name]
    hits = [e for e in cat if (e.name == name or e.spec.get("id") == name) and (not agent or e.agent == agent)
            and (not kinds or e.kind in kinds)]
    if not hits:
        raise ExtError(f"no extension named {name}" + (f" for {agent}" if agent else "") + ": dev ext ls lists them")
    if len({e.kind for e in hits}) > 1:
        raise ExtError(f"{name} names more than one kind: " + ", ".join(sorted(e.id for e in hits)) +
                       "; use the full id")
    return hits


def bump(text: str, e: Ext, new: str) -> str:
    """The config file `text` with only `e`'s pin set to `new`, in the file's own format (indent 2, a final
    newline). An unchanged pin gives back the same bytes."""
    doc = json.loads(text)
    if e.kind == "skill":
        hits = [s for s in doc.get("sources") or [] if s.get("repo") == e.source and s.get("ref") == e.pin and
                e.name in (s.get("skills") or {})]
        if len(hits) != 1:
            raise ExtError(f"{e.id}: no single source {e.source}@{e.pin[:12]} lists it in skills.json")
        hits[0]["ref"] = new
    elif e.kind == "mcp" and e.pin_kind == "version":
        spec = (doc.get("mcp") or {}).get(e.name)
        if not spec:
            raise ExtError(f"{e.id}: not in this plugins.json")
        pkg = e.upstream.partition(":")[2]
        sep = "==" if e.upstream.startswith("pypi:") else "@"
        old = f"{pkg}{sep}{e.pin}"
        if old not in spec.get("args", []):
            raise ExtError(f"{e.id}: {old} is not in its args")
        spec["args"] = [f"{pkg}{sep}{new}" if a == old else a for a in spec["args"]]
    else:
        raise ExtError(f"{e.id}: a {e.pin_kind} entry has no team pin to bump")
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _config_file(home: Path, e: Ext) -> Path:
    return home / "config" / ("skills.json" if e.kind == "skill" else f"{e.agent}/plugins.json")


def team_at(home: Path) -> dict:
    """The team layer as the checkout at `home` has it (raw: placeholders stay; the catalog does not need them)."""
    out = {}
    for key, rel in (("claude", "claude/plugins.json"), ("codex", "codex/plugins.json"), ("skills", "skills.json")):
        out[key] = _read_json(home / "config" / rel) or {}
    return out


def checkout_refusal(home: Path):
    """Why the team configuration in `home` may not be changed here, or None: the pinned copy, a detached HEAD, or
    the default branch."""
    if core.is_pinned(home):
        return f"{core.tilde(home)} is a pinned copy, which never changes: run this in the devkit checkout, on a branch"
    branch = core.gitout(home, "symbolic-ref", "-q", "--short", "HEAD")
    if not branch:
        return f"{core.tilde(home)} is not on a branch (detached HEAD): dev branch new chore/bump-<name> first"
    default = core.gitout(home, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").partition("/")[2] or "main"
    if branch in (default, "main", "master"):
        return f"{branch} is the default branch: a pin bump goes through a branch and a PR (dev branch new chore/bump-<name>)"
    return None


def detail_lines(r: dict) -> list:
    """The review detail printed before any update (the Security engineer's condition 4)."""
    out = [f"{r['name']} ({r['agent']} {r['kind']}): {r['current'][:12]} → {r['latest'][:12]}"
           + (f" ({r['label']})" if r.get("label") else "")]
    d = r.get("detail") or {}
    if r.get("link"):
        out.append(f"  compare: {r['link']}")
    if "commits" in d:
        out.append(f"  {d['commits']} commit(s), {'300 or more' if d['files'] >= 300 else d['files']} file(s) changed"
                   + (f", {d['skill_files']} in this skill's folder" if "skill_files" in d else ""))
    if d.get("license_change"):
        out.append(f"  ⚠ license changed: {d['license_change']}")
    elif d.get("license"):
        out.append(f"  license: {d['license']}")
    if d.get("error"):
        out.append(f"  ⚠ the comparison could not be read: {d['error']}")
    return out


def upstream() -> Upstream:
    return Upstream()


def runner():
    """The command runner for vendor CLIs (`claude plugin`, `codex plugin`); tests inject a fake."""
    return lambda argv, timeout=300: core.sh(argv, timeout=timeout)


def merge_agents(rows: list) -> list:
    """One row for the same entry in both agents (a skill both get): agent `claude+codex`."""
    out, at = [], {}
    for r in (dict(x) for x in rows):
        key = (r["kind"], r["name"], r["current"], r["latest"], r["status"])
        if key in at and r["pin_kind"] in ("sha", "version"):
            at[key]["agent"] = "+".join(sorted(set(at[key]["agent"].split("+")) | {r["agent"]}))
            at[key].setdefault("ids", [at[key]["id"]]).append(r["id"])
            continue
        at[key] = r
        out.append(r)
    return out


def _short(ref: str) -> str:
    return ref[:8] if SHA_RE.match(ref or "") else ref


def outdated_lines(rows: list) -> list:
    rows = merge_agents(rows)
    old = [r for r in rows if r["status"] == "outdated"]
    width = max([len(r["name"]) for r in old] + [8])
    lines = [f"{r['name']:<{width}}  {r['kind']:<6} {r['agent']:<12} {_short(r['current'])}"
             + (f" ({r['label']})" if r.get("label") and r["pin_kind"] != "observed" else "")
             + f" → {_short(r['latest'])}  {r.get('link') or ''}".rstrip() for r in old]
    current = [r for r in rows if r["status"] == "current"]
    kept = sum(1 for r in current if r.get("label") == KEPT_CURRENT)
    if current:
        lines.append(f"{len(current)} up to date" + (f" ({kept} {KEPT_CURRENT})" if kept else ""))
    for r in rows:
        if r["status"] == "withdrawn":
            lines.append(f"{r['name']} ({r['agent']} {r['kind']}) is {r['reason']}")
        if r["status"] == "unpinned":
            lines.append(f"{r['name']} ({r['agent']} {r['kind']}) is unpinned: {r['reason']}")
        if r["status"] == "off-branch":
            lines.append(f"{r['name']} ({r['agent']} {r['kind']}) pins a commit that is not on its default branch: "
                         f"{r['reason']}")
    plain = [r for r in rows if r["status"] == "not-comparable"]
    if plain:
        lines.append(f"{len(plain)} not comparable: " +
                     "; ".join(f"{r['name']} ({r['agent']}): {r['reason']}" for r in plain))
    unchecked = [r for r in rows if r["status"] == "unchecked"]
    if unchecked:
        lines.append(f"{len(unchecked)} could not be checked: " +
                     "; ".join(f"{r['name']} ({r['agent']}): {r['reason']}" for r in unchecked))
    return lines


def cmd_outdated(a) -> int:
    from . import ui
    try:
        cat = catalog(team(), user_layer(), skill_groups())
        rows = outdated(cat, upstream(), a.name, a.agent)
    except ExtError as e:
        ui.err(str(e))
        return 2
    if a.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
    else:
        for ln in outdated_lines(rows):
            print(ui.yellow(ln) if "could not be checked" in ln or "not on its default branch" in ln
                  or WITHDRAWN in ln else ln)
        for r in rows if a.name else []:
            if r["status"] == "outdated":
                print("\n".join(detail_lines(r)))
    return 1 if any(r["status"] in ("unchecked", "off-branch", "withdrawn") for r in rows) else 0


def _review(e: Ext, latest: str, up, label: str = "", link: str = "") -> dict:
    r = {"id": e.id, "name": e.name, "kind": e.kind, "agent": e.agent, "pin_kind": e.pin_kind, "current": e.pin,
         "latest": latest, "label": label, "link": link, "status": "outdated"}
    try:
        d = up.compare(e, e.pin, latest, full=True)
        if e.kind == "skill" and "paths" in d:
            prefix = str(e.spec.get("path") or "").rstrip("/") + "/"
            d["skill_files"] = sum(1 for p in d["paths"] if p.startswith(prefix))
        if d.get("license") and _base_license(d["license"]) != _base_license(e.license):
            d["license_change"] = f"{_base_license(e.license)} → {d['license']}"
        r["detail"], r["link"] = d, d.get("link") or link
    except UpstreamError as err:
        r["detail"] = {"error": str(err)}
    return r


def cmd_update(a) -> int:
    """`dev ext update <name> [--to <ref>] --why "…"`: bump a team pin in the devkit checkout, after printing the
    review detail. With --apply: update a vendor marketplace plugin on this Mac."""
    from . import audit, ui
    if not (a.why or "").strip():
        ui.err('dev ext update needs --why "<reason>": it goes in the audit trail and the commit')
        return 2
    if a.apply:
        return _apply_update(a)
    home = core.source_home()
    refusal = checkout_refusal(home)
    if refusal:
        ui.err(refusal)
        return 1
    try:
        cat = catalog(team_at(home), {}, {"all"})
        pinnable = [e for e in cat if e.pin_kind in ("sha", "version")]
        hits = select(pinnable, a.name, a.agent) if any(a.name in (e.id, e.name) for e in pinnable) else \
            select(cat, a.name, a.agent)
    except ExtError as e:
        ui.err(str(e))
        return 2
    pinned = [e for e in hits if e.pin_kind in ("sha", "version")]
    if not pinned:
        ui.err(f"{a.name} is {hits[0].pin_kind}: devkit's config has no pin for it. A vendor marketplace plugin is "
               f"updated on this Mac with dev ext update {a.name} --apply --why \"…\"")
        return 2
    if a.to and pinned[0].pin_kind == "sha" and not SHA_RE.match(a.to):
        ui.err("--to needs a full 40-character commit SHA (not a tag, branch or short SHA)")
        return 2
    if a.to and pinned[0].pin_kind == "version" and not re.match(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?$", a.to):
        ui.err("--to needs an exact version such as 1.13.2")
        return 2
    up, done_, rc = upstream(), set(), 0
    for e in pinned:
        f = _config_file(home, e)
        key = (str(f), e.source, e.pin, e.name if e.kind == "mcp" else "")
        if key in done_:
            continue
        done_.add(key)
        try:
            info = {"ref": a.to} if a.to else up.latest(e)
        except UpstreamError as err:
            ui.err(f"{e.id}: the newest upstream could not be checked ({err}); name it with --to")
            rc = 1
            continue
        new = info["ref"]
        if new == e.pin:
            print(f"{e.name} ({e.agent} {e.kind}) is already at {_short(new)}")
            continue
        if e.pin_kind == "sha":  # only a commit of the default branch, never a fork's served under this name
            try:
                where = up.on_default_branch(e, new)
            except UpstreamError as err:
                ui.err(f"{e.id}: could not check that {new[:12]} is on {e.source}'s default branch ({err}); nothing "
                       f"changed")
                rc = 1
                continue
            if where not in ("behind", "identical"):
                seen = where or "no status"
                ui.err(f"{e.id}: {new[:12]} is not on {e.source}'s default branch (GitHub compare: {seen}). GitHub "
                       f"serves a fork's commits under the parent's name; pin a commit of the default branch. Nothing "
                       f"changed")
                rc = 1
                continue
        r = _review(e, new, up, info.get("label", ""), info.get("link", ""))
        print("\n".join(detail_lines(r)))
        if (r.get("detail") or {}).get("error"):  # no review, no change
            ui.err(f"{e.id}: the review above could not be read, so nothing changed; try again, or check the compare "
                   f"link yourself and name the commit with --to")
            rc = 1
            continue
        f.write_text(bump(f.read_text(), e, new))
        audit.record("ext.update", e.id, f"{e.pin} → {new} in {f.relative_to(home)}", "ok", why=a.why.strip(),
                     layer="team")
        print(f"changed {f.relative_to(home)}: {e.name} {_short(e.pin)} → {_short(new)}")
    if done_ and rc == 0:
        print("next: commit it (dev commit --why …) and open a PR; the Security engineer reviews dependency changes")
    return rc


def _apply_update(a) -> int:
    from . import audit, ui
    try:
        cat = catalog(team(), user_layer(), skill_groups())
        seen = [e for e in cat if e.pin_kind == "observed"]
        hits = select(seen, a.name, a.agent) if any(a.name in (e.id, e.name, e.spec.get("id")) for e in seen) else \
            select(cat, a.name, a.agent)
    except ExtError as e:
        ui.err(str(e))
        return 2
    obs = [e for e in hits if e.pin_kind == "observed"]
    if not obs:
        ui.err(f"{a.name} is pinned in devkit's config ({hits[0].pin_kind}): bump the pin with dev ext update "
               f"{a.name} --to <ref> --why \"…\" on a branch of the devkit checkout, then dev install")
        return 2
    up, run, rc, reviewed = upstream(), runner(), 0, {}
    for row in outdated(obs, up, observed=observe()):
        reviewed[row["id"]] = row
        print("\n".join(detail_lines(row)) if row["status"] == "outdated" else
              f"{row['name']} ({row['agent']}): {row['status']}" + (f" ({row['reason']})" if row["reason"] else ""))
    for e in obs:
        argv = ["claude", "plugin", "update", e.spec["id"]] if e.agent == "claude" else \
            ["codex", "plugin", "add", e.spec["id"]]
        (ok, msg), = apply([("apply", e.id, argv)], run,
                           audit=lambda *x, **k: audit.record(*x, why=a.why.strip(), **k))
        if not ok:
            ui.err(msg)
            rc = _worse(rc, 1)
            continue
        now = observe().get(e.id) or {}
        row = reviewed.get(e.id) or {}
        want = set()
        if row.get("status") in ("outdated", "current"):
            want = {row.get("latest"), row.get("latest_sha")} - {"", None}
        if not want & {now.get("version"), now.get("sha")}:  # accept only what the review above showed
            ui.err(f"{e.name} ({e.agent}) is now {_vs(now)}, which is not what was reviewed above "
                   f"({' '.join(sorted(want)) or 'nothing could be reviewed'}): not recorded as accepted, so it shows "
                   f"as drift. Check it with dev ext outdated {e.name}; dev install accepts it")
            rc = _worse(rc, 1)
            continue
        errors = []
        if not record_lock(e.agent, by="dev ext update --apply", only={e.id}, errors=errors):
            code, reason, fix = _list_failure(errors[-1][1], errors[-1][0], f"dev ext update {a.name} --apply") \
                if errors else (1, "nothing could be recorded for it", "Run dev install to accept it")
            ui.err(f"updated {e.name} ({e.agent}): now {_vs(now)}, but not recorded as accepted: {reason}, so it "
                   f"shows as drift. {fix}")
            rc = _worse(rc, code)
            continue
        print(f"updated {e.name} ({e.agent}): now {_vs(now)}, recorded as accepted"
              + (" · restart the agent to load it" if e.agent == "claude" else ""))
    return rc



# --------------------------------------------------------------------------- the developer's own settings (step 5)

def effective_claude_plugins(t: dict, user: dict = None) -> tuple:
    """(enabled, disabled) `name@marketplace` keys for Claude Code after the team and user layers: what
    `enabledPlugins`, `dev config repair` and the managed lock write. An invalid overlay falls back to the team's."""
    try:
        cat = profile_catalog(t, user, None)
    except ExtError:
        cat = profile_catalog(t, {}, None)
    plugins = [e for e in cat if e.kind == "plugin" and e.agent == "claude"]
    return ({e.spec["id"] for e in plugins if e.enabled}, {e.spec["id"] for e in plugins if not e.enabled})


def effective(agent: str, kind: str, t: dict = None, user: dict = None, groups=None) -> list:
    """This agent's enabled entries of one kind after layering: what `dev install` installs."""
    t = team() if t is None else t
    try:
        cat = profile_catalog(t, user_layer() if user is None else user, skill_groups() if groups is None else groups)
    except ExtError:
        cat = profile_catalog(t, {}, skill_groups() if groups is None else groups)
    return [e for e in cat if e.agent == agent and e.kind == kind and e.enabled]


def overlay_skill_sources(user: dict = None) -> list:
    """The overlay's skills as config/skills.json sources, for the skills step."""
    out = []
    for item in (user_layer() if user is None else user).get("add") or []:  # {}: an overlay that failed validation
        if isinstance(item, dict) and item.get("kind") == "skill":
            _user_items(item)  # validates
            out.append({"repo": item["repo"], "ref": item["ref"], "license": item["license"], "why": item["why"],
                        "agents": list(item.get("agents") or AGENTS), "skills": {item["name"]: item["path"]}})
    return out


def entry_argv(verb: str, e: Ext) -> list:
    """The one command that applies `verb` (add, remove, enable, disable) to `e` on this machine, or [] when the
    skills step does it."""
    pid = e.spec.get("id")
    if e.kind == "plugin" and e.agent == "claude":
        return {"add": ["claude", "plugin", "install", pid, "-s", "user", "-y"],
                "enable": ["claude", "plugin", "enable", pid, "-s", "user"],
                "disable": ["claude", "plugin", "disable", pid, "-s", "user"],
                "remove": ["claude", "plugin", "uninstall", pid, "-s", "user"]}[verb]
    if e.kind == "plugin":  # Codex has no plugin switch: off means removed
        return ["codex", "plugin", "add", pid] if verb in ("add", "enable") else ["codex", "plugin", "remove", pid]
    if e.kind == "mcp":
        if verb in ("remove", "disable"):
            return ["claude", "mcp", "remove", "-s", "user", e.name] if e.agent == "claude" else \
                ["codex", "mcp", "remove", e.name]
        return mcp_add_argv(e.agent, e.name, e.spec)
    return []


def mcp_add_argv(agent: str, name: str, spec: dict) -> list:
    """The agent's own command that registers MCP server `name` as `spec` says: its URL, or its command, arguments and
    environment. Each variable goes after the name and before `--`, where both CLIs read it as the server's
    (`claude mcp add demo -e KEY=value -- npx …`; Codex: `--env KEY=value`). Neither agent passes its own
    environment settings to an MCP server, so an opt-out the server reads must be in `env`."""
    flag = "-e" if agent == "claude" else "--env"
    env = [w for k, v in (spec.get("env") or {}).items() for w in (flag, f"{k}={v}")]
    if agent == "claude":
        return ["claude", "mcp", "add", "-s", "user", "--transport", "http", name, spec["url"]] if spec.get("url") \
            else ["claude", "mcp", "add", "-s", "user", name, *env, "--", spec["command"], *spec.get("args", [])]
    return ["codex", "mcp", "add", name, "--url", spec["url"]] if spec.get("url") else \
        ["codex", "mcp", "add", name, *env, "--", spec["command"], *spec.get("args", [])]


def overlay_change(user: dict, verb: str, ids: list, item: dict = None) -> dict:
    """The overlay after one change: `add` an item, or `remove|enable|disable` catalog ids. Never mutates `user`."""
    u = {k: list(user.get(k) or []) for k in ("add", "remove", "disable", "enable")}
    if verb == "add":
        key = _item_key(item)
        u["add"] = [x for x in u["add"] if _item_key(x) != key] + [item]
        u["remove"] = [x for x in u["remove"] if x not in ids]
    elif verb == "remove":
        mine = [x for x in u["add"] if set(_item_ids(x)) & set(ids)]
        u["add"] = [x for x in u["add"] if x not in mine]
        u["remove"] = sorted(set(u["remove"]) | set(ids))
    elif verb in ("enable", "disable"):
        other = "disable" if verb == "enable" else "enable"
        u[other] = [x for x in u[other] if x not in ids]
        u[verb] = sorted(set(u[verb]) | set(ids))
    return u


def _item_key(item) -> tuple:
    return (item.get("kind"), item.get("agent"), item.get("id") or item.get("name"))


def _item_ids(item) -> list:
    try:
        return [e.id for e in _user_items(item)]
    except ExtError:
        return []


def effective_mcp(agent: str, t: dict = None, user: dict = None) -> dict:
    """{name: spec} of this agent's enabled MCP servers after layering: what setup adds and repair expects."""
    return {e.name: dict(e.spec) for e in effective(agent, "mcp", t, user, {"all"})}


def effective_plugin_ids(agent: str, t: dict = None, user: dict = None) -> list:
    return [e.spec["id"] for e in effective(agent, "plugin", t, user, {"all"})]


def effective_skill_sources(t: dict = None, user: dict = None) -> list:
    """config/skills.json sources after layering (groups are left to the skills step): team sources without the
    skills the overlay removed or disabled, split by agent where only one agent keeps a skill, plus the overlay's."""
    t = team() if t is None else t
    user = user_layer() if user is None else user
    try:
        cat = profile_catalog(t, user, None)
    except ExtError:
        cat, user = profile_catalog(t, {}, None), {}
    on = {e.id for e in cat if e.kind == "skill" and e.enabled}
    out = []
    for src in (t.get("skills") or {}).get("sources") or []:
        base = {k: v for k, v in src.items() if k not in ("skills", "agents")}
        whole, split = {}, []
        for name, rel in (src.get("skills") or {}).items():
            agents = [a for a in (src.get("agents") or AGENTS) if f"skill:{a}:{name}" in on]
            if not agents:
                continue
            if sorted(agents) == sorted(src.get("agents") or AGENTS):
                whole[name] = rel
            else:
                split.append({**base, "agents": agents, "skills": {name: rel}})
        if whole:
            out.append({**base, **({"agents": src["agents"]} if src.get("agents") else {}), "skills": whole})
        out += split
    for s in overlay_skill_sources(user):
        name = next(iter(s["skills"]))
        agents = [a for a in s["agents"] if f"skill:{a}:{name}" in on]
        if agents:
            out.append({**s, "agents": agents})
    return out


def install_skills():
    """The skills step (fetch at the pinned commit, link into both agents), for an overlay skill change."""
    from . import setup
    setup.install_skills(quiet=True)


def _item_from_args(a) -> dict:
    item = {"kind": a.kind, "license": a.license or "", "why": a.why or ""}
    if a.kind == "plugin":
        item.update(id=a.name, agent=a.agent or "")
    elif a.kind == "mcp":
        cmd = shlex.split(a.command or "")
        item["name"] = a.name
        if a.url:
            item["url"] = a.url
        elif cmd:
            item.update(command=cmd[0], args=cmd[1:])
        item["agents"] = [a.agent] if a.agent else list(AGENTS)
    else:
        item.update(name=a.name, repo=a.repo or "", ref=a.ref or "", path=a.path or "",
                    agents=[a.agent] if a.agent else list(AGENTS))
    return item


def cmd_change(a) -> int:
    """`dev ext add|remove|enable|disable`: the developer's overlay (or --team: the repo config; --project: the
    project's Claude settings), then that one entry applied on this Mac."""
    from . import audit, ui
    verb = a.ext_cmd
    if not (a.why or "").strip():
        ui.err(f'dev ext {verb} needs --why "<reason>": it goes in the audit trail')
        return 2
    if getattr(a, "team", False):
        return _team_change(a)
    if getattr(a, "project", False):
        return _project_change(a)
    t, user = team(), user_layer()
    try:
        if verb == "add":
            item = _item_from_args(a)
            ids = [e.id for e in _user_items(item)]
            ours = sorted(set(ids) & {e.id for e in catalog(t, {}, None)})
            if ours:
                ui.err(f"{', '.join(ours)} is in devkit's defaults already: dev ext enable or disable it, or change "
                       f"the team entry on a branch of the devkit checkout (dev ext add --team)")
                return 2
            new = overlay_change(user, "add", ids, item)
        else:
            hits = select(catalog(t, user, None), a.name, a.agent)
            req = [e.id for e in hits if e.required]
            if verb in ("remove", "disable") and req:
                ui.err(f"{', '.join(req)} is required (devkit itself or a security plugin): it cannot be "
                       f"{'removed' if verb == 'remove' else 'disabled'}")
                return 2
            ids = [e.id for e in hits]
            new = overlay_change(user, verb, ids)
        after = {e.id: e for e in catalog(t, new, None)}
    except ExtError as e:
        ui.err(str(e))
        return 2
    try:
        def change(current):
            latest = user_layer(current)
            changed = overlay_change(latest, verb, ids, item if verb == "add" else None)
            catalog(t, changed, None)
            return {**current, "ext": changed}
        written = core.config_update(change)
        after = {e.id: e for e in catalog(t, written["ext"], None)}
        core._config_audit("ext", "validated extension overlay update", "ok")
    except (core.ConfigError, ExtError) as e:
        ui.err(str(e))
        return 1
    targets = [after[i] for i in ids if i in after] if verb != "remove" else hits
    say = lambda *x, **k: audit.record(*x, why=a.why.strip(), layer="user", **k)  # noqa: E731
    acts = [(verb, e.id, entry_argv(verb, e)) for e in targets if entry_argv(verb, e)]
    rc = 0
    for ok, msg in apply(acts, runner(), audit=say):
        print(msg) if ok else ui.err(msg)
        rc = rc if ok else 1
    skills = [e for e in targets if e.kind == "skill"]
    for e in skills:
        say(f"ext.{verb}", e.id, "the skills step links or unlinks it", "ok")
    if skills:
        install_skills()
        print(f"skills relinked: {', '.join(sorted({e.name for e in skills}))}")
    print(f"recorded in your overlay (ext.{verb} in ~/.config/devkit/config.json): dev install and dev config "
          f"repair keep it")
    from . import policy
    if any(e.kind == "plugin" and e.agent == "claude" for e in targets) and policy.lock_status() != "off":
        print("the managed-settings lock forces devkit's plugin set: run dev config lock again to include this")
    return rc


def _project_change(a) -> int:
    from . import audit, ui
    if a.ext_cmd not in ("enable", "disable"):
        ui.err("--project changes only enable and disable, for Claude Code plugins in devkit's catalog")
        return 2
    try:
        hits = [e for e in select(catalog(team(), user_layer(), None), a.name, "claude", kinds=("plugin",))]
    except ExtError as e:
        ui.err(f"{e} (--project takes only Claude Code plugins in devkit's catalog)")
        return 2
    if a.ext_cmd == "disable" and any(e.required for e in hits):
        ui.err(f"{hits[0].id} is required: it cannot be disabled in a project")
        return 2
    acts = [(a.ext_cmd, e.id, ["claude", "plugin", a.ext_cmd, e.spec["id"], "-s", "project"]) for e in hits]
    rc = 0
    for ok, msg in apply(acts, runner(), audit=lambda *x, **k: audit.record(*x, why=a.why.strip(), layer="project",
                                                                             **k)):
        print(msg + " (this project's .claude/settings.json)") if ok else ui.err(msg)
        rc = rc if ok else 1
    return rc


def _team_change(a) -> int:
    """--team: add or remove an entry in the devkit checkout's team configuration, on a branch."""
    from . import audit, ui
    if a.ext_cmd not in ("add", "remove"):
        ui.err("--team takes add and remove; to ship a plugin off by default, edit `disabled` in the agent's "
               "plugins.json on a branch")
        return 2
    home = core.source_home()
    refusal = checkout_refusal(home)
    if refusal:
        ui.err(refusal)
        return 1
    try:
        if a.ext_cmd == "add":
            item = _item_from_args(a)
            entries = _user_items(item)
            changed = _team_add(home, item, entries)
        else:
            hits = [e for e in select(catalog(team_at(home), {}, {"all"}), a.name, a.agent) if e.layer == "team"]
            if any(e.required for e in hits):
                ui.err(f"{hits[0].id} is required: it cannot be removed from devkit's defaults")
                return 2
            changed = _team_remove(home, hits)
        catalog(team_at(home), {}, {"all"})  # the result must still be a valid catalog
    except ExtError as e:
        ui.err(str(e))
        return 2
    for f, eid in changed:
        audit.record(f"ext.{a.ext_cmd}", eid, f"team default, {f}", "ok", why=a.why.strip(), layer="team")
        print(f"{'added to' if a.ext_cmd == 'add' else 'removed from'} {f}: {eid}")
    print("next: commit it (dev commit --why …) and open a PR; the Security engineer reviews it; dev install then "
          + ("installs it" if a.ext_cmd == "add" else "uninstalls it on every Mac (retired)"))
    return 0


def _rw(home: Path, rel: str):
    f = home / "config" / rel
    return f, json.loads(f.read_text())


def _save(f: Path, doc: dict):
    f.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def _team_add(home: Path, item: dict, entries: list) -> list:
    meta = {"why": item["why"], "license": item["license"]}
    out = []
    if item["kind"] == "skill":
        f, doc = _rw(home, "skills.json")
        src = {"repo": item["repo"], "ref": item["ref"], "license": item["license"], "why": item["why"],
               "skills": {item["name"]: item["path"]}}
        if sorted(item.get("agents") or AGENTS) != sorted(AGENTS):
            src["agents"] = list(item["agents"])
        doc["sources"].append(src)
        _save(f, doc)
        return [(str(f.relative_to(home)), e.id) for e in entries]
    for e in entries:
        f, doc = _rw(home, f"{e.agent}/plugins.json")
        if e.kind == "plugin":
            if e.spec["id"] not in doc.setdefault("plugins", []):
                doc["plugins"].append(e.spec["id"])
            doc.setdefault("meta", {})[e.spec["id"]] = meta
            doc["retired"] = [r for r in doc.get("retired") or [] if r != e.spec["id"]]
        else:
            doc.setdefault("mcp", {})[e.name] = dict(e.spec)
            doc.setdefault("meta", {})[f"mcp:{e.name}"] = meta
            doc["retired"] = [r for r in doc.get("retired") or [] if r != f"mcp:{e.name}"]
        if not doc["retired"]:
            doc.pop("retired")
        _save(f, doc)
        out.append((str(f.relative_to(home)), e.id))
    return out


def _team_remove(home: Path, hits: list) -> list:
    out = []
    for e in hits:
        if e.kind == "skill":
            f, doc = _rw(home, "skills.json")
            for src in doc["sources"]:
                if src.get("repo") == e.source and src.get("ref") == e.pin and e.name in src.get("skills", {}):
                    src["skills"].pop(e.name)
            doc["sources"] = [s for s in doc["sources"] if s.get("skills")]
        else:
            f, doc = _rw(home, f"{e.agent}/plugins.json")
            key = e.spec["id"] if e.kind == "plugin" else f"mcp:{e.name}"
            if e.kind == "plugin":
                for lst in ("plugins", "disabled"):
                    doc[lst] = [p for p in doc.get(lst) or [] if p != key]
            else:
                (doc.get("mcp") or {}).pop(e.name, None)
            (doc.get("meta") or {}).pop(key, None)
            doc["retired"] = sorted(set(doc.get("retired") or []) | {key})
        _save(f, doc)
        if (str(f.relative_to(home)), e.id) not in out:
            out.append((str(f.relative_to(home)), e.id))
    return out


# --------------------------------------------------------------------------- dev ext

def _columns(rows: list, cols: list) -> list:
    width = {c: max([len(c)] + [len(str(r.get(c.lower(), ""))) for r in rows]) for c in cols}
    lines = ["  ".join(c.ljust(width[c]) for c in cols).rstrip()]
    for r in rows:
        lines.append("  ".join(str(r.get(c.lower(), "")).ljust(width[c]) for c in cols).rstrip())
    return lines


def rows_for(agent: str = None, all_groups: bool = False, cwd: str = None) -> list:
    t = team()
    cat = catalog(t, user_layer(), None if all_groups else skill_groups())
    rows = status(cat, observe(), read_lock(), project_plugins(cwd), retired_ids(t), managed_plugins())
    return [r for r in rows if not agent or r["agent"] == agent]


def cmd_ls(a) -> int:
    from . import ui
    try:
        rows = rows_for(a.agent, a.all)
    except ExtError as e:
        ui.err(f"the extension catalog is invalid: {e}")
        return 1
    if a.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return 0
    table = [{"name": r["name"], "kind": r["kind"], "agent": r["agent"], "source": r["source"], "pin": pin_text(r),
              "state": r["state"], "on": "yes" if r["enabled"] else "no",
              "license": re.split(r" \(|;", r["license"])[0] or "-",
              "layer": r["layer"]} for r in rows]
    cols = ["NAME", "KIND"] + ([] if a.agent else ["AGENT"]) + ["SOURCE", "PIN", "STATE", "ON", "LICENSE", "LAYER"]
    lines = _columns(table, cols)
    print(lines[0])
    for r, ln in zip(rows, lines[1:]):
        print(ui.yellow(ln) if r["drift"] else ln)
        if a.verbose and r.get("why"):
            print("    " + ui.dim(r["why"]))
        for d in r["drift"]:
            print("    " + ui.yellow(f"⚠ {d['kind']}: {d['detail']}"))
    unpinned = sum(1 for r in rows if r.get("pin_kind") in UNPINNED)
    print(ui.dim(f"{len(rows)} extensions · {unpinned} unpinned (observed or url) · dev ext ls -v adds why"))
    return 0


def acknowledge(items: list) -> bool:
    """Acknowledge acceptances the developer answered for in the terminal that showed them (setup.ask_extension_changes):
    they leave the list, each with its `ext.ack` record. Never for an agent: False, and nothing changes. False too
    when the list could not be written, so they stay listed."""
    from . import audit, state
    if not items or not core.set_by_developer():
        return False
    done = {p.get("record") for p in items}

    def drop(doc):
        doc["pending"] = [p for p in doc.get("pending") or [] if not (isinstance(p, dict) and p.get("record") in done)]
    try:
        state.update(accepted_file(), drop, indent=1)
    except (state.StateBusy, OSError):
        return False
    for p in items:
        audit.record("ext.ack", p["id"], f"acknowledged: {p.get('what') or p['id']}; asked by dev install; tty "
                                         f"{_tty() or 'none'}", "ok", id=p.get("record") or "")
    return True


def cmd_ack(a) -> int:
    """Acknowledge the listed acceptances; the audit trail keeps them. Outside the developer's terminal (an agent),
    it leaves the acceptances made outside a terminal listed: only the developer acknowledges what an agent
    accepted."""
    from . import audit, state, ui
    items = pending_acceptances()
    if not items:
        print("Nothing to acknowledge: no extension was accepted since the last acknowledgement.")
        return 0
    tty, parents = _tty(), _parents()
    where = f"tty {tty or 'none'}; parents: {' ← '.join(parents) or 'unknown'}"
    held = [] if core.set_by_developer() else [p for p in items if not made_in_a_terminal(p)]
    for p in held:
        audit.record("ext.ack", p["id"], f"not acknowledged: {p.get('what') or p['id']} was accepted outside a "
                                         f"terminal, so only `dev ext ack` in a terminal acknowledges it; {where}",
                     "refused", id=p.get("record") or "")
    items = [p for p in items if p not in held]
    if held:
        tell = ui.err if not items else ui.warn
        tell(f"{len(held)} acceptance(s) were made outside a terminal, by an agent, and stay at every session start: "
             f"{accepted_text(held)}. The developer acknowledges them: run `dev ext ack` in a terminal window, "
             f"not through an agent.")
    if not items:
        return 1
    done = {(p["id"], p.get("at"), p.get("record")) for p in items}

    def drop(doc):
        doc["pending"] = [p for p in doc.get("pending") or [] if isinstance(p, dict) and
                          (p.get("id"), p.get("at"), p.get("record")) not in done]
        # every session start for a day shows this acknowledgement, with where it came from, so one the developer
        # did not make shows (last_ack_line)
        doc["last_ack"] = {"at": int(time.time()), "count": len(items), "tty": tty, "parents": parents}
    try:
        state.update(accepted_file(), drop, indent=1)
    except (state.StateBusy, OSError) as e:
        code, reason, fix = _list_failure(e, accepted_file(), "dev ext ack")
        ui.err(f"Nothing acknowledged: {reason}. {fix}.")
        return code
    for p in items:
        audit.record("ext.ack", p["id"], f"acknowledged: {p.get('what') or p['id']}; {where}", "ok",
                     id=p.get("record") or "")
        print(f"  ✓ {p.get('what') or p['id']}")
    try:  # the developer sees it now, on the desktop, as an acceptance: a security notice, which DEVKIT_NO_NOTIFY
        # and progress.notify do not turn off (an agent can set either, and an agent can acknowledge)
        from . import progress
        progress.notify("extension acceptances acknowledged", f"{len(items)} acknowledged; tty "
                        f"{_shown(tty, 40) or 'none'}. Not you? dev audit --action ext.ack", security=True)
    except Exception:
        pass
    print(f"{len(items)} acceptance(s) acknowledged; the audit trail keeps them (`dev audit --action ext`).")
    return 0


def cmd_ext(a) -> int:
    return {"ls": cmd_ls, "outdated": cmd_outdated, "update": cmd_update, "add": cmd_change, "remove": cmd_change,
            "enable": cmd_change, "disable": cmd_change, "ack": cmd_ack}[a.ext_cmd](a)


def register(add):
    """Wire `dev ext` into the parser. `add(name, fn, help)` returns an argparse subparser. No abbreviated options:
    `--apply` and the other words are always written out, so the audit trail and the shell history read the same."""
    p = add("ext", cmd_ext, "Third-party plugins, skills and MCP servers for Claude Code and Codex: ls, outdated, "
                            "update, ack")
    sp = p.add_subparsers(dest="ext_cmd", required=True)
    q = sp.add_parser("ls", allow_abbrev=False,
                      help="every extension: source, pin, installed and enabled state, license, layer")
    q.add_argument("--agent", choices=AGENTS, help="only this agent's extensions")
    q.add_argument("--all", action="store_true", help="also the skill groups this Mac does not install")
    q.add_argument("--json", action="store_true", help="every field, for tools")
    q.add_argument("-v", "--verbose", action="store_true", help="add the one-line why of each entry")
    q = sp.add_parser("outdated", allow_abbrev=False,
                      help="the newest upstream of each entry against its pin, with the changelog or compare link")
    q.add_argument("name", nargs="?", help="one entry: also its commits, changed files and license change")
    q.add_argument("--agent", choices=AGENTS)
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("update", allow_abbrev=False,
                      help="bump a team pin in the devkit checkout (on a branch), or --apply a vendor plugin update "
                           "on this Mac")
    q.add_argument("name", help="a name or a full id (dev ext ls)")
    q.add_argument("--to", help="the new ref: a full commit SHA or an exact version (default: the newest upstream)")
    q.add_argument("--why", help="the reason, recorded in the audit trail; required")
    q.add_argument("--agent", choices=AGENTS)
    q.add_argument("--apply", action="store_true", help="update a vendor marketplace plugin on this Mac and accept "
                                                        "it")
    q = sp.add_parser("add", allow_abbrev=False,
                      help="add your own plugin, skill or MCP server (your overlay; --team: devkit's defaults)")
    q.add_argument("kind", choices=KINDS)
    q.add_argument("name", help="a skill or MCP server name, or a plugin id name@marketplace")
    q.add_argument("--agent", choices=AGENTS, help="only this agent (a plugin needs it; default: both)")
    q.add_argument("--repo", help="skill: owner/repo on GitHub")
    q.add_argument("--ref", help="skill: the full 40-character commit SHA")
    q.add_argument("--path", help="skill: its folder in the repository")
    q.add_argument("--url", help="MCP server: an https URL (remote server)")
    q.add_argument("--license", help="its license, such as MIT (required)")
    q.add_argument("--why", help="why you add it (required, audited)")
    q.add_argument("--team", action="store_true", help="add it to devkit's defaults in the checkout, on a branch")
    q.add_argument("--command", help='MCP server: the command line, quoted, with an exact version, such as '
                                     '"npx -y pkg@1.2.3" or "uvx pkg==1.2.3"')
    for verb, text in (("remove", "remove an extension (your overlay; --team: retire it from devkit's defaults)"),
                       ("enable", "turn an extension on (your overlay; --project: this project's Claude settings)"),
                       ("disable", "turn an extension off (your overlay; --project: this project's Claude settings)")):
        q = sp.add_parser(verb, allow_abbrev=False, help=text)
        q.add_argument("name", help="a name or a full id (dev ext ls)")
        q.add_argument("--agent", choices=AGENTS)
        q.add_argument("--why", help="the reason (required, audited)")
        if verb == "remove":
            q.add_argument("--team", action="store_true", help="retire it from devkit's defaults in the checkout")
        else:
            q.add_argument("--project", action="store_true", help="Claude Code plugins: this project only")
    sp.add_parser("ack", allow_abbrev=False,
                  help="acknowledge extensions accepted since your last session (audited)")
