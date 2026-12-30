# SPDX-License-Identifier: MPL-2.0
"""Runs work on FreeCAD's GUI thread.

FreeCAD's documents and views may only be touched from the GUI thread, while requests arrive on the HTTP server's
threads. A request is queued, a Qt timer on the GUI thread takes it off the queue and runs it, and the request thread
waits for the result. A request that waits too long is reported as timed out; if it had not started yet it is dropped,
so it never runs late.
"""

import queue
import threading


class GuiTimeout(Exception):
    """The GUI thread did not finish the work in time. ``started`` says whether it had begun (and may still finish)."""

    def __init__(self, started):
        super().__init__("FreeCAD's GUI thread is still running it" if started else "FreeCAD's GUI thread was busy and did not start it")
        self.started = started


class _Job:
    __slots__ = ("fn", "done", "result", "error", "started", "dropped")

    def __init__(self, fn):
        self.fn = fn
        self.done = threading.Event()
        self.result = None
        self.error = None
        self.started = False
        self.dropped = False


class GuiDispatcher:
    """Queues work for the GUI thread. Create it on the GUI thread (it starts a Qt timer there)."""

    def __init__(self, interval_ms=10):
        try:
            from PySide import QtCore
        except ImportError:   # FreeCAD normally provides the PySide name; plain PySide6 as a fallback
            from PySide6 import QtCore
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._timer = QtCore.QTimer()
        self._timer.timeout.connect(self._drain)
        self._timer.start(interval_ms)

    def stop(self):
        self._timer.stop()
        while True:   # wake every waiting request, so none hangs after the server stops
            try:
                job = self._queue.get_nowait()
            except queue.Empty:
                return
            job.error = RuntimeError("the add-on's server stopped")
            job.done.set()

    def call(self, fn, timeout):
        job = _Job(fn)
        self._queue.put(job)
        if not job.done.wait(timeout):
            with self._lock:
                if not job.started:
                    job.dropped = True
            raise GuiTimeout(job.started)
        if job.error is not None:
            raise job.error
        return job.result

    def _drain(self):
        # A few jobs per tick, so a burst of requests does not freeze the window.
        for _ in range(8):
            try:
                job = self._queue.get_nowait()
            except queue.Empty:
                return
            with self._lock:
                if job.dropped:
                    continue
                job.started = True
            try:
                job.result = job.fn()
            except BaseException as e:   # reported to the caller, never raised into Qt
                job.error = e
            finally:
                job.done.set()
