"""Keep GTK callbacks, their last references and cycle collection on the UI thread."""

import gc
import threading

from .widgets import GLib, error, report_errors


class Workers:
    def __init__(self, app):
        self.app = app
        self.pending = {}
        self.collector = None

    def _begin(self, thread, compute):
        # Python's cyclic collector can run on whichever thread allocates an
        # object. Collecting an unrelated signal closure there can finalize a
        # GTK widget on that thread, even if compute() uses no GTK APIs.
        if not self.pending and gc.isenabled():
            self.collector = GLib.timeout_add_seconds(3, self._collect)
            gc.disable()
        self.pending[thread] = compute
        self.app.hold()

    @staticmethod
    def _collect():
        # Keep long downloads from deferring collection indefinitely.
        if gc.get_count()[0] >= gc.get_threshold()[0]:
            gc.collect(0)
        return GLib.SOURCE_CONTINUE

    def _end(self, thread):
        del self.pending[thread]
        if not self.pending and self.collector is not None:
            GLib.source_remove(self.collector)
            self.collector = None
            gc.enable()
        self.app.release()

    def submit(self, compute, done, *, failed=None):
        """Only the main loop starts work, changes pending, and handles results."""
        def deliver(value, failure):
            # An idle source can run before the submitting thread returns.
            # Keep the captured objects alive until its frame is gone.
            if thread.is_alive():
                return GLib.SOURCE_CONTINUE
            try:
                with report_errors(report):
                    if failure is not None:
                        (failed or report)(failure)
                    else:
                        done(value)
            finally:
                self._end(thread)
            return GLib.SOURCE_REMOVE

        def report(exc):
            error(self.app.get_active_window(), exc)

        def worker():
            with report_errors(lambda exc: GLib.idle_add(deliver, None, exc)):
                value = compute()
                GLib.idle_add(deliver, value, None)

        thread = threading.Thread(target=worker, name="WinHarbor", daemon=True)
        self._begin(thread, compute)
        try:
            thread.start()
        except RuntimeError:
            self._end(thread)
            raise
