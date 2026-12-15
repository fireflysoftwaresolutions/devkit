# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The projects map inspects its repositories at the same time, so the readers they share are safe across threads:
the audit-trail caches of the branch map (backups and embargoes), which drop a file's old entry when the file grows,
must never fail with "dictionary changed size during iteration" while another thread adds one. A full build keeps the
order of its projects. Temporary files and repositories only; nothing reads the developer's state. Run:
python3 -m unittest tests.test_registry_parallel -v"""
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import branches  # noqa: E402

READERS = (("backups", branches._backup_records, "_AUDIT_CACHE", "git.backup"),
           ("embargoes", branches._embargo_records, "_TRAIL_CACHE", "git.embargo"))


class SharedCacheTests(unittest.TestCase):
    def test_threads_reading_growing_audit_files_never_trip_over_each_others_cache_entries(self):
        for label, reader, cache, action in READERS:
            with self.subTest(label), tempfile.TemporaryDirectory() as d:
                files = [Path(d) / f"2026-{m:02d}.jsonl" for m in range(1, 9)]
                line = json.dumps({"action": action, "outcome": "ok", "project": "acme/api", "branch": "main",
                                   "host": socket.gethostname()}) + "\n"
                errors = []

                def grow_and_read(f):
                    try:
                        for _ in range(60):
                            with f.open("a") as out:
                                out.write(line)
                            reader(f)
                    except Exception as e:  # the failure under test: collected, then asserted below
                        errors.append(repr(e))

                # a cache that holds many files makes each reader's pass over it long enough for another to add one
                crowd = {(f"{d}/old-{i}.jsonl", 1, 1): [] for i in range(20000)}
                switch = sys.getswitchinterval()
                with mock.patch.dict(getattr(branches, cache), crowd):
                    sys.setswitchinterval(1e-6)
                    try:
                        threads = [threading.Thread(target=grow_and_read, args=(f,)) for f in files]
                        for t in threads:
                            t.start()
                        for t in threads:
                            t.join()
                    finally:
                        sys.setswitchinterval(switch)
                    self.assertEqual(errors, [])
                    self.assertTrue(all(len(reader(f)) == 60 for f in files))


if __name__ == "__main__":
    unittest.main()
