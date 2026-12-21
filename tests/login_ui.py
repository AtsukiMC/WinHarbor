"""Observe a real Windows application's custom callback in an open GTK window."""

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
    Adw,
    Gtk,
    app,
    check,
    children,
    cli,
    click,
    dialog,
    first,
    main,
    shot,
    wait,
)

WITH_WM = sys.argv[1:] == ["--with-wm"]
SCHEME = "winharbor-demo"
NAME = "サンプル アプリ"
CALLBACK = SCHEME + "://auth/callback?test=HELLO%2BQA%3D&mode=local"


def status():
    return first(app.body, Adw.ActionRow, NAME).get_subtitle()


def xdo(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=6).strip()


def workflow():
    program = Path.home() / "ログイン確認.exe"
    shutil.copyfile("build/fixtures/probe.exe", program)
    saved = cli("app", "add", program, "--name", NAME)
    drive = Path(cli("env", "path", saved["environment"])) / "drive_c"
    cli("run", saved["id"], "--wait-env", "--", "register-protocol")
    cli("links", "enable", saved["id"], SCHEME)
    cli("run", saved["id"], "--detach", "--", "wait-in-window" if WITH_WM else "wait-and-hold")
    try:
        yield from wait(lambda: (drive / "waiting.txt").exists())
        yield from wait(lambda: "ブラウザー連携中" in status())
        click(first(app.body, Adw.ActionRow, NAME), "ログイン設定")
        settings = dialog()

        def message(part):
            return any(isinstance(w, Gtk.Label) and part in w.get_text() for w in children(settings))

        yield from wait(lambda: message("WinHarbor で受け取れます"))
        check("Generic login settings opened directly from the running Windows app")
        history = cli("status", "--all")
        if WITH_WM:
            window = xdo("search", "--onlyvisible", "--name", "^WinHarbor QA login$")
            assert window.isdigit()
            xdo("windowminimize", "--sync", window)
            yield from wait(lambda: xdo("getactivewindow") != window)
        subprocess.run(["gio", "open", CALLBACK], check=True, timeout=15)
        yield from wait(lambda: (drive / "holding.txt").exists())
        yield from wait(lambda: message("ログイン用リンクを Windows 版に渡しました"))
        check("Open settings updated without a click after the Windows callback",
              message("ログイン結果はアプリで確認"))
        if WITH_WM:
            yield from wait(lambda: xdo("getactivewindow") == window, 8)
            check("After delivery the exact minimized Windows receiver regained focus without a second job",
                  xdo("search", "--onlyvisible", "--name", "^WinHarbor QA login$") == window
                  and history == cli("status", "--all"))
        yield 350
        shot("login-forwarded", settings)
        settings.close()
        yield from wait(lambda: "ログイン用リンクをアプリに送りました" in status())
        yield 300
        shot("login-delivered")
        check("Application list updated without a job or database change",
              history == cli("status", "--all") and (drive / "received.txt").read_text(encoding="utf-16le") == "ok")
    finally:
        (drive / "finish").touch()
    yield from wait(lambda: not app.jobs.list(active=True) and not status())
    state = cli("links", "status", SCHEME)
    check("Closing the app cleared the delivery indicator and restored its idle state",
          state["automatic"] and not state["forwarded"] and not state["active"]
          and not (Path.home() / ".config/mimeapps.list").exists())


if __name__ == "__main__":
    if WITH_WM:
        with subprocess.Popen(["openbox", "--sm-disable"]) as wm:
            try:
                sys.exit(main(workflow))
            finally:
                wm.terminate()
                wm.wait(timeout=8)
    sys.exit(main(workflow))
