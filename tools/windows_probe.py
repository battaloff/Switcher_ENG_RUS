"""Temporary: two questions to a real Windows.

python tools/windows_probe.py button   — why a click on a button with a new caption was not heard in the tests
python tools/windows_probe.py enter    — which way of pressing Enter in a save dialog's address bar opens the folder,
                                         and what it does when the keyboard has gone elsewhere meanwhile
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
os.environ.setdefault("SWITCHER_HOME", tempfile.mkdtemp(prefix="switcher-probe-"))
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true"


def say(text: str) -> None:
    print(text, flush=True)
    if ON_CI:
        print("::notice title=Probe::" + text.replace("%", "%25").replace("\n", "%0A")[:14000], flush=True)


def button() -> None:
    from switcher import ctk as ours
    from switcher import gui

    root = gui.make_root()
    lines: list[str] = []
    for name in ("_on_enter", "_on_leave", "_on_release", "_click_animation"):
        was = getattr(ours.Button, name)

        def traced(self, *args, name=name, was=was):
            at = f"{args[0].widget} {args[0].x_root},{args[0].y_root}" if args and args[0] is not None else "-"
            lines.append(f"{name} {at}: inside {self._mouse_inside}, blink {self._click_animation_running}")
            return was(self, *args)

        setattr(ours.Button, name, traced)
    ours.mouse = ours.Mouse()
    ours.mouse.listens = ours.mouse.hears = True
    ends = ours.Mouse.click_ends_on

    def traced_ends(self, windows):
        clicked = self.clicked
        answer = ends(self, windows)
        lines.append(f"click_ends_on: clicked {clicked}, of {windows}: {answer}")
        return answer

    ours.Mouse.click_ends_on = traced_ends
    user32 = ctypes.WinDLL("user32")
    verdicts = []
    for turn in range(3):
        for place in ("far", "caption", "edge", "beside", "moving"):
            lines.clear()
            ours.mouse = ours.Mouse()
            ours.mouse.listens = ours.mouse.hears = True
            top = gui.ctk.CTkToplevel(root)
            top.attributes("-topmost", True)
            acted = []
            b = gui.ctk.CTkButton(top, text="Исправить в CRM", command=lambda acted=acted: acted.append(1))
            b.pack()
            root.update()
            left, upper = top.winfo_rootx(), top.winfo_rooty()
            x, y = {"far": (900, 700), "caption": (left + 70, upper + 14), "edge": (left + 1, upper + 14),
                    "beside": (left - 20, upper + 14), "moving": (left + 70, upper + 14)}[place]
            user32.SetCursorPos(x, y)
            if place != "moving":
                time.sleep(0.05)
                root.update()
            state = {"captured": False}

            def heard(message, part, state=state):
                ours.mouse.heard(message, part.winfo_id(), state["captured"])

            def click(part, state=state, acted=acted, b=b):
                heard(ours.WM_LBUTTONDOWN, part)
                part.event_generate("<ButtonPress-1>", x=5, y=5)
                lines.append(f"  after the press: pressed {ours.mouse.pressed}, inside {b._mouse_inside}")
                state["captured"] = True
                heard(ours.WM_LBUTTONUP, part)
                part.event_generate("<ButtonRelease-1>", x=5, y=5)
                state["captured"] = False
                time.sleep(0.12)
                root.update()
                lines.append(f"acted {acted}, inside {b._mouse_inside}")

            lines.append(f"the pointer {place} at {x},{y}; window {left},{upper} {top.winfo_width()}x{top.winfo_height()}")
            heard(ours.WM_MOUSEMOVE, b._canvas)
            b._canvas.event_generate("<Enter>", x=5, y=5)
            click(b._canvas)
            b.configure(text="")
            b.configure(text="Другая надпись")
            root.update()
            lines.append(f"a new caption {b._text_label} id {b._text_label.winfo_id()}, inside {b._mouse_inside}")
            heard(ours.WM_MOUSEMOVE, b._text_label)
            b._text_label.event_generate("<Enter>", x=5, y=5)
            click(b._text_label)
            verdicts.append(f"{turn} {place}: {acted}")
            if acted != [1, 1]:
                say("\n".join(lines))
            top.destroy()
            root.update()
    say("; ".join(verdicts))


def enter() -> None:
    import windows_mouse_check as check

    from switcher.platform import win_savebar as w

    user32 = w.user32
    lines: list[str] = []
    began = time.monotonic()

    def story(text: str) -> None:
        lines.append(f"{(time.monotonic() - began) * 1000:.0f} {text}")

    class Story(logging.Handler):
        def emit(self, record):
            story("log: " + record.getMessage())

    logging.getLogger("switcher").setLevel(logging.INFO)
    logging.getLogger("switcher").addHandler(Story())
    order = Path(os.path.realpath(tempfile.mkdtemp(prefix="order-"))) / "ACME 4 pl"
    (order / "PDF").mkdir(parents=True)
    other = subprocess.Popen([sys.executable, check.__file__, "--save-dialog", str(order)])
    system = w.WindowsSaveDialogs()
    user32.FindWindowExW.argtypes = (w.wintypes.HWND, w.wintypes.HWND, w.wintypes.LPCWSTR, w.wintypes.LPCWSTR)
    user32.FindWindowExW.restype = w.wintypes.HWND

    def find() -> int:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            found = user32.FindWindowExW(None, None, "#32770", None)
            while found and not (user32.IsWindowVisible(found) and system.is_save_dialog(found)):
                found = user32.FindWindowExW(None, found, "#32770", None)
            if found:
                time.sleep(1.2)
                user32.SetWindowPos(found, None, 20, 20, 960, 560, 0x0004 | 0x0010)
                time.sleep(0.4)
                hand = check.Hand(lambda *a: None)
                hand.to((400, 32), 60)
                hand.click()
                time.sleep(0.3)
                return int(found)
            time.sleep(0.2)
        raise SystemExit("no dialog")

    down, up, char = 0x0100, 0x0101, 0x0102
    scan = 0x1C << 16

    def send(edit, *messages):
        for message in messages:
            w.send_message(edit, message, 0x0D, scan | (0xC0000001 if message == up else 1))

    ways = {
        "sent down+up": lambda e: send(e, down, up),
        "sent down+char+up": lambda e: send(e, down, char, up),
        "sent char": lambda e: send(e, char),
        "posted down+up": lambda e: (user32.PostMessageW(e, down, 0x0D, scan | 1), user32.PostMessageW(e, up, 0x0D, scan | 0xC0000001)),
        "pressed": lambda e: system._press([0x0D]),
    }
    # what the user may have done by the time the Enter goes: nothing; clicked in the file name box; in the list
    hand = check.Hand(lambda *a: None)
    results: list[str] = []
    dialog = find()
    for moved in ("", "file name box", "list"):
        for name, way in ways.items():
            if not user32.IsWindow(dialog):
                dialog = find()
            if not w._same((system.folder(dialog) or ("",))[0], str(order)):
                system.go_into(dialog, str(order))
                time.sleep(0.5)
            parts = w.Parts(dialog)
            edit = system.open_address_bar(dialog, parts.items, ways=("click",))
            if not edit:
                results.append(f"[{moved or 'stays'}] {name}: the bar did not open")
                continue
            w.set_text(edit, str(order / "PDF") + "\\")
            if moved:
                rect = w._rect(parts.file_edit if moved == "file name box" else parts.items)
                hand.to(((rect[0] + rect[2]) // 2, rect[3] - (10 if moved == "file name box" else 25)), 200)
                hand.click(0.05)
                time.sleep(0.02)
            at = w._class(system.focused(dialog)) if system.focused(dialog) else None
            way(edit)
            arrived, took = False, time.monotonic()
            while time.monotonic() - took < 2.0 and user32.IsWindow(dialog) and not arrived:
                time.sleep(0.03)
                now = system.folder(dialog)
                arrived = bool(now) and w._same(now[0], str(order / "PDF"))
            took = time.monotonic() - took
            alive = bool(user32.IsWindow(dialog))
            answer = ""
            if not alive:
                time.sleep(0.4)
                answer = (order.parent / check.ANSWERS).read_text(encoding="utf-8").splitlines()[-1].replace(str(order.parent).replace("\\", "/"), "…")
            open_still = bool(alive and system._address_edit(dialog))
            results.append(f"[{moved or 'stays'}] {name}: {'ARRIVED in %.2f s' % took if arrived else 'did not arrive'}"
                           f"{'' if alive else ', THE DIALOG CLOSED: ' + answer}{', the bar is still open' if open_still else ''} (keyboard was in {at})")
            if open_still:
                system._leave_address_bar(dialog)
                time.sleep(0.3)
    say("\n".join(results))
    say("\n".join(lines[-60:]))
    other.kill()


def clicks() -> None:
    """The dialog is told to open "PDF" while the user clicks in the file name box or in the list."""
    import windows_mouse_check as check

    from switcher.platform import win_savebar as w

    user32 = w.user32
    lines: list[str] = []
    began = time.monotonic()

    class Story(logging.Handler):
        def emit(self, record):
            lines.append(f"{(time.monotonic() - began) * 1000:.0f} {record.getMessage()}")

    logging.getLogger("switcher").setLevel(logging.INFO)
    logging.getLogger("switcher").addHandler(Story())
    order = Path(os.path.realpath(tempfile.mkdtemp(prefix="order-"))) / "ACME 4 pl"
    (order / "PDF").mkdir(parents=True)
    other = subprocess.Popen([sys.executable, check.__file__, "--save-dialog", str(order)])
    system = w.WindowsSaveDialogs()
    user32.FindWindowExW.argtypes = (w.wintypes.HWND, w.wintypes.HWND, w.wintypes.LPCWSTR, w.wintypes.LPCWSTR)
    user32.FindWindowExW.restype = w.wintypes.HWND
    hand = check.Hand(lambda *a: None)

    def find() -> int:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            found = user32.FindWindowExW(None, None, "#32770", None)
            while found and not (user32.IsWindowVisible(found) and system.is_save_dialog(found)):
                found = user32.FindWindowExW(None, found, "#32770", None)
            if found:
                time.sleep(1.2)
                user32.SetWindowPos(found, None, 20, 20, 960, 560, 0x0004 | 0x0010)
                time.sleep(0.4)
                hand.to((400, 32), 60)
                hand.click()
                time.sleep(0.3)
                return int(found)
            time.sleep(0.2)
        raise SystemExit("no dialog")

    results: list[str] = []
    dialog = find()
    for moved in ("file name box", "list"):
        for wait in (0.0, 0.01, 0.02, 0.03, 0.04, 0.06, 0.08, 0.12, 0.2, 0.35):
            if not user32.IsWindow(dialog):
                dialog = find()
            if not w._same((system.folder(dialog) or ("",))[0], str(order)):
                system.go_into(dialog, str(order))
                time.sleep(0.4)
            parts = w.Parts(dialog)
            name = w.get_text(parts.file_edit)
            rect = w._rect(parts.file_edit if moved == "file name box" else parts.items)
            hand.to(((rect[0] + rect[2]) // 2, rect[3] - (10 if moved == "file name box" else 25)), 200)
            box = {}
            lines.clear()
            began = time.monotonic()
            worker = threading.Thread(target=lambda: box.update(went=system.go_into(dialog, str(order / "PDF"))))
            worker.start()
            time.sleep(wait)
            hand.click(0.03)
            worker.join(12)
            alive = bool(user32.IsWindow(dialog))
            kept = w.get_text(w.Parts(dialog).file_edit) if alive else None
            verdict = f"[{moved}, {wait * 1000:.0f} ms] went {box.get('went')} by {system.last_route or None}"
            if not alive:
                time.sleep(0.4)
                verdict += ", THE DIALOG CLOSED: " + (order.parent / check.ANSWERS).read_text(encoding="utf-8").splitlines()[-1][-60:]
            elif kept != name:
                verdict += f", THE NAME CHANGED: {kept!r}"
            results.append(verdict)
            if not alive or not box.get("went"):
                results.append("    " + " | ".join(line.replace("save bar: ", "") for line in lines[-9:]))
    say("\n".join(results))
    other.kill()


def broken(what) -> None:
    say(f"the probe itself: {what.exc_type.__name__}: {what.exc_value} (line {what.exc_traceback.tb_lineno})")


if __name__ == "__main__":
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    threading.excepthook = broken
    {"button": button, "enter": enter, "clicks": clicks}[sys.argv[1]]()
