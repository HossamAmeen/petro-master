"""Run two requests so that they really overlap, the same way every time.

``race(first, second, pause_at=(obj, "attribute"))``:

1. ``first`` runs in its own thread (its own database connection) until it
   calls ``pause_at`` for the first time. It is then inside its transaction,
   holding every lock it took so far, and it stops there.
2. ``second`` starts in another thread, while ``first`` is stopped.
3. After ``BLOCK_SECONDS`` the race records whether ``second`` is still
   running (``second_waited``), then lets ``first`` finish and commit.

With correct locking ``second`` waits on a lock ``first`` holds, then reads
what ``first`` committed. Without it, ``second`` runs to the end during the
pause on stale data: the test sees the lost update or the double charge every
time instead of once in a while.
"""

import threading
from dataclasses import dataclass, field
from unittest.mock import patch

from django.db import connections

BLOCK_SECONDS = 1.5
TIMEOUT_SECONDS = 30


@dataclass
class RaceResult:
    first: object = None
    second: object = None
    second_waited: bool = False
    errors: dict = field(default_factory=dict)


def _run(name, call, result):
    def target():
        try:
            setattr(result, name, call())
        except BaseException as exc:  # reported by race(), not swallowed
            result.errors[name] = exc
        finally:
            connections.close_all()

    thread = threading.Thread(target=target, name=f"race-{name}", daemon=True)
    thread.start()
    return thread


def race(first, second, pause_at):
    target, attribute = pause_at
    original = getattr(target, attribute)
    reached = threading.Event()
    release = threading.Event()

    def pausing(*args, **kwargs):
        value = original(*args, **kwargs)
        if threading.current_thread().name == "race-first" and not reached.is_set():
            reached.set()
            release.wait(TIMEOUT_SECONDS)
        return value

    result = RaceResult()
    with patch.object(target, attribute, pausing):
        first_thread = _run("first", first, result)
        try:
            if not reached.wait(TIMEOUT_SECONDS):
                raise AssertionError(
                    f"first never reached {attribute}: {result.errors or result.first}"
                )
            second_thread = _run("second", second, result)
            second_thread.join(BLOCK_SECONDS)
            result.second_waited = second_thread.is_alive()
        finally:
            release.set()
        first_thread.join(TIMEOUT_SECONDS)
        second_thread.join(TIMEOUT_SECONDS)

    if first_thread.is_alive() or second_thread.is_alive():
        raise AssertionError("a request is still running: deadlock?")
    if result.errors:
        raise AssertionError(f"a request raised: {result.errors!r}")
    return result
