"""Check GUI callback lifetimes with overlapping, cancelled and failed work."""

import gc
import sys
import threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Gtk, app, check, main, wait


def workflow():
    from winharbor.common import Problem
    from winharbor.workspace import task

    yield from wait(lambda: app.runtime_rows and not app.scanning)
    yield 200
    ui = threading.get_ident()
    collected = []
    callbacks = []
    launched = []
    release = threading.Event()
    original = gc.isenabled()
    limits = gc.get_threshold()

    def monitor(stage, _):
        if stage == "start":
            collected.append(threading.get_ident())

    def compute():
        assert threading.get_ident() != ui
        # Enough tracked objects to trigger cyclic garbage collection. GTK
        # signal handlers can retain widgets in cycles even after Form.close().
        work = [[] for _ in range(4500)]
        return len(work)

    def slow(_):
        if not release.wait(timeout=10):
            raise AssertionError("The main loop did not return while a job was pending")
        return compute()

    def done(value):
        callbacks.append((threading.get_ident(), str(value)))

    def fail():
        compute()
        raise Problem("expected")

    assert original
    gc.callbacks.append(monitor)
    try:
        gc.set_threshold(100, 5, 4)
        form = app.dialogs.form("テスト")
        form.append(Gtk.Label(label="作業中"))
        form.present()
        task(app, form, "準備中…", slow, launched.append)
        form.close()
        for _ in range(8):
            app.background(compute, done)
        app.background(fail, done, failed=done)
        yield from wait(lambda: len(callbacks) == 9)
        check("Successful and failed completions arrive only on the UI thread",
              callbacks.count((ui, "4500")) == 8 and (ui, "expected") in callbacks)
        release.set()
        yield from wait(gc.isenabled)
        yield 300
        gc.collect()
        check("Closing the dialog before completion prevented the launch", not launched)
        check("Only the UI thread collected cycles during overlapping jobs", set(collected) == {ui})
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("thread unavailable")):
            try:
                app.background(compute, done)
            except RuntimeError as exc:
                assert str(exc) == "thread unavailable"
            else:
                raise AssertionError("Thread start failure was lost")
        assert gc.isenabled() and len(callbacks) == 9

        gc.disable()
        app.background(compute, done)
        yield from wait(lambda: len(callbacks) == 10)
        assert not gc.isenabled()
        check("Prior collection settings are restored across startup failure and success")
    finally:
        release.set()
        gc.callbacks.remove(monitor)
        gc.set_threshold(*limits)
        if original:
            gc.enable()


if __name__ == "__main__":
    sys.exit(main(workflow))
