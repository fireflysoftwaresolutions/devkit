# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""A hook run's time budget: the deadline by which it is done, so the host never kills it at its time limit.

Claude Code and Codex kill a hook that outlives the timeout its settings give it, and what the hook was doing for
that event is lost. hooks.run starts one budget per hook run, its event's limit less a margin (hooks._budget_seconds);
the code below it asks this module instead of keeping a clock of its own:

    start(seconds, clock=time.monotonic) -> Budget   this process's budget, `seconds` from now
    current() -> Budget | None                       the running hook's; None in a `dev` command: no deadline
    stop() -> Budget | None                          the hook run ended: the budget it had, and no budget after it
    wait(wanted) -> float                            how long a lock wait may last: `wanted`, at most the time left
                                                     less RESERVE (0 when none is left: one try); `wanted` without
                                                     a budget
    allows(part) -> bool                             whether skippable work `part` may start: always without a
                                                     budget; with one, while more than half of it is left. A part
                                                     turned down is noted once (Budget.skipped)
    Budget.must_wait() -> float                      how long must-run work that needs a busy lock (a member's
                                                     binding) may wait: the time left but KEEP of the budget, which
                                                     the must-run work after it keeps

Budget.total, .left(), .spent(), .skipped (the parts turned down, in order) and .dropped (must-run work a busy lock
still kept from running, such as "bind", which the next hook does again) describe the run; hooks.run logs the skipped
parts once and records the run's time (bugs.hook_ended).

Rules
- What keeps devkit correct never asks allows(): a call's identity and call token, the route of a member's call to
  its lane, the binding of a lane to its launch's step (with the reconciler before it, which decides whether a lane
  that stopped passes admission again, and the Codex launch record it needs), and every check that refuses a call or
  sends a turn back. It runs first, with whatever time is left. Its lock waits are bounded by
  wait(), so a lock held past the deadline ends the hook on time with the call let through, as a kill would let it
  through, instead of a kill that loses the rest. A binding may wait longer than any other wait (must_wait): before
  any bookkeeping, it gets the budget but the share the rest keeps; one still kept out is noted in .dropped and done
  again by the session's next hook (hooks._retry_binds).
- Only bookkeeping that the next hook does again asks allows(): the reconciler of the main session's calls,
  continuity, the prompt's facts, the status canary, message delivery and scratch-folder checks.
- No imports from devkit: core and state ask it, and it must load before them.
"""
from __future__ import annotations

import time

RESERVE = 0.25  # seconds a lock wait leaves of the budget: the hook still writes its output and its records
KEEP = 0.25  # the share of the budget a must-run lock wait leaves for the must-run work after it


class Budget:
    def __init__(self, seconds: float, clock=time.monotonic):
        self.total = max(0.0, float(seconds))
        self._clock = clock
        self.started = clock()
        self.deadline = self.started + self.total
        self.skipped = []
        self.dropped = []

    def left(self) -> float:
        return max(0.0, self.deadline - self._clock())

    def spent(self) -> float:
        return self._clock() - self.started

    def wait(self, wanted: float) -> float:
        return max(0.0, min(float(wanted), self.left() - RESERVE))

    def must_wait(self) -> float:
        return max(0.0, self.left() - max(RESERVE, self.total * KEEP))

    def allows(self, part: str) -> bool:
        if self.left() > self.total / 2:
            return True
        if part not in self.skipped:
            self.skipped.append(part)
        return False


_current = None


def start(seconds: float, clock=time.monotonic) -> Budget:
    global _current
    _current = Budget(seconds, clock)
    return _current


def current():
    return _current


def stop():
    global _current
    ended, _current = _current, None
    return ended


def wait(wanted: float) -> float:
    return _current.wait(wanted) if _current is not None else wanted


def allows(part: str) -> bool:
    return _current is None or _current.allows(part)
