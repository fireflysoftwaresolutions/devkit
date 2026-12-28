# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev prompt` in a folder that was removed under the shell (a scratch folder deleted while the terminal is still in
it): a prompt helper prints nothing and exits 0, never a crash notice. bin/dev runs as a shell runs it, in a
temporary HOME. Run: python3 -m unittest tests.test_prompt_removed_folder"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
import _sandbox  # noqa: E402  (this Mac's codex, claude, brew and gh stay out of reach)


class RemovedFolderTests(unittest.TestCase):
    def test_dev_prompt_in_a_removed_folder_prints_nothing_and_exits_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, gone = Path(tmp).resolve() / "home", Path(tmp).resolve() / "scratch"
            home.mkdir()
            gone.mkdir()
            env = _sandbox.env(base={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "HOME": str(home)})
            p = subprocess.run(["/bin/sh", "-c", 'cd "$1" && rmdir "$1" && exec "$2" -I -S "$3" prompt', "sh",
                                str(gone), sys.executable, str(ROOT / "bin" / "dev")],
                               env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
