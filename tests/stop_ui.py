"""The stop action must never close a sibling in the same Wine prefix."""

import json
import os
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
    first,
    main,
    page,
    shot,
    wait,
)


def current(row):
    return first(app.body, Adw.ActionRow, row)


def visible(row, title):
    for item in children(app.body):
        if isinstance(item, Adw.ActionRow) and item.get_title() == row:
            return any(isinstance(label, Gtk.Label) and label.get_text() == title for label in children(item))
    return False


def confirmation():
    return next((w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and w.get_visible()), None)


def xdo(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=5).strip()


def minimize(title):
    window = xdo("search", "--onlyvisible", "--name", "^" + title + "$")
    xdo("windowminimize", "--sync", window)
    state = subprocess.check_output(["xprop", "-id", window, "WM_STATE"], text=True, timeout=5)
    assert "window state: Iconic" in state, state


def window_actions():
    yield from wait(lambda: visible("文書の編集", "表示") and visible("写真", "表示"))
    def active():
        return xdo("getactivewindow", "getwindowname")

    photo = xdo("search", "--onlyvisible", "--name", "^other$")
    xdo("windowactivate", "--sync", photo)
    yield from wait(lambda: active() == "other")
    current("文書の編集").activate()
    yield from wait(lambda: active() == "busy")
    check("Activating the running row selects its existing window")
    xdo("windowminimize", "--sync", photo)
    click(current("写真"), "表示")
    yield from wait(lambda: active() == "other")
    check("Show restores a minimized 32-bit window and keeps the 64-bit window", len(cli("status")) == 2)

    record = next(item for item in cli("app", "list") if item["name"] == "文書の編集")
    cli("app", "shortcut", record["id"])
    before = {job["id"] for job in cli("status", "--all")}
    shortcuts = Path(os.environ["XDG_DATA_HOME"]) / "applications"
    entry, = shortcuts.glob(f'*.App{record["id"]}.desktop')
    editor = xdo("search", "--onlyvisible", "--name", "^busy$")
    xdo("windowminimize", "--sync", editor)
    xdo("windowactivate", "--sync", photo)
    yield from wait(lambda: active() == "other")
    subprocess.run(["gio", "launch", entry], check=True, timeout=8)
    yield from wait(lambda: active() == "busy")
    check("Linux menu restores the original window without launching or granting trust",
          before == {job["id"] for job in cli("status", "--all")} and not record["trusted"])


def workflow():
    cli("env", "prepare")
    env = cli("env", "default")
    drive = Path(cli("env", "path", env["id"])) / "drive_c"

    def start(name, title, bits):
        path = Path.home() / f"{title}.exe"
        path.write_bytes(Path(f"build/fixtures/window{bits}.exe").read_bytes())
        record = cli("app", "add", path, "--name", title, "--args", json.dumps([name]))
        return cli("run", record["id"], "--detach")["id"]

    busy = start("busy", "文書の編集", 64)
    other = start("other", "写真", 32)
    yield from wait(lambda: (drive / "other.visible").exists() and (drive / "busy.visible").exists()
                    and visible("文書の編集", "停止") and visible("写真", "停止"))
    if sys.argv[1:] == ["--with-wm"]:
        yield from window_actions()
    else:
        # Xvfb alone has no window manager. Never silently launch a duplicate.
        current("文書の編集").activate()
        yield from wait(confirmation)
        question = confirmation()
        check("No managed window offers an explicit reopen and defaults to cancel",
              question.get_default_response() == "close" and question.get_response_label("accept") == "もう一度開く")
        click(question, "キャンセル")
        yield from wait(lambda: not confirmation())
    check("Showing a window does not relaunch or close either app",
          {r["id"] for r in cli("status")} == {busy, other}
          and not (drive / "other.requested").exists() and not (drive / "busy.requested").exists())
    pending = start("prompt", "確認待ち", 64)
    yield from wait(lambda: (drive / "prompt.visible").exists() and visible("確認待ち", "停止"))
    prompt = xdo("search", "--sync", "--onlyvisible", "--name", "^WinHarbor QA prompt$")
    if sys.argv[1:] == ["--with-wm"]:
        minimize("prompt")
    app.window.present()
    click(current("確認待ち"), "停止")
    yield from wait(lambda: app.last_toast and "確認画面" in app.last_toast.get_title())
    check("A visible Windows dialog keeps Stop available and requires separate force confirmation",
          app.last_toast.get_button_label() == "強制停止…" and visible("確認待ち", "停止")
          and not app.dialogs.close_requests and not list(drive.glob("*.requested")))
    if sys.argv[1:] == ["--with-wm"]:
        yield from wait(lambda: xdo("getactivewindow") == prompt)
        check("Stop restores the minimized prompt without answering it or forcing an exit",
              not (drive / "prompt.answered").exists() and not confirmation())
    app.last_toast.emit("button-clicked")
    yield from wait(confirmation)
    check("Even with a dialog open, force stop defaults to cancel", confirmation().get_default_response() == "close")
    click(confirmation(), "キャンセル")
    yield from wait(lambda: not confirmation())
    assert not (drive / "prompt.answered").exists() and not (drive / "prompt.requested").exists()
    focus = "windowactivate" if sys.argv[1:] == ["--with-wm"] else "windowfocus"
    xdo(focus, "--sync", prompt, "key", "--clearmodifiers", "Escape")
    yield from wait(lambda: (drive / "prompt.answered").exists())
    app.window.present()
    click(current("確認待ち"), "停止")
    yield from wait(lambda: (drive / "prompt.closed").exists() and visible("確認待ち", "起動"))
    check("After answering, Stop closes only this app", pending not in app.dialogs.close_requests
          and not (drive / "other.requested").exists() and not (drive / "busy.requested").exists())
    restarted = start("restart", "再起動テスト", 32)
    yield from wait(lambda: (drive / "restarted.visible").exists() and visible("再起動テスト", "停止")
                    and any(job["id"] == restarted and job["code"] == 0 for job in cli("status")))
    if sys.argv[1:] == ["--with-wm"]:
        minimize("restarted")
        click(current("再起動テスト"), "表示")
        yield from wait(lambda: xdo("getactivewindow", "getwindowname") == "restarted")
        check("Show restores the successor after the original EXE exits",
              {job["id"] for job in cli("status") if job["phase"] == "running"} == {busy, other, restarted})
    click(current("再起動テスト"), "停止")
    yield from wait(lambda: (drive / "restarted.closed").exists() and visible("再起動テスト", "起動"))
    check("Stop closes only the successor after the original EXE exits",
          (drive / "restarted.requested").exists() and not confirmation()
          and not (drive / "other.requested").exists() and not (drive / "busy.requested").exists())
    if sys.argv[1:] == ["--with-wm"]:
        tray = start("tray", "常駐テスト", 64)
        yield from wait(lambda: (drive / "tray.visible").exists() and visible("常駐テスト", "停止"))
        click(current("常駐テスト"), "停止")
        yield from wait(lambda: (drive / "tray.hidden").exists() and confirmation())
        warning = confirmation()
        check("Any app that hides after closing gets a cancellable follow-up, never an automatic kill",
              "常駐テスト" in warning.get_heading() and "通知領域" in warning.get_body()
              and warning.get_default_response() == "close" and app.jobs.get(tray)["phase"] == "running")
        click(warning, "キャンセル")
        yield from wait(lambda: not confirmation() and visible("常駐テスト", "停止"))
        check("Cancelling keeps the hidden app alive", app.jobs.get(tray)["phase"] == "running")
        click(current("常駐テスト"), "停止")
        yield from wait(confirmation)
        click(confirmation(), "強制停止")
        yield from wait(lambda: not confirmation() and app.jobs.get(tray)["phase"] == "app_stopped")
    click(current("文書の編集"), "停止")
    yield from wait(lambda: (drive / "busy.requested").exists() and visible("文書の編集", "強制停止…"))
    check("Close pending for a busy app shows a separate force action",
          current("文書の編集").get_subtitle() == "終了を依頼中" and visible("写真", "停止")
          and not (drive / "other.requested").exists())
    if sys.argv[1:] == ["--with-wm"]:
        # Openbox centers the window. The shared capture starts at the X origin.
        manager = xdo("search", "--onlyvisible", "--name", "^WinHarbor$")
        xdo("windowactivate", "--sync", manager, "windowmove", "--sync", manager, "0", "0")
    yield 2300
    check("No tray prompt appears over a busy window", not confirmation())
    shot("stop-pending")
    click(current("文書の編集"), "強制停止…")
    yield from wait(confirmation)
    warning = confirmation()
    check("Force stop names only the chosen app and defaults to cancel",
          warning.get_default_response() == "close" and "文書の編集" in warning.get_heading())
    click(warning, "キャンセル")
    yield from wait(lambda: not confirmation() and visible("文書の編集", "停止"))
    check("Cancel preserves both processes", {r["id"] for r in cli("status") if r["phase"] == "running"}
          == {busy, other})
    click(current("文書の編集"), "停止")
    yield from wait(lambda: visible("文書の編集", "強制停止…"))
    page("実行状況")
    click(current("文書の編集"), "強制停止…")
    yield from wait(confirmation)
    click(confirmation(), "強制停止")
    yield from wait(lambda: not confirmation())
    yield from wait(lambda: any(i["id"] == busy and i["phase"] == "app_stopped" for i in cli("status", "--all")))
    check("The activity page stops only the confirmed launch",
          [i["id"] for i in cli("status") if i["phase"] == "running"] == [other]
          and not (drive / "other.requested").exists())
    if sys.argv[1:] == ["--with-wm"]:
        minimize("other")
    click(current("写真"), "停止")
    yield from wait(lambda: (drive / "other.closed").exists() and not cli("status"))
    if sys.argv[1:] == ["--with-wm"]:
        check("The minimized 32-bit app received WM_CLOSE without a force-stop prompt",
              (drive / "other.requested").exists() and not confirmation())
    page("アプリ")
    yield from wait(lambda: visible("文書の編集", "起動") and visible("写真", "起動"))
    check("All stop buttons return to launch after exit", not app.dialogs.close_requests)


if __name__ == "__main__":
    if sys.argv[1:] == ["--with-wm"]:
        with subprocess.Popen(["openbox", "--sm-disable"]) as wm:
            try:
                sys.exit(main(workflow))
            finally:
                wm.terminate()
                wm.wait(timeout=8)
    sys.exit(main(workflow))
