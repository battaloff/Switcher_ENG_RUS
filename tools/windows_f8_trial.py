"""Temporary: when does an AutoHotkey script miss F8 in RustyFiles?

    python tools/windows_f8_trial.py RUSTYFILES.EXE AUTOHOTKEY.EXE

The window comes to the front in three ways (Alt + SetForegroundWindow, RustyFiles by itself, a click in its list), then
F8 is pressed once.  After a miss: did our own hook see the key, and what does AutoHotkey's key history say?
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-f8-")
ctypes.windll.shcore.SetProcessDpiAwareness(2)

from switcher.layouts import Keyboard
from switcher.platform import create_backend, win_explorer, win_rustyfiles

SCRIPT = """#NoEnv
#NoTrayIcon
#SingleInstance Force
#KeyHistory 60
SetTimer, Dump, 100
FileAppend, ready`n, {log}, UTF-8-RAW
return
Dump:
if !FileExist("{ask}")
    return
FileDelete, {ask}
KeyHistory
DetectHiddenWindows, On
ControlGetText, keys, Edit1, ahk_id %A_ScriptHwnd%
WinHide, ahk_id %A_ScriptHwnd%
FileAppend, %keys%, {keys}, UTF-8-RAW
return
#IfWinActive ahk_exe rustyfiles.exe
F8::
FileAppend, heard`n, {log}, UTF-8-RAW
return
#IfWinActive
"""
user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
lines: list[str] = []


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def key(code: int) -> None:
    user32.keybd_event(code, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(code, 0, 2, 0)


def until(true, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not true() and time.monotonic() < deadline:
        time.sleep(0.05)
    return bool(true())


def main(rustyfiles: str, autohotkey: str) -> None:
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()
    order = home / "day" / "AKVAREL     4 pl"
    order.mkdir(parents=True)
    log, ask, keys, source = home / "log.txt", home / "ask.txt", home / "keys.txt", home / "f8.ahk"
    source.write_text(SCRIPT.replace("{log}", str(log)).replace("{ask}", str(ask)).replace("{keys}", str(keys)),
                      encoding="utf-8-sig")

    def told() -> list[str]:
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    seen: list[str] = []
    backend = create_backend(Keyboard("pc"))
    backend.start(lambda event: seen.append(f"{event.kind} {event.key}"))
    settings = Path(rustyfiles).parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text('language = "ru-RU"\nauto_update = false\nshow_whats_new = false\nquick_setup_closed = true\n'
                        'background_offered = true\nstate_api = true\n', encoding="utf-8")
    subprocess.Popen([rustyfiles, "--select", str(order)])
    time.sleep(8)
    script = subprocess.Popen([autohotkey, "/ErrorStdOut", str(source)])
    say(f"the script is ready: {until(lambda: bool(told()), 40)}")

    def front() -> int:
        return int(user32.GetForegroundWindow() or 0)

    def with_alt(hwnd: int) -> None:
        user32.keybd_event(0x12, 0, 0, 0)
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(0x12, 0, 2, 0)

    def by_itself(_hwnd: int) -> None:
        subprocess.Popen([rustyfiles, "--select", str(order)])
        time.sleep(3)

    def by_a_click(hwnd: int) -> None:
        place = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(place))
        user32.SetCursorPos(place.left + 420, place.top + 480)
        time.sleep(0.2)
        user32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(4, 0, 0, 0, 0)

    hwnd = front()
    say(f"in front: {win_explorer.class_name(hwnd)}, RustyFiles: {win_rustyfiles.is_rustyfiles(hwnd)}")
    for how in (with_alt, by_itself, by_a_click):
        heard = 0
        for number in range(6):
            how(hwnd)
            time.sleep(0.5)
            seen.clear()
            before, ahead = len(told()), front()
            key(0x77)
            if until(lambda before=before: len(told()) > before, 2):
                heard += 1
                continue
            say(f"  {how.__name__} {number + 1}: missed; in front {ahead == hwnd} then, {front() == hwnd} now; "
                f"our hook saw {seen}")
            keys.unlink(missing_ok=True)
            ask.write_text("x", encoding="utf-8")
            until(keys.exists, 5)
            time.sleep(0.3)
            text = keys.read_text(encoding="utf-8", errors="replace") if keys.exists() else "no history"
            say("  " + " / ".join(" ".join(line.split()) for line in text.splitlines()[-9:]))
        say(f"{how.__name__}: heard {heard} of 6")
    script.kill()


try:
    main(*sys.argv[1:3])
finally:
    subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
    text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
    print(f"::notice title=F8::{text}", flush=True)
    os._exit(0)
