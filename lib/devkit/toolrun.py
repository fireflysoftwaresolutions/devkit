# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Run the third-party tools devkit uses in projects, at the exact versions `config/tools.json` pins.

`config/tools.json` pins each tool by exact version, with what it takes to check the tool offline: an npm tool's
sha512 integrity and the lockfile devkit commits for its whole tree (`config/tools/<name>/package-lock.json`), a
binary's SHA-256 per platform, an image's digest, a git pin's commit and tag. `run()` installs a tool on first use into
its own folder of devkit's tool cache, `<cache>/<name>@<version>`, and runs it from there. The rules it keeps:

- **npm tools** install with `npm ci --ignore-scripts` from the committed lockfile, with `npm_config_before=<cutoff>`
  as a second layer, never through `npx` or `npm exec` (which resolve the whole tree at run time and check no
  tarball). The folder is the tool's alone, so a tree an earlier install made with scripts on is never reused. The
  lockfile's entry for the tool must carry the pin's integrity, and every package in it a sha512 integrity and a
  tarball on registry.npmjs.org, or the tool does not run. A changed lockfile installs again. A pnpm install counts
  only when its program reports the pinned version, since that program runs whichever platform build it finds.
- **Binaries** download over HTTPS only, redirects included, and run only while their SHA-256 equals the pin's: a file
  that differs is deleted and refused, on the first download and on every later run. From an archive, devkit writes
  the one member the pin names and nothing else, and refuses the whole archive when any member has an absolute path,
  a `..` part, a link or a special file. Python 3.9's `tarfile` has no extraction filter, so each member is checked
  here, and `tarfile`'s own extract is never called.
- **Environment.** Every tool and every install starts without the credentials of the calling environment: no
  variable whose name contains TOKEN, SECRET, KEY, PASSWORD, PASSWD or CREDENTIAL, or starts with AWS_, GH_,
  GITHUB_ or NPM_CONFIG__AUTH, in any letter case. The one exception is NODE_AUTH_TOKEN, which a caller hands to
  pnpm explicitly (`env=`) for the step that installs a team's package scope.

A tool that cannot run as pinned raises `ToolUnavailable` (a refusal, exit 2) whose `fix` says what to do; the runner
never reports a pass for a tool that did not run.
"""
from __future__ import annotations

import contextlib
import datetime
import errno
import fcntl
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import core

PINS = core.DEVKIT_HOME / "config" / "tools.json"
CACHE = core.STATE / "cache" / "tools"
INSTALL_TIMEOUT = 600  # seconds for one `npm ci`
DOWNLOAD_TIMEOUT = 60  # seconds without data before a download fails
MAX_DOWNLOAD = 512 * 1024 * 1024
RELEASE_AGE_DAYS = 7
NPM_MINIMUM = (11, 10, 0)  # the first npm with min-release-age; Node releases that bundle less are not pinned
REGISTRY = "https://registry.npmjs.org/"
KINDS = ("npm", "binary", "image", "git")
# The data model's engine ids: the same ids name a data contract's engine, the skill rules and `new.database`.
ENGINES = ("postgres", "mongodb", "mysql", "mariadb", "sqlserver", "oracle", "sqlite", "valkey", "redis", "dynamodb",
           "cassandra", "scylladb", "elasticsearch", "opensearch", "neo4j", "timescaledb", "influxdb")
# Tools devkit runs on the developer's machine and in CI carry a permissive license. Database images also may carry
# their server's own license: they run as separate servers in containers, and devkit ships none of their code.
LICENSES = ("MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD")
IMAGE_LICENSES = LICENSES + ("PostgreSQL", "GPL-2.0", "SSPL-1.0")
SECRET_WORDS = ("TOKEN", "SECRET", "KEY", "PASSWORD", "PASSWD", "CREDENTIAL")
SECRET_PREFIXES = ("AWS_", "GH_", "GITHUB_", "NPM_CONFIG__AUTH")
REGISTRY_TOKEN = "NODE_AUTH_TOKEN"  # the one credential a caller may hand to one tool
REGISTRY_TOKEN_TOOL = "pnpm"
# Tools whose program must report its pin's version before an install counts: pnpm's program is a shim that runs the
# platform build it finds, so the version it reports is the one that would run.
REPORTS_VERSION = {"pnpm": ["--version"]}
PROBE_TIMEOUT = 60  # seconds for a version probe

_EXACT = re.compile(r"^\d+\.\d+\.\d+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA512 = re.compile(r"^sha512-[A-Za-z0-9+/]{86}==$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_PLATFORM = re.compile(r"^(darwin|linux|windows)-(arm64|amd64|all)$")
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_TARS = (".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")
_MARKER = ".devkit-tool.json"  # written last into an npm tool's folder: the install finished, from this lockfile


class ToolUnavailable(core.Refusal):
    """devkit cannot run the tool as pinned: the message says why, and `fix` what to do instead."""


@dataclass(frozen=True)
class Result:
    """What a tool run returned: its exit code and output, and which pinned tool and version ran."""

    tool: str
    version: str
    code: int
    stdout: str
    stderr: str


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to another HTTPS URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).lower().startswith("https://"):
            raise ToolUnavailable(f"the download of {req.full_url} was redirected to {newurl}, which is not HTTPS",
                                  fix="devkit downloads tools over HTTPS only; report the redirect to the devkit "
                                      "maintainers")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def pins() -> dict:
    """The pins file, parsed. Its invariants are `problems()`; `run()` checks the pin it uses."""
    try:
        data = json.loads(PINS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolUnavailable(f"devkit's pins file {PINS} is missing",
                              fix="reinstall devkit with `dev update`") from None
    except (OSError, ValueError) as e:
        raise ToolUnavailable(f"devkit cannot read its pins file {PINS}: {e}",
                              fix="reinstall devkit with `dev update`") from None
    if not isinstance(data, dict):
        raise ToolUnavailable(f"devkit's pins file {PINS} holds no object", fix="reinstall devkit with `dev update`")
    return data


def problems(data: dict, top: Path) -> list:
    """Every invariant of the pins file `data` that it breaks, with lockfile paths read below `top` (the devkit
    tree). An empty list means every pin is exact, old enough and checkable offline."""
    if not isinstance(data, dict):
        return ["the pins file must hold an object"]
    found = _global_problems(data)
    tools = data.get("tools")
    if not isinstance(tools, dict) or not tools:
        return found + ["tools: must pin at least one tool"]
    for name, pin in tools.items():
        found += _pin_problems(name, pin, data, Path(top))
    return found


def is_secret(name: str) -> bool:
    """Whether an environment variable's name marks a credential no tool may see."""
    upper = name.upper()
    return any(word in upper for word in SECRET_WORDS) or upper.startswith(SECRET_PREFIXES)


def clean_env(base=None) -> dict:
    """`base` (default: this process's environment) without the variables `is_secret` names."""
    return {k: v for k, v in (os.environ if base is None else base).items() if not is_secret(k)}


def download(url: str, dest, mode: int = 0o600) -> None:
    """Download `url` to `dest`, a new file with permissions `mode`, over HTTPS only, redirects included, at most
    MAX_DOWNLOAD bytes. `dest` is created before any connection and never through a link: a file or link already
    there is refused. On any failure nothing devkit wrote stays at `dest`."""
    dest = Path(dest)
    if not str(url).lower().startswith("https://"):
        raise ToolUnavailable(f"devkit downloads tools over HTTPS only, not {url}",
                              fix="the pin in config/tools.json must name an https:// URL")
    try:
        out = _create(dest, mode)
    except OSError as e:
        raise ToolUnavailable(f"devkit cannot create {dest} for a download: {e.strerror}",
                              fix=f"a file or link already at that name is never written through: move it to the "
                                  f"Trash (dev rm --outside {dest}) and run the command again") from None
    request = urllib.request.Request(url, headers={"User-Agent": "devkit-toolrun"})
    try:
        with out, urllib.request.build_opener(HttpsOnlyRedirect).open(request, timeout=DOWNLOAD_TIMEOUT) as response:
            total = 0
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD:
                    raise ToolUnavailable(f"the download of {url} is larger than {MAX_DOWNLOAD} bytes",
                                          fix="report it to the devkit maintainers: no pinned tool is that large")
                out.write(chunk)
    except ToolUnavailable:
        _unlink(dest)
        raise
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        _unlink(dest)
        reason = getattr(e, "reason", None) or e
        raise ToolUnavailable(f"devkit could not download {url}: {reason}",
                              fix="check the network connection and run the command again") from None


def run(tool: str, args, cwd, env=None) -> Result:
    """Run the pinned `tool` with `args` in `cwd`, installing or verifying it first.

    The tool's environment is this process's without credentials (`clean_env`), plus `env`, which may hold
    NODE_AUTH_TOKEN only for pnpm: any other credential in `env` is a caller's mistake (ValueError). Raises
    ToolUnavailable when the tool cannot run as pinned."""
    data = pins()
    tools = data.get("tools") if isinstance(data.get("tools"), dict) else {}
    pin = tools.get(tool)
    if not isinstance(pin, dict):
        raise ToolUnavailable(f"config/tools.json pins no tool named {tool}",
                              fix=f"use one of the pinned tools: {', '.join(sorted(tools)) or 'none'}")
    extra = _extra_env(tool, env)
    version = str(pin.get("version") or "")
    if pin.get("kind") == "npm" and pin.get("project"):
        raise ToolUnavailable(f"{tool} {version} is a project tool, which devkit does not run from its tool cache",
                              fix=f"add {tool} to the project as a devDependency at exactly {version} and run it "
                                  f"from the project's node_modules")
    found = _global_problems(data) + _pin_problems(tool, pin, data, _top())
    if found:
        raise ToolUnavailable(f"the pin of {tool} in config/tools.json does not hold: {'; '.join(found[:3])}",
                              fix="this copy of devkit ships a broken pin: run `dev update`, and report it to the "
                                  "devkit maintainers if the problem stays")
    if pin["kind"] == "npm":
        program = _npm_program(tool, pin, data)
    elif pin["kind"] == "binary":
        program = _binary_program(tool, pin)
    else:
        raise ToolUnavailable(f"{tool} is a {pin['kind']} pin, which devkit does not run as a program",
                              fix=f"read the pin with toolrun.pins() and use its "
                                  f"{'digest' if pin['kind'] == 'image' else 'commit'}")
    proc = _start([str(program), *(str(a) for a in args)], cwd=cwd, env={**clean_env(), **extra})
    return Result(tool, version, proc.returncode, proc.stdout, proc.stderr)


# ── checks of the pins file ─────────────────────────────────────────────────────────────────────────────────────────

def _date(value):
    if not isinstance(value, str) or not _DATE.match(value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def _version(value):
    return tuple(int(part) for part in value.split(".")) if isinstance(value, str) and _EXACT.match(value) else None


def _global_problems(data: dict) -> list:
    found = []
    recorded, cutoff = _date(data.get("recorded")), _date(data.get("cutoff"))
    if recorded is None:
        found.append(f"recorded must be a UTC date (YYYY-MM-DD), not {data.get('recorded')!r}")
    if cutoff is None:
        found.append(f"cutoff must be a UTC date (YYYY-MM-DD), not {data.get('cutoff')!r}")
    if recorded and cutoff and cutoff > recorded - datetime.timedelta(days=RELEASE_AGE_DAYS):
        found.append(f"cutoff {cutoff} must be at least {RELEASE_AGE_DAYS} days before recorded {recorded}")
    if _version(data.get("node")) is None:
        found.append(f"node must be an exact version (24.24.0), not {data.get('node')!r}")
    npm = _version(data.get("node_npm"))
    if npm is None:
        found.append(f"node_npm must be the exact npm version the pinned Node bundles, not {data.get('node_npm')!r}")
    elif npm < NPM_MINIMUM:
        found.append(f"node_npm {data['node_npm']} is below {'.'.join(map(str, NPM_MINIMUM))}: the pinned Node must "
                     f"bundle npm 11.10 or newer")
    return found


def _pin_problems(name: str, pin, data: dict, top: Path) -> list:
    where = f"tools.{name}"
    if not isinstance(pin, dict):
        return [f"{where}: must be an object"]
    kind = pin.get("kind")
    if kind not in KINDS:
        return [f"{where}: kind must be one of {', '.join(KINDS)}, not {kind!r}"]
    found = []
    allowed = IMAGE_LICENSES if kind == "image" else LICENSES
    if (kind != "git" or "license" in pin) and pin.get("license") not in allowed:
        found.append(f"{where}: license {pin.get('license')!r} is not in devkit's allowed list for {kind} pins "
                     f"({', '.join(allowed)})")
    if kind in ("npm", "binary", "git"):
        published, cutoff = _date(pin.get("published")), _date(data.get("cutoff"))
        if published is None:
            found.append(f"{where}: published must be the UTC date (YYYY-MM-DD) the registry records, not "
                         f"{pin.get('published')!r}")
        elif cutoff and published > cutoff:
            found.append(f"{where}: published {published} is after the cutoff {cutoff}")
    if kind in ("npm", "binary") and _version(pin.get("version")) is None:
        found.append(f"{where}: version must be an exact version (1.2.3), not {pin.get('version')!r}")
    checks = {"npm": _npm_problems, "binary": _binary_problems, "image": _image_problems, "git": _git_problems}
    return found + checks[kind](name, pin, where, top)


def _npm_problems(name: str, pin: dict, where: str, top: Path) -> list:
    found = []
    if not _SHA512.match(str(pin.get("integrity") or "")):
        found.append(f"{where}: integrity must be the package's sha512 integrity (sha512-…), not "
                     f"{pin.get('integrity')!r}")
    if "minimum" in pin:
        minimum, version = _version(pin.get("minimum")), _version(pin.get("version"))
        if minimum is None:
            found.append(f"{where}: minimum must be an exact version, not {pin.get('minimum')!r}")
        elif version and version < minimum:
            found.append(f"{where}: version {pin['version']} is below its minimum {pin['minimum']}")
    if pin.get("project"):
        return found
    if not pin.get("bin"):
        found.append(f"{where}: bin must name the program the runner starts")
    rel = pin.get("lockfile")
    if not isinstance(rel, str) or not rel.startswith("config/tools/") or not rel.endswith("/package-lock.json") \
            or ".." in Path(rel).parts:
        return found + [f"{where}: lockfile must name the tool's committed config/tools/<name>/package-lock.json, "
                        f"not {rel!r}"]
    try:
        lock = json.loads((top / rel).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return found + [f"{where}: lockfile {rel} does not exist"]
    except (OSError, ValueError) as e:
        return found + [f"{where}: lockfile {rel} is not readable JSON: {e}"]
    return found + _lock_problems(name, pin, lock, where)


def _lock_problems(name: str, pin: dict, lock, where: str) -> list:
    if not isinstance(lock, dict) or lock.get("lockfileVersion") != 3:
        return [f"{where}: the lockfile must be lockfileVersion 3, not "
                f"{lock.get('lockfileVersion') if isinstance(lock, dict) else lock!r}"]
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        return [f"{where}: the lockfile has no packages"]
    found = []
    root = packages.get("") if isinstance(packages.get(""), dict) else {}
    if root.get("dependencies") != {name: pin.get("version")}:
        found.append(f"{where}: the lockfile's root must depend on {name} {pin.get('version')} alone, not "
                     f"{root.get('dependencies')!r}")
    entry = packages.get(f"node_modules/{name}")
    if not isinstance(entry, dict):
        return found + [f"{where}: the lockfile has no entry for {name}"]
    if entry.get("version") != pin.get("version"):
        found.append(f"{where}: the lockfile's entry for {name} is version {entry.get('version')}, not "
                     f"{pin.get('version')}")
    if entry.get("integrity") != pin.get("integrity"):
        found.append(f"{where}: the lockfile's entry for {name} has integrity {entry.get('integrity')}, not the "
                     f"pin's")
    for key, package in packages.items():
        if not key:
            continue
        if not isinstance(package, dict) or package.get("link"):
            found.append(f"{where}: the lockfile's package {key} is a link, not a registry tarball")
            continue
        if not _SHA512.match(str(package.get("integrity") or "")):
            found.append(f"{where}: the lockfile's package {key} has no sha512 integrity")
        if not str(package.get("resolved") or "").startswith(REGISTRY):
            found.append(f"{where}: the lockfile's package {key} resolves from {package.get('resolved')!r}, not "
                         f"{REGISTRY}")
    return found


def _binary_problems(name: str, pin: dict, where: str, top: Path) -> list:
    assets = pin.get("assets")
    if not isinstance(assets, dict) or not assets:
        return [f"{where}: assets must pin at least one platform's build"]
    found = []
    for key, asset in assets.items():
        at = f"{where}: asset {key}"
        if not _PLATFORM.match(str(key)):
            found.append(f"{at} must be named <os>-<arch> (darwin-arm64, linux-amd64, darwin-all, …)")
        if not isinstance(asset, dict):
            found.append(f"{at} must be an object")
            continue
        url = str(asset.get("url") or "")
        if not url.startswith("https://"):
            found.append(f"{at} must download over https, not {url!r}")
        if not _SHA256.match(str(asset.get("sha256") or "")):
            found.append(f"{at} needs a sha256 of 64 lower-case hex characters")
        archive = url.endswith(_TARS)
        member = asset.get("member")
        if archive and not member:
            found.append(f"{at} is an archive and needs the member to extract")
        if member is not None and not archive:
            found.append(f"{at} names a member, but its URL is no tar archive")
        if member is not None and (not isinstance(member, str) or not member or member.startswith("/")
                                   or ".." in Path(member).parts):
            found.append(f"{at}: member must be a relative path inside the archive, not {member!r}")
    return found


def _image_problems(name: str, pin: dict, where: str, top: Path) -> list:
    found = []
    ref = pin.get("ref")
    if not isinstance(ref, str) or not ref or "@" in ref:
        found.append(f"{where}: ref must be the image reference without its digest (postgres:18-alpine)")
    if not _DIGEST.match(str(pin.get("digest") or "")):
        found.append(f"{where}: digest must be sha256: and 64 lower-case hex characters")
    if pin.get("engine") not in ENGINES:
        found.append(f"{where}: engine {pin.get('engine')!r} is not one of the data model's engine ids")
    if not pin.get("version"):
        found.append(f"{where}: version must name the engine version the digest runs")
    return found


def _git_problems(name: str, pin: dict, where: str, top: Path) -> list:
    found = []
    if not _REPO.match(str(pin.get("repo") or "")):
        found.append(f"{where}: repo must be owner/name")
    if not _COMMIT.match(str(pin.get("commit") or "")):
        found.append(f"{where}: commit must be 40 lower-case hex characters")
    if not pin.get("tag"):
        found.append(f"{where}: tag must name the release tag the commit belongs to")
    return found


# ── installing and verifying ───────────────────────────────────────────────────────────────────────────────────────

def _top() -> Path:
    return PINS.parent.parent


def _extra_env(tool: str, env) -> dict:
    extra = {str(k): str(v) for k, v in (env or {}).items()}
    for key in extra:
        if is_secret(key) and not (key == REGISTRY_TOKEN and tool == REGISTRY_TOKEN_TOOL):
            raise ValueError(f"{key} is a credential: the runner hands {REGISTRY_TOKEN} to {REGISTRY_TOKEN_TOOL} "
                             f"only, and no credential to {tool}")
    return extra


def _folder(tool: str, version: str) -> Path:
    return CACHE / f"{tool.replace('/', '-')}@{version}"


@contextlib.contextmanager
def _locked(folder: Path):
    """One install or check of a tool folder at a time, across devkit processes."""
    locks = CACHE / ".locks"
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / f"{folder.name}.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _remove(folder: Path) -> None:
    """Remove a tool folder, which must lie inside the tool cache."""
    cache = CACHE.resolve()
    if folder.exists() and cache in folder.resolve().parents:
        shutil.rmtree(folder, ignore_errors=True)


def _unlink(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def _create(path: Path, mode: int):
    """Open `path` as a new file for writing, never through a link: O_EXCL refuses any name that exists, a link
    included, and O_NOFOLLOW refuses a link even where O_EXCL would not."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode), "wb")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tail(text: str, lines: int = 3) -> str:
    kept = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return " · ".join(kept[-lines:]) or "no output"


def _installed_version(folder: Path, tool: str):
    try:
        return json.loads((folder / "node_modules" / tool / "package.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def _npm_ready(folder: Path, tool: str, version: str, lock_sha: str, program: Path) -> bool:
    try:
        marker = json.loads((folder / _MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict) and marker.get("lockfile_sha256") == lock_sha and marker.get("version") == version
            and program.is_file() and _installed_version(folder, tool) == version)


def _npm_program(tool: str, pin: dict, data: dict) -> Path:
    version = pin["version"]
    folder = _folder(tool, version)
    program = folder / "node_modules" / ".bin" / pin["bin"]
    lock_bytes = (_top() / pin["lockfile"]).read_bytes()
    lock_sha = hashlib.sha256(lock_bytes).hexdigest()
    with _locked(folder):
        if _npm_ready(folder, tool, version, lock_sha, program):
            return program
        npm = shutil.which("npm", path=os.environ.get("PATH", ""))
        if not npm:
            node = data["node"]
            raise ToolUnavailable(f"npm is not on PATH, so devkit cannot install {tool} {version}",
                                  fix=f"install Node.js {node}, which ships npm {data['node_npm']} (brew install "
                                      f"node@{node.split('.')[0]}, or nvm install {node}), then run the command again")
        _remove(folder)
        folder.mkdir(parents=True, exist_ok=True)
        lock = json.loads(lock_bytes)
        root = lock["packages"][""]
        manifest = {"name": root.get("name") or lock.get("name") or f"devkit-tool-{folder.name}",
                    "version": root.get("version") or "0.0.0", "private": True,
                    "dependencies": root["dependencies"]}
        (folder / "package.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (folder / "package-lock.json").write_bytes(lock_bytes)
        env = {**clean_env(), "npm_config_before": data["cutoff"], "npm_config_ignore_scripts": "true",
               "npm_config_audit": "false", "npm_config_fund": "false", "npm_config_update_notifier": "false"}
        try:
            proc = subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=str(folder),
                                  env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=INSTALL_TIMEOUT)
        except subprocess.TimeoutExpired:
            _remove(folder)
            raise ToolUnavailable(f"npm ci did not finish installing {tool} {version} in {INSTALL_TIMEOUT} s",
                                  fix="check the network connection and run the command again") from None
        if proc.returncode != 0:
            _remove(folder)
            raise ToolUnavailable(f"npm ci could not install {tool} {version}: {_tail(proc.stderr or proc.stdout)}",
                                  fix="check the network connection and the registry npm uses (`npm config get "
                                      "registry`), then run the command again")
        installed = _installed_version(folder, tool)
        if installed != version or not program.is_file():
            _remove(folder)
            raise ToolUnavailable(f"npm ci installed {tool} {installed or 'nothing'} without its {pin['bin']} program, "
                                  f"not {version}",
                                  fix="report it to the devkit maintainers: the committed lockfile does not install "
                                      "the pinned tool")
        _reported_version(tool, version, program, folder)
        (folder / _MARKER).write_text(json.dumps({"tool": tool, "version": version, "lockfile_sha256": lock_sha}),
                                      encoding="utf-8")
    return program


def _start(command: list, cwd, env: dict, timeout=None) -> subprocess.CompletedProcess:
    """Start a tool's program and wait for it, with its output captured as text."""
    options = dict(cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=timeout)
    try:
        return subprocess.run(command, **options)
    except OSError as e:
        if e.errno != errno.ENOEXEC:
            raise
        # A script with no #! line (pnpm 12's own program is one, on purpose): a shell and execvp run it with
        # /bin/sh, but subprocess starts programs with execve, which does not.
        return subprocess.run(["/bin/sh", *command], **options)


def _reported_version(tool: str, version: str, program: Path, folder: Path) -> None:
    """Refuse an install whose program reports another version than its pin, for the tools REPORTS_VERSION names."""
    if tool not in REPORTS_VERSION:
        return
    try:
        proc = _start([str(program), *REPORTS_VERSION[tool]], cwd=folder, env=clean_env(), timeout=PROBE_TIMEOUT)
        reported = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
    except subprocess.TimeoutExpired:
        reported = f"nothing in {PROBE_TIMEOUT} s"
    if reported != version:
        _remove(folder)
        raise ToolUnavailable(f"the pinned {tool} {version} reports version {reported or 'nothing'} when devkit "
                              f"starts it; devkit removed the install",
                              fix="run the command again; if it reports the other version again, report it to the "
                                  "devkit maintainers with this message")


def _platform() -> tuple:
    system = "darwin" if sys.platform == "darwin" else "linux" if sys.platform.startswith("linux") else \
        "windows" if sys.platform.startswith("win") else sys.platform
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64", "amd64": "amd64"}.get(machine, machine)
    return system, arch


def _asset(tool: str, pin: dict) -> dict:
    system, arch = _platform()
    assets = pin["assets"]
    for key in (f"{system}-{arch}", f"{system}-all"):
        if key in assets:
            return assets[key]
    raise ToolUnavailable(f"{tool} {pin['version']} has no pinned build for {system}-{arch}",
                          fix=f"config/tools.json pins builds for {', '.join(sorted(assets))}: run it on one of "
                              f"those, or in CI")


def _mismatch(tool: str, pin: dict, path: Path, actual: str, expected: str) -> ToolUnavailable:
    _unlink(path)
    return ToolUnavailable(f"{tool} {pin['version']}: the SHA-256 of {path.name} is {actual}, but config/tools.json "
                           f"pins {expected}; devkit deleted {path}",
                           fix="run the command again to download it afresh; if it differs again, the published "
                               "file changed: do not use it, and report it to the devkit maintainers")


def _fetch(tool: str, pin: dict, asset: dict, dest: Path, mode: int) -> None:
    """Download an asset to `dest` with permissions `mode`, and keep it only when its SHA-256 equals the pin's."""
    part = dest.with_name(f".{dest.name}.part")
    _unlink(part)  # a stale part, or a link left at its name: removed itself, never followed
    download(asset["url"], part, mode)
    actual = _sha256(part)
    if actual != asset["sha256"]:
        raise _mismatch(tool, pin, part, actual, asset["sha256"])
    os.replace(part, dest)


def _unsafe(member: tarfile.TarInfo) -> str:
    name = member.name
    if name.startswith("/") or os.path.isabs(name):
        return "an absolute path"
    if ".." in Path(name).parts:
        return "a path with .."
    if member.issym() or member.islnk():
        return "a link"
    if not (member.isfile() or member.isdir()):
        return "not a regular file"
    return ""


def _member(tool: str, pin: dict, archive: Path, wanted: str) -> bytes:
    """The bytes of the archive's member `wanted`, after every member of the archive was found safe."""
    def refuse(message: str) -> ToolUnavailable:
        _unlink(archive)
        return ToolUnavailable(f"{tool} {pin['version']}: the archive {archive.name} {message}",
                               fix="do not extract it by hand: report it to the devkit maintainers")
    try:
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            for member in members:
                why = _unsafe(member)
                if why:
                    raise refuse(f"has a member devkit will not extract: {member.name!r} ({why})")
            found = [m for m in members if m.isfile() and os.path.normpath(m.name) == os.path.normpath(wanted)]
            if not found:
                raise refuse(f"has no file named {wanted}")
            handle = tar.extractfile(found[0])
            data = handle.read(MAX_DOWNLOAD + 1) if handle else b""
    except (tarfile.TarError, OSError, EOFError) as e:
        raise refuse(f"cannot be read as a tar archive: {e}") from None
    if len(data) > MAX_DOWNLOAD:
        raise refuse(f"has a member {wanted} larger than {MAX_DOWNLOAD} bytes")
    return data


def _write_program(path: Path, data: bytes) -> None:
    """Write an extracted program as a new file, executable by this user alone, then move it into place."""
    part = path.with_name(f".{path.name}.part")
    _unlink(part)
    with _create(part, 0o700) as out:
        out.write(data)
    os.replace(part, path)


def _binary_program(tool: str, pin: dict) -> Path:
    asset = _asset(tool, pin)
    folder = _folder(tool, pin["version"])
    program = folder / (pin.get("bin") or tool)
    with _locked(folder):
        folder.mkdir(parents=True, exist_ok=True)
        if not asset.get("member"):
            if program.is_file():
                actual = _sha256(program)
                if actual != asset["sha256"]:
                    raise _mismatch(tool, pin, program, actual, asset["sha256"])
            else:
                _fetch(tool, pin, asset, program, 0o700)  # a program this user alone may run
            return program
        archive = folder / asset["url"].rsplit("/", 1)[-1]
        if archive.is_file():
            actual = _sha256(archive)
            if actual != asset["sha256"]:
                _unlink(program)
                raise _mismatch(tool, pin, archive, actual, asset["sha256"])
        else:
            _fetch(tool, pin, asset, archive, 0o600)
        data = _member(tool, pin, archive, asset["member"])
        if program.is_file():
            if _sha256(program) != hashlib.sha256(data).hexdigest():
                _unlink(program)
                raise ToolUnavailable(f"{tool} {pin['version']}: {program} differs from the member {asset['member']} "
                                      f"of the verified archive; devkit deleted it",
                                      fix="run the command again: devkit extracts it afresh from the archive")
        else:
            _write_program(program, data)
    return program
