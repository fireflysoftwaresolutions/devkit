# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The pinned tool runner: config/tools.json, its tool lockfiles, and how devkit installs and runs each tool.

The external programs are stand-ins on PATH that record their arguments, working folder and environment (a fake
`npm` that lays out `node_modules` from the lockfile it is given, and fake tools), and the one network call, the
binary download, is replaced at its boundary, so every test runs offline and can fail for a real bug in the runner.
"""
import base64
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import core, toolrun  # noqa: E402

REAL_DOWNLOAD = toolrun.download
PLATFORMS = ("darwin-arm64", "darwin-amd64", "linux-amd64", "linux-arm64")
SECRETS = {"GH_TOKEN": "gh-secret", "GITHUB_TOKEN": "ghs-secret", "AWS_SECRET_ACCESS_KEY": "aws-secret",
           "AWS_PROFILE": "prod", "NODE_AUTH_TOKEN": "npm-secret", "NPM_TOKEN": "npm-secret-2",
           "MY_API_KEY": "key-secret", "DB_PASSWORD": "pw-secret", "npm_config__authToken": "npm-secret-3"}


def integrity(seed: str) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(seed.encode()).digest()).decode()


TOOL_INTEGRITY = integrity("@scope/tool@1.2.3")
PNPM_INTEGRITY = integrity("pnpm@12.30.1")


def tool_script(log: Path, version: str = "") -> str:
    """A fake tool: records how it was started, prints one line, and exits with the code `exit N` asks for. With a
    `version`, it answers `--version` with it, unrecorded, as a probe of the tool."""
    return (f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"if {version!r} and sys.argv[1:] == ['--version']:\n"
            f"    print({version!r})\n"
            "    sys.exit(0)\n"
            f"with open({str(log)!r}, 'a') as f:\n"
            "    f.write(json.dumps({'tool': os.path.basename(sys.argv[0]), 'argv': sys.argv[1:],"
            " 'cwd': os.getcwd(), 'env': dict(os.environ)}) + '\\n')\n"
            "print('ran ' + os.path.basename(sys.argv[0]) + ' ' + ' '.join(sys.argv[1:]))\n"
            "sys.exit(int(sys.argv[2]) if sys.argv[1:2] == ['exit'] else 0)\n")


def fake_npm(folder: Path, log: Path, tool_log: Path, behavior: str = "install") -> None:
    """An `npm` that records each call; for `ci` it lays out node_modules from the lockfile in its working folder,
    with each package's bins as fake tools that report their package's version. `behavior` "fail" exits 1 as npm does
    on a failed fetch; "hang" waits until it is killed; "sh-bin" writes the bins as sh scripts with no #! line;
    "wrong-version" makes every bin report 12.16.1."""
    folder.mkdir(parents=True, exist_ok=True)
    script = (f"#!{sys.executable}\n"
              "import json, os, signal, sys\n"
              "lock = open('package-lock.json').read() if os.path.exists('package-lock.json') else None\n"
              "manifest = open('package.json').read() if os.path.exists('package.json') else None\n"
              f"with open({str(log)!r}, 'a') as f:\n"
              "    f.write(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'env': dict(os.environ),"
              " 'lockfile': lock, 'manifest': manifest}) + '\\n')\n"
              f"behavior = {behavior!r}\n"
              "if behavior == 'fail':\n"
              "    sys.stderr.write('npm error code E404\\nnpm error 404 Not Found\\n')\n"
              "    sys.exit(1)\n"
              "if behavior == 'hang':\n"
              "    signal.pause()\n"
              f"tool = {tool_script(tool_log, '@VERSION@')!r}\n"
              "if behavior == 'sh-bin':\n"
              "    tool = 'if [ \"$1\" = --version ]; then echo @VERSION@; else echo \"ran sh $*\"; fi\\n'\n"
              "for key, entry in json.loads(lock)['packages'].items():\n"
              "    if not key:\n"
              "        continue\n"
              "    os.makedirs(key, exist_ok=True)\n"
              "    with open(os.path.join(key, 'package.json'), 'w') as f:\n"
              "        json.dump({'name': key.split('node_modules/')[-1], 'version': entry['version']}, f)\n"
              "    for name in entry.get('bin') or {}:\n"
              "        os.makedirs(os.path.join('node_modules', '.bin'), exist_ok=True)\n"
              "        path = os.path.join('node_modules', '.bin', name)\n"
              "        with open(path, 'w') as f:\n"
              "            f.write(tool.replace('@VERSION@', '12.16.1' if behavior == 'wrong-version'"
              " else entry['version']))\n"
              "        os.chmod(path, 0o755)\n")
    npm = folder / "npm"
    npm.write_text(script)
    npm.chmod(0o755)


def lockfile(name: str, version: str, root_integrity: str, bin_name: str, **extra) -> dict:
    slug = name.replace("/", "-").lstrip("@")
    return {
        "name": f"devkit-tool-{slug}", "version": "0.0.0", "lockfileVersion": 3, "requires": True,
        "packages": {
            "": {"name": f"devkit-tool-{slug}", "version": "0.0.0", "dependencies": {name: version}},
            f"node_modules/{name}": {
                "version": version, "license": "MIT", "bin": {bin_name: "bin/cli.js"},
                "resolved": f"https://registry.npmjs.org/{name}/-/{name.split('/')[-1]}-{version}.tgz",
                "integrity": root_integrity, **extra},
            "node_modules/left-pad": {
                "version": "1.3.0", "license": "WTFPL",
                "resolved": "https://registry.npmjs.org/left-pad/-/left-pad-1.3.0.tgz",
                "integrity": integrity("left-pad@1.3.0")},
        },
    }


def tar_bytes(members) -> bytes:
    """A .tar.gz built from (name, kind, payload): kind "file" with bytes, "symlink" or "hardlink" with a target."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, kind, payload in members:
            info = tarfile.TarInfo(name)
            if kind == "file":
                info.size = len(payload)
                info.mode = 0o755
                tar.addfile(info, io.BytesIO(payload))
            else:
                info.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                info.linkname = payload
                tar.addfile(info)
    return out.getvalue()


class Sandbox(unittest.TestCase):
    """A temporary devkit tree (config/tools.json and its lockfiles), a tool cache, fakes on PATH, and secrets in
    the environment."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="toolrun-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.top = self.tmp / "devkit"
        self.cache = self.tmp / "cache"
        self.bin = self.tmp / "bin"
        self.npm_log = self.tmp / "npm.log"
        self.tool_log = self.tmp / "tool.log"
        self.work = self.tmp / "work"
        self.work.mkdir()
        fake_npm(self.bin, self.npm_log, self.tool_log)
        self.binary = tool_script(self.tool_log).encode()
        self.archive = tar_bytes([("arctool", "file", self.binary), ("README.md", "file", b"read me\n")])
        self.downloads = {}
        self.pins = self.baseline()
        self.write()
        env = {"PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin", "LANG": "en_US.UTF-8", **SECRETS}
        for patcher in (mock.patch.object(toolrun, "PINS", self.top / "config" / "tools.json"),
                        mock.patch.object(toolrun, "CACHE", self.cache),
                        mock.patch.object(toolrun, "download", self.fake_download),
                        mock.patch.dict(os.environ, env)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def baseline(self) -> dict:
        sha = hashlib.sha256(self.binary).hexdigest()
        arc = hashlib.sha256(self.archive).hexdigest()
        return {
            "about": "test pins", "recorded": "2026-12-28", "cutoff": "2026-12-21",
            "node": "24.24.0", "node_npm": "11.21.3",
            "tools": {
                "@scope/tool": {"kind": "npm", "version": "1.2.3", "bin": "tool", "integrity": TOOL_INTEGRITY,
                                "lockfile": "config/tools/@scope-tool/package-lock.json", "published": "2026-12-01",
                                "license": "MIT"},
                "pnpm": {"kind": "npm", "version": "12.30.1", "minimum": "12.22.0", "bin": "pnpm",
                         "integrity": PNPM_INTEGRITY, "lockfile": "config/tools/pnpm/package-lock.json",
                         "published": "2026-12-17", "license": "MIT"},
                "cruiser": {"kind": "npm", "version": "18.9.1", "project": True, "integrity": integrity("cruiser"),
                            "published": "2026-12-08", "license": "MIT"},
                "bintool": {"kind": "binary", "version": "2.0.0", "published": "2026-12-07", "license": "Apache-2.0",
                            "assets": {p: {"url": f"https://example.invalid/bintool-{p}", "sha256": sha}
                                       for p in PLATFORMS}},
                "arctool": {"kind": "binary", "version": "1.46.0", "published": "2026-12-16", "license": "Apache-2.0",
                            "assets": {p: {"url": f"https://example.invalid/arctool_{p}.tar.gz", "sha256": arc,
                                           "member": "arctool"} for p in PLATFORMS}},
                "db": {"kind": "image", "engine": "mongodb", "ref": "mongo:9.0", "version": "9.0.9",
                       "digest": "sha256:" + "a" * 64, "license": "SSPL-1.0"},
                "starter": {"kind": "git", "repo": "owner/starter", "commit": "b" * 40, "tag": "v1.0.0",
                            "published": "2026-12-20", "license": "MIT"},
            },
        }

    def write(self, pins=None, locks=None):
        pins = self.pins if pins is None else pins
        locks = locks or {"@scope/tool": lockfile("@scope/tool", "1.2.3", TOOL_INTEGRITY, "tool"),
                          "pnpm": lockfile("pnpm", "12.30.1", PNPM_INTEGRITY, "pnpm")}
        (self.top / "config").mkdir(parents=True, exist_ok=True)
        (self.top / "config" / "tools.json").write_text(json.dumps(pins, indent=2))
        for name, lock in locks.items():
            path = self.top / pins["tools"][name]["lockfile"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(lock, indent=2))

    def fake_download(self, url, dest, mode=0o600):
        """The network boundary: serves the fixture's bytes, creating the file with the permissions asked for."""
        self.downloads[url] = self.downloads.get(url, 0) + 1
        with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "wb") as out:
            out.write(self.archive if url.endswith(".tar.gz") else self.served.get(url, self.binary))

    served = {}

    def calls(self, log):
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def one(self, log):
        """The single call a fake recorded; fails on an assertion when there is none, or more than one."""
        calls = self.calls(log)
        self.assertEqual(len(calls), 1, f"expected one call in {log.name}, got {len(calls)}")
        return calls[0]

    def assertNoSecrets(self, env, allowed=()):
        leaked = sorted(k for k in SECRETS if k in env and k not in allowed)
        self.assertEqual(leaked, [], f"the tool saw {leaked}")


class PinsFileKeepsItsInvariants(Sandbox):
    """PRAC-AC-1: every pin is exact, old enough, and verifiable offline."""

    def test_prac_ac_1_each_broken_invariant_is_reported(self):
        """PRAC-AC-1, PRAC-AC-107: a valid file has no problems, and each invariant it can break is named, a pnpm
        pin below its minimum among them."""
        self.assertEqual(toolrun.problems(self.pins, self.top), [])

        def tool(name, **change):
            def apply(p):
                p["tools"][name].update(change)
            return apply

        def drop(name, key):
            def apply(p):
                p["tools"][name].pop(key)
            return apply

        def asset(name, **change):
            def apply(p):
                for a in p["tools"][name]["assets"].values():
                    a.update(change)
            return apply

        def asset_drop(name, key):
            def apply(p):
                for a in p["tools"][name]["assets"].values():
                    a.pop(key)
            return apply

        def top_level(**change):
            def apply(p):
                p.update(change)
            return apply

        def lock_entry(**change):
            def apply(lock):
                lock["packages"]["node_modules/@scope/tool"].update(change)
            return apply

        def lock_dep(**change):
            def apply(lock):
                lock["packages"]["node_modules/left-pad"].update(change)
            return apply

        def lock_top(**change):
            def apply(lock):
                lock.update(change)
            return apply

        cases = [
            ("published after the cutoff", tool("@scope/tool", published="2026-12-22"), None, "after the cutoff"),
            ("published not a date", tool("pnpm", published="…"), None, "published"),
            ("cutoff too close to recorded", top_level(cutoff="2026-12-22"), None, "7 days"),
            ("recorded not a date", top_level(recorded="soon"), None, "recorded"),
            ("npm pin without integrity", drop("@scope/tool", "integrity"), None, "integrity"),
            ("integrity not sha512", tool("cruiser", integrity="sha1-abc="), None, "sha512"),
            ("npm pin without lockfile", drop("@scope/tool", "lockfile"), None, "lockfile"),
            ("version not exact", tool("@scope/tool", version="^1.2.3"), None, "exact"),
            ("lockfile root entry has another integrity", None, lock_entry(integrity=integrity("other")),
             "integrity"),
            ("lockfile root entry has another version", None, lock_entry(version="1.2.4"), "1.2.4"),
            ("a locked package without sha512", None, lock_dep(integrity="sha1-deadbeef"), "left-pad"),
            ("a locked package from another host", None,
             lock_dep(resolved="https://evil.example/left-pad-1.3.0.tgz"), "registry.npmjs.org"),
            ("lockfile version 2", None, lock_top(lockfileVersion=2), "lockfileVersion"),
            ("pnpm below its own minimum", tool("pnpm", version="12.21.9"), None, "minimum"),
            ("binary asset without sha256", asset_drop("bintool", "sha256"), None, "sha256"),
            ("binary asset over http", asset("bintool", url="http://example.invalid/bintool"), None, "https"),
            ("archive without a member", asset_drop("arctool", "member"), None, "member"),
            ("image without a digest", drop("db", "digest"), None, "digest"),
            ("image with an unknown engine", tool("db", engine="foodb"), None, "engine"),
            ("git pin with a short commit", tool("starter", commit="abc123"), None, "40"),
            ("git pin without a tag", drop("starter", "tag"), None, "tag"),
            ("node not exact", top_level(node="24"), None, "node"),
            ("node bundles an npm without the release-age settings", top_level(node_npm="11.9.0"), None, "11.10"),
            ("a license outside the allowed list", tool("@scope/tool", license="GPL-3.0"), None, "license"),
            ("an image license on a tool devkit runs", tool("bintool", license="SSPL-1.0"), None, "license"),
        ]
        for label, change_pins, change_lock, expected in cases:
            with self.subTest(label):
                pins = json.loads(json.dumps(self.pins))
                if change_pins:
                    change_pins(pins)
                lock = lockfile("@scope/tool", "1.2.3", TOOL_INTEGRITY, "tool")
                if change_lock:
                    change_lock(lock)
                self.write(self.pins, {"@scope/tool": lock, "pnpm": lockfile("pnpm", "12.30.1", PNPM_INTEGRITY,
                                                                             "pnpm")})
                found = toolrun.problems(pins, self.top)
                self.assertTrue(any(expected in problem for problem in found), f"{label}: {found}")

    def test_prac_ac_1_an_unknown_tool_and_a_project_tool_are_not_run(self):
        """PRAC-AC-1: the runner runs only pins it can install itself; a project tool runs from the project."""
        with self.assertRaises(toolrun.ToolUnavailable) as unknown:
            toolrun.run("nope", [], self.work)
        self.assertIn("nope", str(unknown.exception))
        with self.assertRaises(toolrun.ToolUnavailable) as project:
            toolrun.run("cruiser", [], self.work)
        self.assertIn("devDependency", str(project.exception) + project.exception.fix)
        self.assertEqual(self.calls(self.npm_log), [])


class NpmToolsInstallFromTheCommittedLockfile(Sandbox):
    """PRAC-AC-2: `npm ci --ignore-scripts` with the committed lockfile, in the tool's own folder, with the cutoff."""

    def test_prac_ac_2_npm_ci_gets_the_committed_lockfile_in_the_tools_own_folder(self):
        """PRAC-AC-2"""
        result = toolrun.run("@scope/tool", ["new", "shop"], self.work)
        install = self.one(self.npm_log)
        self.assertEqual(install["argv"][:2], ["ci", "--ignore-scripts"])
        self.assertEqual(Path(install["cwd"]).resolve(), (self.cache / "@scope-tool@1.2.3").resolve())
        committed = (self.top / "config" / "tools" / "@scope-tool" / "package-lock.json").read_text()
        self.assertEqual(install["lockfile"], committed)
        self.assertEqual(json.loads(install["manifest"])["dependencies"], {"@scope/tool": "1.2.3"})
        self.assertEqual(install["env"].get("npm_config_before"), "2026-12-21")
        self.assertEqual(install["env"].get("npm_config_ignore_scripts"), "true")
        self.assertNoSecrets(install["env"])
        ran = self.one(self.tool_log)
        self.assertEqual((ran["tool"], ran["argv"]), ("tool", ["new", "shop"]))
        self.assertEqual(Path(ran["cwd"]).resolve(), self.work.resolve())
        self.assertEqual((result.tool, result.version, result.code), ("@scope/tool", "1.2.3", 0))
        self.assertEqual(result.stdout.strip(), "ran tool new shop")

    def test_prac_ac_2_the_install_is_reused_until_the_committed_lockfile_changes(self):
        """PRAC-AC-2: a second run starts no npm; a new committed lockfile installs again."""
        toolrun.run("@scope/tool", ["a"], self.work)
        second = toolrun.run("@scope/tool", ["exit", "3"], self.work)
        self.assertEqual(len(self.calls(self.npm_log)), 1)
        self.assertEqual(second.code, 3)
        lock = lockfile("@scope/tool", "1.2.3", TOOL_INTEGRITY, "tool")
        lock["packages"]["node_modules/left-pad"]["version"] = "1.3.1"
        lock["packages"]["node_modules/left-pad"]["integrity"] = integrity("left-pad@1.3.1")
        self.write(locks={"@scope/tool": lock, "pnpm": lockfile("pnpm", "12.30.1", PNPM_INTEGRITY, "pnpm")})
        toolrun.run("@scope/tool", ["b"], self.work)
        installs = self.calls(self.npm_log)
        self.assertEqual(len(installs), 2)
        self.assertIn('"1.3.1"', installs[1]["lockfile"])

    def test_prac_ac_2_a_lockfile_that_does_not_match_the_pin_is_refused_before_npm_starts(self):
        """PRAC-AC-2: the lockfile's entry for the tool must carry the pin's integrity."""
        self.write(locks={"@scope/tool": lockfile("@scope/tool", "1.2.3", integrity("swapped"), "tool"),
                          "pnpm": lockfile("pnpm", "12.30.1", PNPM_INTEGRITY, "pnpm")})
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("@scope/tool", [], self.work)
        self.assertEqual(refused.exception.code, 2)
        self.assertIn("integrity", str(refused.exception))
        self.assertEqual(self.calls(self.npm_log), [])
        self.assertEqual(self.calls(self.tool_log), [])

    def test_prac_ac_2_a_failed_install_is_refused_and_leaves_nothing_to_reuse(self):
        """PRAC-AC-2: npm's error is shown, and the next run installs from scratch."""
        fake_npm(self.bin, self.npm_log, self.tool_log, behavior="fail")
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("@scope/tool", [], self.work)
        self.assertIn("404", str(refused.exception))
        self.assertFalse((self.cache / "@scope-tool@1.2.3").exists())
        fake_npm(self.bin, self.npm_log, self.tool_log)
        self.assertEqual(toolrun.run("@scope/tool", ["x"], self.work).code, 0)
        self.assertEqual(len(self.calls(self.npm_log)), 2)

    def test_prac_ac_2_a_program_without_a_shebang_line_runs_with_sh(self):
        """PRAC-AC-2: pnpm 12's own program is a shell script with no #! line, which a shell runs with /bin/sh."""
        fake_npm(self.bin, self.npm_log, self.tool_log, behavior="sh-bin")
        result = toolrun.run("pnpm", ["store", "path"], self.work)
        self.assertEqual((result.code, result.stdout.strip()), (0, "ran sh store path"))

    def test_prac_ac_2_an_install_that_hangs_is_stopped_and_refused(self):
        """PRAC-AC-2: npm ci runs under a time limit."""
        fake_npm(self.bin, self.npm_log, self.tool_log, behavior="hang")
        with mock.patch.object(toolrun, "INSTALL_TIMEOUT", 1):
            with self.assertRaises(toolrun.ToolUnavailable) as refused:
                toolrun.run("@scope/tool", [], self.work)
        self.assertIn("did not finish", str(refused.exception))
        self.assertFalse((self.cache / "@scope-tool@1.2.3").exists())


class BinariesMatchTheirChecksum(Sandbox):
    """PRAC-AC-3: a binary runs only while its SHA-256 equals the pin's."""

    def test_prac_ac_3_a_cached_binary_that_differs_from_the_pin_is_refused_and_deleted(self):
        """PRAC-AC-3"""
        toolrun.run("bintool", ["--version"], self.work)
        cached = self.cache / "bintool@2.0.0" / "bintool"
        self.assertTrue(cached.is_file())
        cached.write_bytes(self.binary + b"# tampered\n")
        expected = self.pins["tools"]["bintool"]["assets"]["linux-amd64"]["sha256"]
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("bintool", ["--version"], self.work)
        self.assertEqual(refused.exception.code, 2)
        self.assertIn("bintool", str(refused.exception))
        self.assertIn(expected, str(refused.exception))
        self.assertFalse(cached.exists())
        self.assertEqual(len(self.calls(self.tool_log)), 1)

    def test_prac_ac_3_a_download_that_differs_from_the_pin_is_refused_and_deleted(self):
        """PRAC-AC-3"""
        self.served = {f"https://example.invalid/bintool-{p}": b"#!/bin/sh\necho swapped\n" for p in PLATFORMS}
        expected = self.pins["tools"]["bintool"]["assets"]["linux-amd64"]["sha256"]
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("bintool", [], self.work)
        self.assertEqual(refused.exception.code, 2)
        self.assertIn(expected, str(refused.exception))
        folder = self.cache / "bintool@2.0.0"
        self.assertEqual([p.name for p in folder.iterdir()] if folder.exists() else [], [])
        self.assertEqual(self.calls(self.tool_log), [])

    def test_prac_ac_3_a_verified_binary_is_downloaded_once_and_runs_with_its_arguments(self):
        """PRAC-AC-3"""
        first = toolrun.run("bintool", ["lint", "a.sql"], self.work)
        second = toolrun.run("bintool", ["exit", "4"], self.work)
        self.assertEqual(sum(self.downloads.values()), 1)
        self.assertEqual((first.code, first.stdout.strip(), second.code), (0, "ran bintool lint a.sql", 4))
        self.assertEqual((first.tool, first.version), ("bintool", "2.0.0"))

    def test_prac_ac_3_a_platform_without_a_pinned_build_is_refused(self):
        """PRAC-AC-3: no asset for this machine means no download at all."""
        self.pins["tools"]["bintool"]["assets"] = {"windows-amd64": {"url": "https://example.invalid/b.exe",
                                                                     "sha256": "c" * 64}}
        self.write()
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("bintool", [], self.work)
        self.assertIn("windows-amd64", str(refused.exception) + refused.exception.fix)
        self.assertEqual(self.downloads, {})

    def test_prac_ac_3_a_redirect_away_from_https_is_refused(self):
        """PRAC-AC-3: downloads stay on HTTPS, redirects included."""
        handler = toolrun.HttpsOnlyRedirect()
        request = urllib.request.Request("https://github.com/o/r/releases/download/x")
        with self.assertRaises(toolrun.ToolUnavailable):
            handler.redirect_request(request, None, 302, "Found", {}, "http://mirror.example/x")
        with self.assertRaises(toolrun.ToolUnavailable):
            REAL_DOWNLOAD("http://example.invalid/x", self.tmp / "x")
        self.assertFalse((self.tmp / "x").exists())


class NoNpmMeansNoPass(Sandbox):
    """PRAC-AC-4: without npm, an npm tool cannot run, and the runner says how to get it."""

    def test_prac_ac_4_without_npm_on_path_the_runner_refuses_with_the_install_hint(self):
        """PRAC-AC-4"""
        empty = self.tmp / "empty"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            with self.assertRaises(toolrun.ToolUnavailable) as refused:
                toolrun.run("@scope/tool", ["new", "shop"], self.work)
        self.assertIsInstance(refused.exception, core.Refusal)
        self.assertEqual(refused.exception.code, 2)
        self.assertIn("npm", str(refused.exception))
        self.assertIn("24.24.0", refused.exception.fix)
        self.assertIn("brew install node@24", refused.exception.fix)
        self.assertEqual(self.calls(self.tool_log), [])
        self.assertFalse((self.cache / "@scope-tool@1.2.3" / "node_modules").exists())


class ArchivesExtractOnlyTheirMember(Sandbox):
    """PRAC-AC-62: an archive writes one regular file, inside the tool's cache folder, or nothing."""

    def test_prac_ac_62_an_archive_with_an_unsafe_member_is_refused_and_writes_nothing_outside(self):
        """PRAC-AC-62"""
        outside = self.tmp / "outside"
        cases = {
            "a member that climbs out": [("arctool", "file", self.binary), ("../../outside", "file", b"x")],
            "an absolute member": [("arctool", "file", self.binary), (str(outside), "file", b"x")],
            "a symbolic link": [("arctool", "symlink", str(outside))],
            "a hard link": [("arctool", "file", self.binary), ("other", "hardlink", "../../outside")],
        }
        logs = {self.npm_log, self.tool_log}
        for label, members in cases.items():
            with self.subTest(label):
                shutil.rmtree(self.cache, ignore_errors=True)
                self.archive = tar_bytes(members)
                sha = hashlib.sha256(self.archive).hexdigest()
                for a in self.pins["tools"]["arctool"]["assets"].values():
                    a["sha256"] = sha
                self.write()
                with self.assertRaises(toolrun.ToolUnavailable) as refused:
                    toolrun.run("arctool", [], self.work)
                self.assertEqual(refused.exception.code, 2)
                self.assertIn("will not extract", str(refused.exception))
                self.assertFalse(outside.exists() or outside.is_symlink())
                written = [p for p in self.tmp.rglob("*") if not p.is_dir() and p not in logs
                           and not {self.cache, self.bin, self.top} & set(p.parents)]
                self.assertEqual(written, [])
                self.assertFalse((self.cache / "arctool@1.46.0" / "arctool").exists())
                self.assertEqual(self.calls(self.tool_log), [])

    def test_prac_ac_62_only_the_named_member_is_extracted_and_run(self):
        """PRAC-AC-62"""
        result = toolrun.run("arctool", ["diff", "a.yaml", "b.yaml"], self.work)
        self.assertEqual((result.code, result.stdout.strip()), (0, "ran arctool diff a.yaml b.yaml"))
        folder = self.cache / "arctool@1.46.0"
        self.assertTrue((folder / "arctool").is_file())
        self.assertFalse((folder / "README.md").exists())

    def test_prac_ac_62_an_extracted_member_that_was_changed_is_refused_and_deleted(self):
        """PRAC-AC-62: the extracted program is checked against the verified archive on every run."""
        toolrun.run("arctool", [], self.work)
        program = self.cache / "arctool@1.46.0" / "arctool"
        self.assertTrue(program.is_file())
        program.write_bytes(self.binary + b"# tampered\n")
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("arctool", [], self.work)
        self.assertEqual(refused.exception.code, 2)
        self.assertFalse(program.exists())
        self.assertEqual(len(self.calls(self.tool_log)), 1)


class PinnedPnpmReportsItsVersion(Sandbox):
    """PRAC-AC-107: the pnpm the runner starts is the pinned one."""

    def test_prac_ac_107_a_pnpm_that_reports_another_version_than_its_pin_is_refused(self):
        """PRAC-AC-107: the runner exits 2, names both versions, runs no step and keeps no install."""
        fake_npm(self.bin, self.npm_log, self.tool_log, behavior="wrong-version")
        with self.assertRaises(toolrun.ToolUnavailable) as refused:
            toolrun.run("pnpm", ["install", "--frozen-lockfile"], self.work)
        self.assertEqual(refused.exception.code, 2)
        self.assertIn("12.16.1", str(refused.exception))
        self.assertIn("12.30.1", str(refused.exception))
        self.assertEqual(self.calls(self.tool_log), [])
        self.assertFalse((self.cache / "pnpm@12.30.1").exists())


class CacheWritesStayInTheCache(Sandbox):
    """PRAC-AC-62: what the runner writes lands in the tool's cache folder, readable by this user alone."""

    def test_prac_ac_62_a_link_planted_at_a_part_file_is_never_written_through(self):
        """PRAC-AC-62: a download and an extraction each write a fresh file, never through a link left at its name."""
        for tool, part in (("bintool", "bintool@2.0.0/.bintool.part"), ("arctool", "arctool@1.46.0/.arctool.part")):
            with self.subTest(tool):
                shutil.rmtree(self.cache, ignore_errors=True)
                victim = self.tmp / f"victim-{tool}"
                victim.write_bytes(b"keep me\n")
                link = self.cache / part
                link.parent.mkdir(parents=True)
                link.symlink_to(victim)
                result = toolrun.run(tool, ["ok"], self.work)
                self.assertEqual(result.code, 0)
                self.assertEqual(victim.read_bytes(), b"keep me\n")

    def test_prac_ac_62_download_refuses_a_link_at_its_destination_before_it_connects(self):
        """PRAC-AC-62: the real download opens its destination as a new file, so a planted link stops it offline."""
        victim = self.tmp / "victim"
        victim.write_bytes(b"keep me\n")
        link = self.tmp / "x.part"
        link.symlink_to(victim)
        opened = []

        def no_network(*handlers):
            opened.append(handlers)
            raise urllib.error.URLError("the test allows no connection")

        with mock.patch.object(toolrun.urllib.request, "build_opener", no_network):
            with self.assertRaises(toolrun.ToolUnavailable):
                REAL_DOWNLOAD("https://example.invalid/x", link)
        self.assertEqual(opened, [])
        self.assertEqual(victim.read_bytes(), b"keep me\n")

    def test_prac_ac_62_programs_in_the_cache_are_this_users_alone(self):
        """PRAC-AC-62: a downloaded or extracted program has no group or other permissions."""
        toolrun.run("bintool", [], self.work)
        toolrun.run("arctool", [], self.work)
        for program in (self.cache / "bintool@2.0.0" / "bintool", self.cache / "arctool@1.46.0" / "arctool"):
            self.assertEqual(program.stat().st_mode & 0o077, 0, oct(program.stat().st_mode))


class ToolsSeeNoTokens(Sandbox):
    """PRAC-AC-63: no tool, and no install, sees a credential from the environment."""

    def test_prac_ac_63_no_tool_and_no_install_sees_a_token(self):
        """PRAC-AC-63"""
        toolrun.run("@scope/tool", ["new"], self.work)
        toolrun.run("bintool", [], self.work)
        toolrun.run("arctool", [], self.work)
        install = self.one(self.npm_log)
        self.assertNoSecrets(install["env"])
        ran = self.calls(self.tool_log)
        self.assertEqual([r["tool"] for r in ran], ["tool", "bintool", "arctool"])
        for r in ran:
            self.assertNoSecrets(r["env"])
            self.assertEqual(r["env"].get("LANG"), "en_US.UTF-8")
            self.assertEqual(r["env"].get("PATH"), os.environ["PATH"])

    def test_prac_ac_63_only_the_pnpm_step_gets_the_registry_token_it_is_handed(self):
        """PRAC-AC-63: the one exception is NODE_AUTH_TOKEN, passed explicitly to pnpm and to nothing else."""
        toolrun.run("pnpm", ["install", "--frozen-lockfile"], self.work, env={"NODE_AUTH_TOKEN": "scoped-token"})
        install = self.one(self.npm_log)
        self.assertNoSecrets(install["env"])
        ran = self.one(self.tool_log)
        self.assertEqual(ran["env"].get("NODE_AUTH_TOKEN"), "scoped-token")
        self.assertNoSecrets(ran["env"], allowed=("NODE_AUTH_TOKEN",))
        with self.assertRaises(ValueError):
            toolrun.run("@scope/tool", [], self.work, env={"NODE_AUTH_TOKEN": "scoped-token"})
        with self.assertRaises(ValueError):
            toolrun.run("pnpm", [], self.work, env={"GH_TOKEN": "gh"})
        self.assertEqual(len(self.calls(self.tool_log)), 1)


if __name__ == "__main__":
    unittest.main()
