"""Temporary: when does an AutoHotkey script miss F8 in RustyFiles?

    python tools/windows_f8_trial.py RUSTYFILES.EXE AUTOHOTKEY.EXE

What tools/windows_rustyfiles_check.py does before its first F8, over and over, each time with the script started anew.
After a miss: did our own hook see the key, and what does AutoHotkey's key history say?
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
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-f8-")
ctypes.windll.shcore.SetProcessDpiAwareness(2)

from windows_rustyfiles_check import F8_SCRIPT

from switcher.layouts import Keyboard
from switcher.platform import create_backend, win_explorer, win_rustyfiles

DUMP = """
#IfWinActive
^!F12::
KeyHistory
DetectHiddenWindows, On
ControlGetText, keys, Edit1, ahk_id %A_ScriptHwnd%
WinHide, ahk_id %A_ScriptHwnd%
FileAppend, %keys%, {keys}, UTF-8-RAW
return
"""
ROUNDS = 12
user32 = ctypes.WinDLL("user32")
dwmapi = ctypes.WinDLL("dwmapi")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
lines: list[str] = []


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def key(code: int, *held: int) -> None:
    for modifier in held:
        user32.keybd_event(modifier, 0, 0, 0)
    user32.keybd_event(code, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(code, 0, 2, 0)
    for modifier in held:
        user32.keybd_event(modifier, 0, 2, 0)


def until(true, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not true() and time.monotonic() < deadline:
        time.sleep(0.05)
    return bool(true())


def front() -> int:
    return int(user32.GetForegroundWindow() or 0)


def about(hwnd: int) -> str:
    cloaked = wintypes.DWORD()
    dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)
    return (f"{hwnd:#x} {win_explorer.class_name(hwnd)} RustyFiles {win_rustyfiles.is_rustyfiles(hwnd)} "
            f"visible {user32.IsWindowVisible(wintypes.HWND(hwnd))} cloaked {cloaked.value}")


def main(rustyfiles: str, autohotkey: str) -> None:
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()
    order = home / "day" / "AKVAREL     4 pl"
    order.mkdir(parents=True)
    log, keys, source = home / "log.txt", home / "keys.txt", home / "f8.ahk"
    source.write_text(F8_SCRIPT.replace("{log}", str(log)) + DUMP.replace("{keys}", str(keys))
                      + (ROOT / "tools" / "rustyfiles.ahk").read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
    settings = Path(rustyfiles).parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text('language = "ru-RU"\nauto_update = false\nshow_whats_new = false\nquick_setup_closed = true\n'
                        'background_offered = true\nstate_api = true\n', encoding="utf-8")

    def told() -> list[str]:
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    seen: list[str] = []
    backend = create_backend(Keyboard("pc"))
    backend.start(lambda event: seen.append(f"{event.kind} {event.key}"))
    subprocess.Popen([rustyfiles, "--select", str(order)])
    time.sleep(8)
    hwnd, heard = front(), 0
    say(f"in front: {about(hwnd)}")
    for number in range(ROUNDS):
        log.unlink(missing_ok=True)
        keys.unlink(missing_ok=True)
        began = time.monotonic()
        script = subprocess.Popen([autohotkey, "/ErrorStdOut", str(source)])
        until(lambda: bool(told()), 40)
        ready = time.monotonic() - began
        now = next(iter(sorted((home / "day").iterdir())))
        subprocess.Popen([rustyfiles, "--select", str(now)])
        time.sleep(3)
        user32.keybd_event(0x12, 0, 0, 0)
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(0x12, 0, 2, 0)
        time.sleep(0.4)
        seen.clear()
        ahead = about(front())
        key(0x77)
        if until(lambda: len(told()) > 1, 4):
            heard += 1
        else:
            say(f"  {number + 1}: missed, ready in {ready:.1f} s; in front then {ahead}, now {about(front())}; "
                f"our hook saw {seen}; the folder is {now.name!r}, still there: {now.is_dir()}")
            key(0x7B, 0x11, 0x12)
            until(keys.exists, 5)
            time.sleep(0.3)
            text = keys.read_text(encoding="utf-8", errors="replace") if keys.exists() else "no history"
            say("  " + " / ".join(" ".join(line.split()) for line in text.splitlines()[-14:]))
            say(f"  later the log says {told()}")
        script.kill()
        script.wait()
    say(f"heard {heard} of {ROUNDS}")


try:
    main(*sys.argv[1:3])
finally:
    subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
    text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
    print(f"::notice title=F8::{text}", flush=True)
    os._exit(0)
