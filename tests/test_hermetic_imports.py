# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The sandbox (tests/_hermetic.py) is active before devkit is imported from tests/, however a module is reached: the
# suite as a package, one module run alone, or a probe that puts tests/ on sys.path and imports a helper by name.
# Each check starts a fresh interpreter whose HOME is a throwaway folder that plays the developer's real home, so a
# module that would reach it binds devkit to that folder and writes nothing of the developer's. Tests carry comments,
# not docstrings: `dev test prove` leaves out tests with a docstring. Run: python3 -m unittest tests.test_hermetic_imports
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _hermetic  # noqa: E402
import _sandbox  # noqa: E402

_hermetic.activate()

TESTS = Path(__file__).resolve().parent
LIB = TESTS.parent / "lib"

# What a fresh interpreter reports after it runs `body`: whether the sandbox was active when devkit was first looked
# up (a finder put first on sys.meta_path before anything else runs; the sandbox's own finder, when it installs one,
# goes ahead of it and runs first), and where devkit's home and state resolve.
PROBE = r"""
import json, os, sys
seen = {}
class Watch:
    def find_spec(self, name, path=None, target=None):
        if name == "devkit" and "first" not in seen:
            h = sys.modules.get("_hermetic")
            seen["first"] = bool(h and h.state()["active"])
        return None
sys.meta_path.insert(0, Watch())
out = {"error": None}
try:
    BODY
except BaseException as e:  # noqa: BLE001 - a module may raise anything at import, SkipTest included
    out["error"] = type(e).__name__ + ": " + str(e)[:300]
out["devkit"] = "devkit" in sys.modules
out["active_first"] = seen.get("first")
if "devkit.core" in sys.modules:
    from pathlib import Path
    out["home"] = str(Path.home())
    out["state"] = str(sys.modules["devkit.core"].STATE)
    h = sys.modules.get("_hermetic")
    out["sandbox_home"] = h.state()["home"] if h else None
sys.stdout.write("\nPROBE " + json.dumps(out) + "\n")
"""

# The test modules that import devkit before the sandbox is active, as of this file. Their own import lines move
# below the activation in a later change; until then this list keeps the guard green for them while it fails for
# any other module, and a module that no longer needs its entry fails the guard too, so the list only shrinks.
NOT_YET_HERMETIC = frozenset((
    'test_gates_codex_proofs', 'test_gates_judgment', 'test_gates_skills', 'test_gates_writes',
))


def probe(body: str, home: str) -> dict:
    # a fresh interpreter with `home` as its HOME and no sign of this run, started in the checkout, as a developer's
    # shell would start it
    env = _sandbox.env(HOME=home)
    env.pop(_hermetic.MARK, None)
    code = PROBE.replace("BODY", body.replace("\n", "\n    "))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(TESTS.parent),
                         timeout=120)
    lines = [ln for ln in out.stdout.splitlines() if ln.startswith("PROBE ")]
    if not lines:
        raise AssertionError(f"the probe printed no result (exit {out.returncode}): {out.stderr[-2000:]}")
    return json.loads(lines[-1][len("PROBE "):])


def by_path(module: str) -> str:
    # a probe that imports a module of tests/ by its top-level name, the way a single file run or a review probe does
    return f"sys.path.insert(0, {str(TESTS)!r})\nimport importlib\nimportlib.import_module({module!r})"


def module_names() -> list:
    return sorted(p.stem for p in TESTS.glob("test*.py"))


class Fresh(unittest.TestCase):
    def home(self) -> str:
        # the developer's home, played by a throwaway folder below the run's temporary home
        d = tempfile.mkdtemp(prefix="real-home-", dir=os.environ["HOME"])
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def assert_under_sandbox(self, got: dict, home: str):
        self.assertIsNone(got["error"])
        self.assertTrue(got["active_first"], f"devkit was imported before the sandbox was active: {got}")
        sandbox = got["sandbox_home"]
        self.assertEqual(sandbox, got["home"])
        self.assertTrue(got["state"].startswith(sandbox + os.sep), got)
        self.assertFalse(got["state"].startswith(home + os.sep), got)


class HelperActivates(Fresh):
    # a module that brings in the net only (tests/_sandbox.py) and then devkit, without calling activate()
    def test_importing_the_net_alone_activates_the_sandbox_before_devkit(self):
        home = self.home()
        body = (f"sys.path.insert(0, {str(TESTS)!r})\nimport _sandbox\n"
                f"sys.path.insert(0, {str(LIB)!r})\nfrom devkit import core")
        self.assert_under_sandbox(probe(body, home), home)

    # a module that imports tests/_hermetic.py but forgets to call activate() before it imports devkit
    def test_importing_the_sandbox_without_calling_activate_still_activates_it_before_devkit(self):
        home = self.home()
        body = (f"sys.path.insert(0, {str(TESTS)!r})\nimport _hermetic\n"
                f"sys.path.insert(0, {str(LIB)!r})\nfrom devkit import core")
        self.assert_under_sandbox(probe(body, home), home)


class EveryModule(Fresh):
    # no test module imports devkit before the sandbox is active, when a probe imports it by path; a module the list
    # still names must still need its entry
    def test_no_test_module_imports_devkit_before_the_sandbox_is_active(self):
        home = self.home()
        with ThreadPoolExecutor(max_workers=max(2, min(8, os.cpu_count() or 2))) as pool:
            results = dict(zip(module_names(), pool.map(lambda m: probe(by_path(m), home), module_names())))
        broken = {m: r["error"] for m, r in results.items() if r["error"] and not r["error"].startswith("SkipTest")}
        self.assertEqual({}, broken, "these modules fail when a probe imports them by path, so the guard cannot see "
                                     "whether they import devkit before the sandbox")
        early = sorted(m for m, r in results.items() if r["devkit"] and not r["active_first"])
        self.assertEqual([], sorted(set(early) - NOT_YET_HERMETIC),
                         "these modules import devkit before tests/_hermetic.py activates the sandbox: import "
                         "_hermetic (or a helper that does) above their first devkit import")
        self.assertEqual([], sorted(NOT_YET_HERMETIC - set(early)),
                         "these modules are hermetic now: take them out of NOT_YET_HERMETIC")


if __name__ == "__main__":
    unittest.main()
