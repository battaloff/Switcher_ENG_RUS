"""F9 in the real RustyFiles (Windows): does Switcher see the folder selected there, and say so when it may not?

    python tools/windows_rustyfiles_check.py PROGRAM OUT_DIR [AUTOHOTKEY.EXE]

PROGRAM is the rustyfiles.exe of an unpacked portable build (github.com/gelenmedya/rustyfiles/releases); it runs with
settings of its own.  An order folder with a made-up name is selected in it, and F9 is pressed as a key.  With
AutoHotkey v1 the function for the shop's own scripts (tools/rustyfiles.ahk) is asked the same.  Pictures of what was
on screen go to OUT_DIR.  Not a step of the build: another project's download must not hold a release up.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SWITCHER_HOME", tempfile.mkdtemp(prefix="switcher-rustyfiles-"))
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true"
F9, SHIFT = 0x78, 0x10
KEYUP = 0x0002


def say(kind: str, text: str) -> None:
    print(f"{kind}: {text}", flush=True)
    if ON_CI:
        escaped = text.replace("%", "%25").replace("\n", "%0A")[:12000]
        print(f"::{'error' if kind == 'FAIL' else 'notice'} title=RustyFiles::{escaped}", flush=True)


def until(true, seconds: float, step: float = 0.1):
    deadline = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < deadline:
        time.sleep(step)
    return found


def main(program: Path, out: Path, autohotkey: str = "") -> int:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    from PIL import ImageGrab

    from switcher import rustyfiles
    from switcher.ctp_ui import _ThisPc
    from switcher.layouts import Keyboard
    from switcher.platform import create_backend, win_explorer, win_rustyfiles

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="rustyfiles-"))
    day = home / "CtP" / "2026" / "ДЕКАБРЬ" / "30,12,26"
    orders = [day / "AKVAREL тест     4 pl", day / "ACME box, 2 шт     2 pl"]
    for order in orders:
        (order / "PDF").mkdir(parents=True)
        (order / "PDF" / "745-605_4_acme_box.pdf").write_bytes(b"%PDF-1.4\n")
    settings = home / "settings"
    settings.mkdir()
    env = {**os.environ, "RUSTYFILES_CONFIG_DIR": str(settings), "RUSTYFILES_RENDERER": "cpu"}
    for secret in ("GH_TOKEN", "GITHUB_TOKEN"):
        env.pop(secret, None)
    failed: list[str] = []

    def check(right: bool, what: str) -> None:
        say("ok" if right else "FAIL", what)
        if not right:
            failed.append(what)

    def windows() -> list[int]:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd) and win_rustyfiles.is_rustyfiles(hwnd):
                found.append(int(hwnd))
            return True

        user32.EnumWindows(visit, 0)
        return found

    def run(switch_on: bool, folder: Path) -> tuple[subprocess.Popen, int]:
        (settings / "settings.toml").write_text(
            f'language = "ru-RU"\nauto_update = false\nshow_whats_new = false\nquick_setup_closed = true\n'
            f'run_in_background = false\nbackground_offered = true\nstate_api = {str(switch_on).lower()}\n', encoding="utf-8")
        process = subprocess.Popen([str(program), "--select", str(folder)], env=env)
        shown = until(windows, 40)
        time.sleep(4)                                            # the list is there, the folder selected
        return process, shown[0] if shown else 0

    def picture(name: str) -> None:
        ImageGrab.grab().convert("RGB").save(out / f"{name}.png")

    def in_front(hwnd: int) -> bool:
        for _ in range(5):
            user32.keybd_event(0x12, 0, 0, 0)                    # with Alt down Windows lets a program bring a window up
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, KEYUP, 0)
            time.sleep(0.4)
            if int(user32.GetForegroundWindow() or 0) == hwnd:
                return True
        return False

    pressed: list[tuple[str, object]] = []
    this_pc = _ThisPc()

    def press(action: str, hwnd: int) -> None:
        began = time.monotonic()
        try:
            what: object = this_pc.selected(hwnd)
        except rustyfiles.SwitchedOff as off:
            what = off
        pressed.append((action, what))
        say("ok", f"{action}: {what!r} in {(time.monotonic() - began) * 1000:.0f} ms")

    backend = create_backend(Keyboard("pc"))
    backend.explorer_keys = {(frozenset(), F9): "enter", (frozenset({"shift"}), F9): "show"}
    backend.explorer_press = press
    backend.start(lambda _event: None)
    time.sleep(1)

    def f9(shift: bool = False):
        pressed.clear()
        if shift:
            user32.keybd_event(SHIFT, 0, 0, 0)
        user32.keybd_event(F9, 0, 0, 0)
        time.sleep(0.05)
        user32.keybd_event(F9, 0, KEYUP, 0)
        if shift:
            user32.keybd_event(SHIFT, 0, KEYUP, 0)
        return pressed[0] if until(lambda: pressed, 8) else (None, "nothing heard")

    def ask_script(hwnd: int) -> str:
        """What the function for the shop's own AutoHotkey scripts gives: «path|why not»."""
        answer, script = home / "answer.txt", home / "ask.ahk"
        answer.unlink(missing_ok=True)
        script.write_text(f'#NoEnv\n#NoTrayIcon\npath := SelectedInRustyFiles({hwnd:#x}, why)\n'
                          f'FileAppend, %path%|%why%, {answer}, UTF-8-RAW\nExitApp\n'
                          + (ROOT / "tools" / "rustyfiles.ahk").read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
        began = time.monotonic()
        ran = subprocess.run([autohotkey, "/ErrorStdOut", str(script)], capture_output=True, text=True, timeout=30, check=False)
        say("ok", f"the script took {(time.monotonic() - began) * 1000:.0f} ms {ran.stdout} {ran.stderr}")
        return answer.read_text(encoding="utf-8") if answer.exists() else "no answer"

    try:
        process, hwnd = run(True, orders[0])
        say("ok", f"window {hwnd:#x} «{win_explorer.class_name(hwnd)}» of {win_rustyfiles.program_of(hwnd)}")
        picture("1 folder")
        check(bool(hwnd), "RustyFiles has started")
        say("ok", f"it answers: {win_rustyfiles.ask()}")
        check(in_front(hwnd), "its window is in front")
        for shift, action in ((False, "enter"), (True, "show")):
            check(f9(shift) == (action, [str(orders[0])]), f"{'Shift+' if shift else ''}F9 sees the selected folder: {pressed}")
        subprocess.run([str(program), "--select", str(orders[1])], env=env, timeout=30, check=False)
        time.sleep(3)
        picture("2 another folder")
        check(f9()[1] == [str(orders[1])], f"F9 sees the other folder: {pressed}")
        if autohotkey:
            got = ask_script(hwnd)
            check(got == f"{orders[1]}|", f"an AutoHotkey script sees it too: {got!r}")
        process.kill()
        process.wait(10)
        until(lambda: not windows(), 10)

        process, hwnd = run(False, orders[0])
        check(in_front(hwnd), "its window is in front, the switch off")
        action, off = f9()
        check(isinstance(off, rustyfiles.SwitchedOff) and Path(off.program).name.lower() == "rustyfiles.exe",
              f"with the switch off F9 says so: {off!r}")
        if autohotkey:
            got = ask_script(hwnd)
            check(got.startswith("|RustyFiles не показывает"), f"with the switch off the script says so: {got!r}")
        os.environ.update(RUSTYFILES_CONFIG_DIR=str(settings), RUSTYFILES_RENDERER="cpu")
        win_rustyfiles.show_the_switch(off.program)
        time.sleep(5)
        picture("3 the switch")
        say("ok", f"windows of RustyFiles now: {[hex(w) for w in windows()]}, in front {int(user32.GetForegroundWindow() or 0):#x}")
    finally:
        backend.stop()
        subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
        log = settings / "rustyfiles.log"
        if log.exists():
            say("ok", "its log ends with:\n" + "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]))
    say("ok" if not failed else "FAIL", f"failed: {failed or 'nothing'}")
    return 1 if failed else 0


if __name__ == "__main__":
    threading.excepthook = lambda what: say("FAIL", f"the check itself: {what.exc_type.__name__}: {what.exc_value}")
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:4]))
