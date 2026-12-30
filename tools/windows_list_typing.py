"""Temporary: what becomes of a folder's name typed in the wrong layout into a file list (Explorer, RustyFiles)?

    python tools/windows_list_typing.py RUSTYFILES.EXE

A folder is opened from its parent, so there is somewhere to go back to, and «ghbdtn» is typed as keys while the whole
Switcher runs: does it retype the word there, and does its Backspace take the list back to the parent folder?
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
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-list-")
ctypes.windll.shcore.SetProcessDpiAwareness(2)

from switcher.app import App
from switcher.config import Config
from switcher.platform import win_explorer, win_rustyfiles

user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
lines: list[str] = []


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def key(code: int) -> None:
    user32.keybd_event(code, 0, 0, 0)
    time.sleep(0.04)
    user32.keybd_event(code, 0, 2, 0)
    time.sleep(0.06)


def title() -> str:
    text = ctypes.create_unicode_buffer(300)
    hwnd = user32.GetForegroundWindow()
    user32.GetWindowTextW(wintypes.HWND(hwnd), text, 300)
    return f"{win_explorer.class_name(int(hwnd or 0))} «{text.value}»"


def main(rustyfiles: str) -> None:
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()
    for name in ("Привет мир", "Абрикос", "Zebra"):
        (home / "inside" / name).mkdir(parents=True)
    config = Config()
    config.ai.enabled = False
    sent: list[str] = []

    def try_it(with_switcher: bool) -> None:
        for what, command in (("Explorer", f'explorer.exe /select,"{home / "inside"}"'),
                              ("RustyFiles", f'"{rustyfiles}" --select "{home / "inside"}"')):
            sent.clear()
            subprocess.Popen(command)
            time.sleep(7)
            before = title()
            key(0x0D)
            time.sleep(2)
            inside = title()
            for ch in "GHBDTN":
                key(ord(ch))
            time.sleep(1.5)
            say(f"{'with Switcher' if with_switcher else 'without it'}, {what}: opened {before}, went into {inside}, "
                f"after the typing {title()}; Switcher sent {sent}")
            if what == "RustyFiles":
                say(f"     {(win_rustyfiles.ask() or '')[:1500]}")

    try_it(False)
    add_russian = "$l = Get-WinUserLanguageList; $l.Add('ru-RU'); Set-WinUserLanguageList $l -Force"
    subprocess.run(["powershell", "-NoProfile", "-Command", add_russian], check=False, timeout=60)
    user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
    for layout in ("00000419", "00000409"):
        user32.LoadKeyboardLayoutW(layout, 0)
    os.environ["SWITCHER_ACCEPT_INJECTED"] = "1"             # the keys of this trial are injected
    app = App(config)
    backspace, typed = app.backend.backspace, app.backend.type_text
    app.backend.backspace = lambda count: (sent.append(f"Backspace x{count}"), backspace(count))[1]
    app.backend.type_text = lambda text: (sent.append(repr(text)), typed(text))[1]
    threading.Thread(target=app.run, kwargs={"tray": False}, daemon=True).start()
    time.sleep(3)
    say(f"layouts: {sorted(app.backend._hkls)}")
    try_it(True)


try:
    main(sys.argv[1])
finally:
    text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
    print(f"::notice title=List::{text}", flush=True)
    os._exit(0)
