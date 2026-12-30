"""A folder's name typed in the wrong layout into a list of files (Windows): the list finds it, and never goes back.

    python tools/windows_list_check.py [RUSTYFILES.EXE]

The whole Switcher runs, and names are typed as keys: into Explorer's list, its rename box and the list of an Open dialog;
with the ``current\\rustyfiles.exe`` of an unpacked portable RustyFiles into its list and its rename box.  Up to 0.9.11
Switcher erased the letters with Backspace, which is «Назад» there.  Every list is opened from its parent folder, so
there is somewhere to go back to.
"""

from __future__ import annotations

import ctypes
import json
import logging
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
os.environ["SWITCHER_HOME"] = tempfile.mkdtemp(prefix="switcher-lists-")
os.environ["SWITCHER_ACCEPT_INJECTED"] = "1"                     # the keys of this check are injected
RETURN, TAB, SHIFT, F2 = 0x0D, 0x09, 0x10, 0x71
EN_LAYOUT, RU_LAYOUT = "00000409", "00000419"
RUSTYFILES_SETTINGS = """language = "ru-RU"
auto_update = false
show_whats_new = false
quick_setup_closed = true
background_offered = true
state_api = true
"""
lines: list[str] = []
failed: list[str] = []


def say(text: str) -> None:
    print(text, flush=True)
    lines.append(text)


def check(right: bool, what: str) -> None:
    say(f"{'ok  ' if right else 'FAIL'} {what}")
    if not right:
        failed.append(what)


def until(true, seconds: float, step: float = 0.1):
    deadline = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < deadline:
        time.sleep(step)
    return found


class User:
    """Somebody at the keyboard: keys by their places, whatever the layout."""

    def __init__(self):
        self.user32 = ctypes.WinDLL("user32")
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetKeyboardLayout.restype = ctypes.c_void_p
        self.user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        self.user32.LoadKeyboardLayoutW.argtypes = (wintypes.LPCWSTR, wintypes.UINT)
        self.user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.c_void_p)
        self.user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
        self.user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)

    def key(self, code: int, *held: int) -> None:
        for modifier in held:
            self.user32.keybd_event(modifier, 0, 0, 0)
        self.user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.03)
        self.user32.keybd_event(code, 0, 2, 0)
        for modifier in reversed(held):
            self.user32.keybd_event(modifier, 0, 2, 0)
        time.sleep(0.07)

    def types(self, keys: str) -> None:
        for ch in keys:
            self.key(ord(ch.upper()))

    def front(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def title(self) -> str:
        text = ctypes.create_unicode_buffer(300)
        self.user32.GetWindowTextW(self.front(), text, 300)
        return text.value

    def layout(self) -> str:
        thread = self.user32.GetWindowThreadProcessId(self.front(), None)
        return {0x409: "EN", 0x419: "RU"}.get((self.user32.GetKeyboardLayout(thread) or 0) & 0xFFFF, "?")

    def set_layout(self, which: str) -> None:
        from switcher.platform.windows import GUITHREADINFO

        info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        self.user32.GetGUIThreadInfo(self.user32.GetWindowThreadProcessId(self.front(), None), ctypes.byref(info))
        # (a file dialog passes the request on only from the control that has the keyboard)
        self.user32.PostMessageW(info.hwndFocus or self.front(), 0x50, 0, self.user32.LoadKeyboardLayoutW(which, 0) or 0)
        until(lambda: self.layout() == {EN_LAYOUT: "EN", RU_LAYOUT: "RU"}[which], 3)
        time.sleep(1.2)                                          # and the letters typed before are forgotten


def start_switcher() -> list[str]:
    """The whole program, without its windows; the list gets every Backspace and text it sends."""
    from switcher.app import App
    from switcher.config import Config

    config = Config()
    config.ai.enabled = False
    app, sent = App(config), []
    backspace, type_text = app.backend.backspace, app.backend.type_text
    app.backend.backspace = lambda count: (sent.append(f"Backspace x{count}"), backspace(count))[1]
    app.backend.type_text = lambda text: (sent.append(repr(text)), type_text(text))[1]
    press_keys, find = app.backend.press_keys, app.backend.find_in_list
    app.backend.press_keys = lambda codes: (sent.append(f"keys {''.join(codes)}"), press_keys(codes))[1]

    def look(typed, meant, may_move):
        began = time.monotonic()
        sent.append(f"{typed}|{meant}?")
        found = find(typed, meant, may_move)
        sent.append(f"{typed}: {found or 'nothing to do'}, {(time.monotonic() - began) * 1000:.0f} ms")
        return found

    app.backend.find_in_list = look

    class Told(logging.Handler):
        def emit(self, record):
            if record.name in ("switcher.controller", "switcher.platform.win_lists"):
                sent.append(f"[{record.getMessage()}]")

    logging.getLogger().addHandler(Told())
    logging.getLogger("switcher").setLevel(logging.INFO)
    threading.Thread(target=app.run, kwargs={"tray": False}, daemon=True).start()
    time.sleep(3)
    say(f"     layouts: {sorted(app.backend._hkls)}")
    return sent


def folders() -> Path:
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()
    for name in ("AKVAREL     4 pl", "Zebra", "Абрикос", "Привет мир     2 pl"):
        (home / "inside" / name).mkdir(parents=True)
    for name in ("Zebra.txt", "Привет файл.txt", "Другой.txt", "AKVAREL.txt"):
        (home / "files").mkdir(exist_ok=True)
        (home / "files" / name).write_text("x", encoding="utf-8")
    return home


def in_a_list(user: User, sent: list[str], where: str, folder: str, selected) -> None:
    """A name typed in the wrong layout, both ways round; ``selected()`` — what the list is on."""
    for layout, keys, name, then in ((EN_LAYOUT, "ghbdtn", "Привет мир     2 pl", "RU"),
                                     (RU_LAYOUT, "akv", "AKVAREL     4 pl", "EN")):
        user.set_layout(layout)
        sent.clear()
        user.types(keys)
        until(lambda name=name: selected() == [name], 4)
        time.sleep(0.5)
        check(selected() == [name] and folder in user.title() and not any("Backspace" in what for what in sent),
              f"{where}: {keys!r} finds {name!r}: on {selected()} in {user.title()!r}; sent {sent}")
        check(user.layout() == then, f"{where}: the layout is {user.layout()} now")


def rename(user: User, sent: list[str], where: str, inside: Path, find: str, old: str) -> None:
    """The rename box of the same window is a text: the word is typed again in the other layout there."""
    user.set_layout(EN_LAYOUT)
    user.types(find)
    time.sleep(0.5)
    user.key(F2)
    time.sleep(1)
    sent.clear()
    user.types("yjdsq")                                          # «новый»
    time.sleep(0.7)
    user.key(RETURN)
    check(bool(until(lambda: (inside / "новый").is_dir(), 4)),
          f"{where}: {old!r} is renamed to «новый», typed in the wrong layout; sent {sent}")
    if (inside / "новый").is_dir():
        (inside / "новый").rename(inside / old)
    time.sleep(1.5)


def explorer(user: User, sent: list[str], home: Path) -> None:
    from switcher.platform import win_explorer

    for _ in range(4):
        subprocess.Popen(f'explorer.exe /select,"{home / "inside"}"')
        time.sleep(5)
        user.key(RETURN)
        if until(lambda: "inside" in user.title(), 4):
            break
    time.sleep(1)
    check(win_explorer.is_explorer(user.front()) and "inside" in user.title(), f"Explorer is open: {user.title()!r}")

    def selected():
        return [Path(path).name for path in win_explorer.selected(user.front()) or []]

    in_a_list(user, sent, "Explorer", "inside", selected)
    rename(user, sent, "Explorer", home / "inside", "zebra", "Zebra")
    user.set_layout(EN_LAYOUT)
    user.types("ghb")
    until(lambda: selected() == ["Привет мир     2 pl"], 4)
    user.key(RETURN)
    check(bool(until(lambda: "Привет мир" in user.title(), 4)), f"Explorer: Enter opens it: {user.title()!r}")


def open_dialog(user: User, sent: list[str], home: Path) -> None:
    from switcher.platform.win_lists import _keyboard_in
    from switcher.platform.win_savebar import Parts, get_text

    answer = home / "chosen.txt"
    script = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; "
              f"$d.InitialDirectory = '{home / 'files'}'; $null = $d.ShowDialog(); "
              f"[IO.File]::WriteAllText('{answer}', $d.FileName)")
    process = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-Command", script])
    if not until(lambda: user.user32.GetForegroundWindow() and user.title() in ("Open", "Открытие"), 30):
        check(False, f"an Open dialog is there: {user.title()!r}")
        process.kill()
        return
    time.sleep(2)
    for _ in range(8):
        if _keyboard_in(user.front()) == "files":
            break
        user.key(TAB, SHIFT)
        time.sleep(0.3)
    user.set_layout(EN_LAYOUT)
    sent.clear()
    before = _keyboard_in(user.front()), user.layout()
    user.types("ghbdtn")
    time.sleep(2.5)
    box = Parts(user.front()).file_edit
    say(f"     the dialog {user.title()!r}: the keyboard is in {before}, then in {_keyboard_in(user.front()), user.layout()}; "
        f"the file name is {get_text(box) if box else None!r}")
    user.key(RETURN)                                             # opens the file the list is on
    until(answer.exists, 10)
    chosen = Path(answer.read_text(encoding="utf-8")).name if answer.exists() else "nothing was opened"
    process.kill()
    check(chosen == "Привет файл.txt" and not any("Backspace" in what for what in sent),
          f"an Open dialog: 'ghbdtn' and Enter open {chosen!r}; sent {sent}")


def rustyfiles(user: User, sent: list[str], home: Path, program: Path) -> None:
    from switcher.platform import win_rustyfiles

    settings = program.parent.parent / "data" / "settings.toml"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(RUSTYFILES_SETTINGS, encoding="utf-8")
    subprocess.Popen([str(program), "--select", str(home / "inside")])
    until(lambda: win_rustyfiles.is_rustyfiles(user.front()), 40)
    time.sleep(5)
    user.key(RETURN)
    time.sleep(1.5)

    def selected():
        for window in json.loads(win_rustyfiles.ask() or "{}").get("windows", []):
            tab = window["tabs"][window["active_tab"]]
            return [Path(path).name for path in tab["selection"]]
        return None

    check(win_rustyfiles.is_rustyfiles(user.front()) and "inside" in user.title(), f"RustyFiles is open: {user.title()!r}")
    in_a_list(user, sent, "RustyFiles", "inside", selected)
    rename(user, sent, "RustyFiles", home / "inside", "zebra", "Zebra")


def main(program: str = "") -> None:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    user = User()
    add_russian = ("$l = Get-WinUserLanguageList; if (@($l | Where-Object { $_.LanguageTag -like 'ru*' }).Count -eq 0) "
                   "{ $l.Add('ru-RU'); Set-WinUserLanguageList $l -Force }")
    subprocess.run(["powershell", "-NoProfile", "-Command", add_russian], check=False, timeout=90)
    for layout in (RU_LAYOUT, EN_LAYOUT):
        user.user32.LoadKeyboardLayoutW(layout, 0)
    sent, home = start_switcher(), folders()
    explorer(user, sent, home)
    open_dialog(user, sent, home)
    if program:
        rustyfiles(user, sent, home, Path(program).resolve())


if __name__ == "__main__":
    try:
        main(*sys.argv[1:2])
    except Exception as exc:
        check(False, f"the check itself: {type(exc).__name__}: {exc}")
        raise
    finally:
        subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
        say(f"{'FAIL' if failed else 'ok  '} failed: {failed or 'nothing'}")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
            print(f"::{'error' if failed else 'notice'} title=Lists::{text}", flush=True)
        os._exit(1 if failed else 0)                             # (the program's threads would keep this one alive)
