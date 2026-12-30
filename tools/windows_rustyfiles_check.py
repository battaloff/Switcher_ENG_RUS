"""F9 and F8 in the real RustyFiles (Windows), the way a user gets there.

    python tools/windows_rustyfiles_check.py PROGRAM OUT_DIR

PROGRAM is ``current\\rustyfiles.exe`` of an unpacked portable build (github.com/gelenmedya/rustyfiles/releases): that
one keeps its settings beside itself.  Its switch for scripts is off at first: F9, pressed as a key, must say so and its
button must open the switch; the switch is clicked, and from then on F9 and Shift+F9 must see the selected order folder
(made-up names), on a network share too.  F8 counts its plates and renames it, and F9 must see it right after; several
folders at once too, and Ctrl+Shift+F9 must get all of them.  Pictures go to OUT_DIR.  Not a step of the build: another project's
download must not hold a release up (.github/workflows/rustyfiles.yml).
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
import types
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SWITCHER_HOME", tempfile.mkdtemp(prefix="switcher-rustyfiles-"))
F8, F9, SHIFT, CONTROL, ALT, UP = 0x77, 0x78, 0x10, 0x11, 0x12, 0x26
PRESSES = 20
KEYUP, EXTENDED = 0x0002, 0x0001
SETTINGS = """language = "ru-RU"
auto_update = false
show_whats_new = false
quick_setup_closed = true
background_offered = true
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


def names(paths) -> list[str] | None:
    return [Path(path).name for path in paths] if isinstance(paths, list) else paths


def until(true, seconds: float, step: float = 0.1):
    deadline = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < deadline:
        time.sleep(step)
    return found


def main(program: Path, out: Path) -> None:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    from PIL import ImageGrab

    from switcher import rustyfiles
    from switcher.config import CtpCrm
    from switcher.ctp_run import COUNT, ENTER_MANY, SHOW_COUNT
    from switcher.ctp_ui import CrmKeys, _ThisPc
    from switcher.layouts import Keyboard
    from switcher.platform import create_backend, win_explorer, win_rustyfiles

    if not (program.parent.parent / ".portable").is_file():
        sys.exit(f"{program} is not in an unpacked portable build: its settings are the user's own")
    settings = program.parent.parent / "data" / "settings.toml"
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.keybd_event.argtypes = (ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="orders-")).resolve()    # (TEMP can be a short name: RUNNER~1)
    day = home / "CtP" / "2026" / "ДЕКАБРЬ" / "30,12,26"
    akvarel, acme = day / "AKVAREL тест     4 pl", day / "ACME [box], {2} шт"      # (signs that JSON uses too)
    for order in (akvarel, acme):
        (order / "PDF").mkdir(parents=True)
        (order / "PDF" / "745-605_4_acme_box.pdf").write_bytes(b"%PDF-1.4\n")
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(SETTINGS, encoding="utf-8")

    def size_of(hwnd: int) -> int:
        place = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(place))
        return (place.right - place.left) * (place.bottom - place.top)

    def windows() -> list[int]:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd) and win_rustyfiles.is_rustyfiles(hwnd):
                found.append(int(hwnd))
            return True

        user32.EnumWindows(visit, 0)
        return sorted(found, key=lambda hwnd: -size_of(hwnd))    # its own first, not a tip or a menu of it

    def show(folder: Path) -> int:
        """RustyFiles with the folder selected; its window."""
        subprocess.Popen([str(program), "--select", str(folder)])
        shown = until(windows, 40)
        time.sleep(3)                                            # the list is there, the folder selected
        return shown[0] if shown else 0

    def picture(name: str) -> None:
        ImageGrab.grab().convert("RGB").save(out / f"{name}.png")

    def key(code: int, flags: int = 0) -> None:
        user32.keybd_event(code, 0, flags, 0)
        time.sleep(0.05)
        user32.keybd_event(code, 0, flags | KEYUP, 0)

    def in_front(hwnd: int) -> bool:
        for _ in range(5):
            user32.keybd_event(ALT, 0, 0, 0)                     # with Alt down Windows lets a program bring a window up
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(ALT, 0, KEYUP, 0)
            time.sleep(0.4)
            if int(user32.GetForegroundWindow() or 0) == hwnd:
                return True
        return False

    pressed: list[tuple[str, object]] = []
    took: list[float] = []
    this_pc = _ThisPc()

    def ask(hwnd: int) -> list[str] | None:
        began = time.monotonic()
        try:
            return this_pc.selected(hwnd)
        finally:
            took.append(time.monotonic() - began)

    def press(action: str, hwnd: int) -> None:
        if action in (COUNT, SHOW_COUNT):
            crm.press(action, hwnd)
            return
        turn = crm.line.join()
        try:                                                     # as F9's own press: right after F8 it waits
            what: object = crm.line.selected(turn, lambda: ask(hwnd))
        except rustyfiles.SwitchedOff as off:
            what = off
        finally:
            crm.line.leave(turn)
        pressed.append((action, what))

    backend = create_backend(Keyboard("pc"))
    backend.explorer_keys = {(frozenset(), F9): "enter", (frozenset({"shift"}), F9): "show",
                             (frozenset({"ctrl", "shift"}), F9): ENTER_MANY,
                             (frozenset(), F8): COUNT, (frozenset({"shift"}), F8): SHOW_COUNT}
    backend.explorer_press = press
    share, said = f"orders{os.getpid()}", []
    roots = [str(home / "CtP"), rf"\\localhost\{share}\CtP"]
    crm = CrmKeys(types.SimpleNamespace(config=types.SimpleNamespace(ctp_crm=CtpCrm(roots=roots)), profile=None, backend=backend),
                  types.SimpleNamespace(call=lambda fn: None))
    crm.show_tip, crm.show_window = said.append, lambda text, **_: said.append(text)
    backend.start(lambda _event: None)
    time.sleep(1)

    def f9(*held: int):
        pressed.clear()
        for modifier in held:
            user32.keybd_event(modifier, 0, 0, 0)
        key(F9)
        for modifier in reversed(held):
            user32.keybd_event(modifier, 0, KEYUP, 0)
        return pressed[0] if until(lambda: pressed, 8) else (None, "nothing heard")

    try:
        hwnd = show(akvarel)
        say(f"     window {hwnd:#x} «{win_explorer.class_name(hwnd)}» of {win_rustyfiles.program_of(hwnd)}")
        check(in_front(hwnd), "RustyFiles is in front")
        off = f9()[1]
        check(isinstance(off, rustyfiles.SwitchedOff) and Path(off.program).name.lower() == "rustyfiles.exe",
              "its switch is off, and F9 says so")
        win_rustyfiles.show_the_switch(off.program)              # the button of F9's window
        time.sleep(4)
        picture("1 the switch")
        place = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(place))
        user32.SetCursorPos(place.right - 72, place.top + 188)   # there on CI's small screen (picture 1)
        time.sleep(0.3)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        check(bool(until(win_rustyfiles.ask, 5)), "a click on the switch, and RustyFiles answers")
        picture("2 the switch is on")

        in_front(show(akvarel))
        for name, held, action in (("F9", (), "enter"), ("Shift+F9", (SHIFT,), "show"),
                                   ("Ctrl+Shift+F9", (CONTROL, SHIFT), ENTER_MANY)):
            check(f9(*held) == (action, [str(akvarel)]), f"{name} sees the selected folder")
        key(UP, EXTENDED)
        time.sleep(1)
        check(f9()[1] == [str(acme)], "F9 sees the other folder")

        renamed = day / f"{acme.name}     3 pl"
        acme.rename(renamed)                                     # as any program does it
        time.sleep(1.5)
        for window in json.loads(win_rustyfiles.ask() or "{}").get("windows", []):
            tab = window["tabs"][window["active_tab"]]
            say(f"     renamed by a program: selected {names(tab['selection'])}, the cursor on {names([tab['cursor'] or ''])}")
        picture("3 renamed")
        check(f9()[1] in ([], [str(renamed)]), "after that F9 sees it, or that nothing is selected")

        made = subprocess.run(["net", "share", f"{share}={home}", f"/grant:{os.environ['USERNAME']},full"],
                              capture_output=True, text=True, check=False)
        say(f"     a share: {(made.stdout or made.stderr).strip()}")
        shared = Path(rf"\\localhost\{share}") / renamed.relative_to(home)
        in_front(show(shared))
        check(f9()[1] == [str(shared)], "F9 sees a folder on a network share")

        # F8: a PDF more or less, so there is a new number every time
        for where, order in (("on this disk", akvarel), ("on a network share", shared)):
            check(in_front(show(order)), f"RustyFiles is in front, {where}")
            more, base = "745-605_z1_acme_lid.pdf", order.name.rpartition("     ")[0]
            now, right, times = order, 0, []
            for press_no in range(PRESSES):
                pdf = now / "PDF" / more
                pdf.unlink() if pdf.exists() else pdf.write_bytes(b"%PDF-1.4\n")
                wanted = order.with_name(f"{base}     {sum(1 if entry.name == more else 4 for entry in (now / 'PDF').iterdir())} pl")
                began = time.monotonic()
                key(F8)
                until(wanted.is_dir, 10, 0.02)
                times.append(time.monotonic() - began)
                seen = f9()[1]
                right += wanted.is_dir() and seen == [str(wanted)]
                if seen != [str(wanted)]:
                    say(f"     press {press_no + 1}: F8 says {said[-1:]}, F9 sees {names(seen)}")
                now = wanted if wanted.is_dir() else now
            check(right == PRESSES, f"F8 counts and renames the folder, F9 right after it sees the new one, {where}: "
                                    f"{right} of {PRESSES}; the longest {max(times):.2f} s; {said[-1:]}")
            if now != order:
                (now / "PDF" / more).unlink(missing_ok=True)
                now.rename(order)
                time.sleep(1.5)
        picture("4 after F8")
        check(in_front(show(akvarel)), "RustyFiles is in front, for several folders")
        for order in (akvarel, renamed):
            (order / "PDF" / "745-605_4+k_acme_two.pdf").write_bytes(b"%PDF-1.4\n")
        user32.keybd_event(CONTROL, 0, 0, 0)
        key(ord("A"))
        user32.keybd_event(CONTROL, 0, KEYUP, 0)
        time.sleep(0.5)
        key(F8)
        both = [day / "AKVAREL тест     9 pl", day / f"{acme.name}     9 pl"]
        until(lambda: all(order.is_dir() for order in both), 5)
        check(all(order.is_dir() for order in both), f"F8 signs all the selected folders: "
              f"{sorted(entry.name for entry in day.iterdir())}; {said[-1:]}")
        time.sleep(1.5)
        user32.keybd_event(CONTROL, 0, 0, 0)
        key(ord("A"))
        user32.keybd_event(CONTROL, 0, KEYUP, 0)
        time.sleep(0.5)
        action, many = f9(CONTROL, SHIFT)
        check(action == ENTER_MANY and isinstance(many, list) and sorted(many) == sorted(map(str, both)),
              f"Ctrl+Shift+F9 gets all of them: {names(many)}")
        renamed = both[1]

        subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
        until(lambda: not windows(), 10)
        in_front(show(renamed))
        check(f9()[1] == [str(renamed)], "RustyFiles started again: its switch is still on, F9 sees the folder")
    finally:
        backend.stop()
        subprocess.run(["net", "share", f"orders{os.getpid()}", "/delete", "/y"], capture_output=True, check=False)
        subprocess.run(["taskkill", "/F", "/IM", "rustyfiles.exe"], capture_output=True, check=False)
        if sys.exc_info()[0]:
            check(False, f"the check itself: {sys.exc_info()[0].__name__}: {sys.exc_info()[1]}")
        say(f"     {len(took)} answers, the longest {max(took, default=0) * 1000:.0f} ms (switched off: it waits 0.4 s)")
        say(f"{'FAIL' if failed else 'ok  '} failed: {failed or 'nothing'}")
        if os.environ.get("GITHUB_ACTIONS") == "true":           # (10 annotations of a kind, 4 KB each, are kept)
            text = "\n".join(lines).replace("%", "%25").replace("\n", "%0A")
            print(f"::{'error' if failed else 'notice'} title=RustyFiles::{text}", flush=True)


if __name__ == "__main__":
    threading.excepthook = lambda what: check(False, f"the check itself: {what.exc_type.__name__}: {what.exc_value}")
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    sys.exit(1 if failed else 0)
