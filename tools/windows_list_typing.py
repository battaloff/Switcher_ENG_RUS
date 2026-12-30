"""Temporary: what a file list looks like from outside, and what typing a name into it does (Explorer, RustyFiles).

    python tools/windows_list_typing.py RUSTYFILES.EXE
"""

from __future__ import annotations

import ctypes
import json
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
os.environ["SWITCHER_ACCEPT_INJECTED"] = "1"
ctypes.windll.shcore.SetProcessDpiAwareness(2)

from switcher.app import App
from switcher.config import Config
from switcher.platform import win_explorer as we
from switcher.platform import win_rustyfiles
from switcher.platform.windows import GUITHREADINFO

user32, imm32 = ctypes.WinDLL("user32"), ctypes.WinDLL("imm32")
for name in ("GetForegroundWindow", "GetParent", "ImmGetDefaultIMEWnd"):
    getattr(imm32 if name.startswith("Imm") else user32, name).restype = wintypes.HWND
imm32.ImmGetDefaultIMEWnd.argtypes = user32.GetParent.argtypes = (wintypes.HWND,)
user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
user32.SendMessageTimeoutW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t, wintypes.UINT,
                                       wintypes.UINT, ctypes.POINTER(ctypes.c_size_t))
RETURN, ESC, TAB, F2, CTRL, SHIFT, ALT, LWIN = 0x0D, 0x1B, 0x09, 0x71, 0x11, 0x10, 0x12, 0x5B
parts: list[tuple[str, list[str]]] = []


def part(title: str) -> None:
    parts.append((title, []))
    print("==", title, flush=True)


def say(text: str) -> None:
    print(text, flush=True)
    parts[-1][1].append(text)


def key(code: int, *held: int) -> None:
    for modifier in held:
        user32.keybd_event(modifier, 0, 0, 0)
    user32.keybd_event(code, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(code, 0, 2, 0)
    for modifier in reversed(held):
        user32.keybd_event(modifier, 0, 2, 0)
    time.sleep(0.05)


def typed(text: str) -> None:
    for ch in text:
        key(ord(ch.upper()))


def front() -> int:
    return int(user32.GetForegroundWindow() or 0)


def about() -> str:
    """The control with the keyboard, its parents, the caret; what the input method's window says."""
    hwnd = front()
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    user32.GetGUIThreadInfo(user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None), ctypes.byref(info))
    chain, at = [], int(info.hwndFocus or 0)
    while at and len(chain) < 5:
        chain.append(we.class_name(at))
        at = int(user32.GetParent(at) or 0)
    ime, answers = imm32.ImmGetDefaultIMEWnd(info.hwndFocus or hwnd), []
    for what in (1, 3, 5):                                       # conversion mode, sentence mode, open status
        answer = ctypes.c_size_t()
        ok = user32.SendMessageTimeoutW(ime, 0x0283, what, 0, 2, 300, ctypes.byref(answer))
        answers.append(answer.value if ok else None)
    return f"{' < '.join(chain) or 'no focus'}; caret {bool(info.hwndCaret)}; ime {answers}"


def title() -> str:
    text = ctypes.create_unicode_buffer(300)
    user32.GetWindowTextW(wintypes.HWND(front()), text, 300)
    return text.value


def layout(which: str) -> None:
    user32.PostMessageW(front(), 0x50, 0, user32.LoadKeyboardLayoutW(which, 0) or 0)
    time.sleep(0.3)


def view_of(hwnd: int, work):
    """work(IFolderView) on the tab in front of an Explorer window."""
    result = []
    kept, we._selection = we._selection, lambda browser: result.append(_with_view(browser, work)) or []
    try:
        we.selected(hwnd)
    finally:
        we._selection = kept
    return result[0] if result else None


def _with_view(browser: int, work):
    view = ctypes.c_void_p()
    we._call(browser, 15, ctypes.byref(view), argtypes=(ctypes.POINTER(ctypes.c_void_p),))
    folder_view = we._query(view.value, we.IID_IFolderView)
    try:
        return work(folder_view)
    finally:
        we._release(folder_view)
        we._release(view.value)


def names(folder_view: int) -> list[str]:
    out, count = ctypes.c_void_p(), wintypes.DWORD()
    hr = we._call(folder_view, 8, 0x80000002, we.IID_IShellItemArray, ctypes.byref(out),
                  argtypes=(wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
    if hr < 0 or not out.value:
        say(f"no items: hr {hr & 0xFFFFFFFF:#x}")
        return []
    we._call(out.value, 7, ctypes.byref(count), argtypes=(ctypes.POINTER(wintypes.DWORD),))
    found = []
    for i in range(count.value):
        item, name = ctypes.c_void_p(), ctypes.c_void_p()
        we._call(out.value, 8, i, ctypes.byref(item), argtypes=(wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)))
        we._call(item.value, 5, 0, ctypes.byref(name), argtypes=(ctypes.c_long, ctypes.POINTER(ctypes.c_void_p)))
        found.append(ctypes.wstring_at(name.value))
        we.ole32.CoTaskMemFree(name)
        we._release(item.value)
    we._release(out.value)
    return found


def select(folder_view: int, index: int) -> int:
    return we._call(folder_view, 15, index, 1 | 4 | 8 | 16, argtypes=(ctypes.c_int, wintypes.UINT))


def chosen() -> list[str]:
    return [Path(path).name for path in we.selected(front()) or []]


def open_explorer(folder: Path) -> None:
    """The parent first, then into the folder: there is somewhere to go back to."""
    for _ in range(3):
        subprocess.Popen(f'explorer.exe /select,"{folder}"')
        time.sleep(5)
        key(RETURN)
        time.sleep(2)
        if folder.name in title():
            return


def explorer(home: Path) -> None:
    part("Explorer: what has the keyboard")
    open_explorer(home / "inside")
    say(f"opened {title()!r}")
    say(f"the list: {about()}")
    key(ord("Z"))
    say(f"the list, a letter typed: {about()}; selected {chosen()}")
    key(F2)
    time.sleep(0.7)
    say(f"F2: {about()}")
    key(ESC)
    for label, code, *held in (("Ctrl+F", ord("F"), CTRL), ("Ctrl+L", ord("L"), CTRL)):
        key(code, *held)
        time.sleep(1)
        say(f"{label}: {about()}")
        key(ESC)
        key(ESC)
        time.sleep(0.5)
        say(f"{label}, Esc twice: {about()}")
    for number in range(9):
        key(TAB)
        time.sleep(0.3)
        say(f"Tab {number + 1}: {about()}")

    part("Explorer: how long typed letters belong together")
    open_explorer(home / "inside")
    for pause in (0.5, 0.8, 1.0, 1.2, 1.5, 2.0):
        time.sleep(3)
        key(ord("Z"))
        first = chosen()
        time.sleep(pause)
        key(ord("K"))
        time.sleep(0.3)
        say(f"Z, {pause} s, K: {first} then {chosen()}")

    part("Explorer: the names of a list, and selecting one from outside")
    for count in ("inside", "many", "very many"):
        open_explorer(home / count)
        for _ in range(2):
            began = time.monotonic()
            found = view_of(front(), names) or []
            say(f"{count}: {len(found)} names in {(time.monotonic() - began) * 1000:.0f} ms, first {found[:4]}")
        began = time.monotonic()
        index = next(i for i, name in enumerate(found) if name.startswith("Прив"))
        hr = view_of(front(), lambda view, index=index: select(view, index))
        took = (time.monotonic() - began) * 1000
        time.sleep(0.4)
        say(f"{count}: selected number {index}, {found[index]!r}: hr {hr}, {took:.0f} ms; now {chosen()}; {about()}")


def dialog(home: Path) -> None:
    part("An Open dialog and the desktop")
    script = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; "
              f"$d.InitialDirectory = '{home / 'inside'}'; $d.ShowDialog()")
    process = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-Command", script])
    time.sleep(8)
    say(f"opened {title()!r}: {about()}")
    for number in range(4):
        key(TAB, SHIFT)
        time.sleep(0.3)
        say(f"Shift+Tab {number + 1}: {about()}")
    process.kill()
    time.sleep(1)
    key(ord("D"), LWIN)
    time.sleep(2)
    say(f"the desktop: {we.class_name(front())}: {about()}")
    key(ord("D"), LWIN)
    time.sleep(1)


def rusty(program: str, home: Path) -> None:
    part("RustyFiles: what has the keyboard")
    settings = Path(program).parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text('language = "ru-RU"\nauto_update = false\nshow_whats_new = false\nquick_setup_closed = true\n'
                        'background_offered = true\nstate_api = true\n', encoding="utf-8")
    subprocess.Popen([program, "--select", str(home / "inside")])
    time.sleep(10)
    say(f"opened {title()!r}: {about()}")
    key(RETURN)
    time.sleep(1.5)
    say(f"the list of {title()!r}: {about()}")
    layout("00000409")
    key(ord("Z"))
    time.sleep(0.3)
    say(f"the list, a letter typed: {about()}; {state()}")
    for label, code, *held in (("F2", F2), ("Ctrl+F", ord("F"), CTRL), ("Ctrl+L", ord("L"), CTRL)):
        key(code, *held)
        for wait in (0.1, 0.7):
            time.sleep(wait)
            say(f"{label} after {wait} s: {about()}")
        key(ESC)
        time.sleep(0.7)
        say(f"{label}, Esc: {about()}")
        key(ESC)
        time.sleep(0.5)
    say(f"the list again: {about()}; {state()}")


def state() -> str:
    for window in json.loads(win_rustyfiles.ask() or "{}").get("windows", []):
        tab = window["tabs"][window["active_tab"]]
        return f"in {Path(tab['path'] or '').name!r}, selected {[Path(p).name for p in tab['selection']]}"
    return "no answer"


def with_switcher(program: str, home: Path) -> None:
    part("RustyFiles with Switcher: a name typed in the wrong layout")
    add_russian = "$l = Get-WinUserLanguageList; $l.Add('ru-RU'); Set-WinUserLanguageList $l -Force"
    subprocess.run(["powershell", "-NoProfile", "-Command", add_russian], check=False, timeout=60)
    for which in ("00000419", "00000409"):
        user32.LoadKeyboardLayoutW(which, 0)
    config = Config()
    config.ai.enabled = False
    app = App(config)
    sent: list[str] = []
    backspace, type_text = app.backend.backspace, app.backend.type_text
    app.backend.backspace = lambda count: (sent.append(f"Backspace x{count}"), backspace(count))[1]
    app.backend.type_text = lambda text: (sent.append(repr(text)), type_text(text))[1]
    threading.Thread(target=app.run, kwargs={"tray": False}, daemon=True).start()
    time.sleep(3)
    subprocess.Popen([program, "--select", str(home / "inside")])
    time.sleep(3)
    key(RETURN)
    time.sleep(1.5)
    layout("00000409")
    say(f"before: {title()!r}, {state()}")
    typed("GHBDTN")
    time.sleep(1.5)
    say(f"after: {title()!r}, {state()}; Switcher sent {sent}")


def main(program: str) -> None:
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()
    for folder, count in (("inside", 0), ("many", 300), ("very many", 2000)):
        for name in ("Привет мир", "Абрикос", "Zebra", "Karton", *(f"AKVAREL {i}     4 pl" for i in range(count))):
            (home / folder / name).mkdir(parents=True)
    for work, *args in ((explorer, home), (dialog, home), (rusty, program, home), (with_switcher, program, home)):
        try:
            work(*args)
        except (OSError, ValueError, StopIteration, AttributeError, TypeError, IndexError) as exc:
            say(f"failed: {type(exc).__name__}: {exc}")


try:
    main(sys.argv[1])
finally:
    for number, (heading, lines) in enumerate(parts, 1):
        text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
        print(f"::notice title=List {number}::{heading}%0A{text}", flush=True)
    os._exit(0)
