"""A user at random with the «Сохранить как» panel on a real save dialog (Windows, a real mouse).

Moves over the panel, clicks and double-clicks its buttons, clicks in the list of files, drags the dialog, goes to
another window and back.  The panel's button must act only when the mouse was pressed and let go on it; and what Tk
says about the mouse is compared with what the hand did, to see where it makes a press or a release up.
"""

from __future__ import annotations

import contextlib
import ctypes
import faulthandler
import os
import queue
import random
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SWITCHER_HOME", tempfile.mkdtemp(prefix="switcher-mouse-"))
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true"
MOVE, DOWN, UP, ABSOLUTE = 0x0001, 0x0002, 0x0004, 0x8000
SECONDS = float(os.environ.get("MOUSE_SECONDS", "75"))


def say(kind: str, text: str) -> None:
    print(f"{kind}: {text}", flush=True)
    if ON_CI:
        escaped = text.replace("%", "%25").replace("\n", "%0A")[:12000]
        print(f"::{'error' if kind == 'FAIL' else 'notice'} title=Mouse::{escaped}", flush=True)


def save_dialog(folder: str) -> None:
    """Another program with a save dialog open, again and again."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    while True:
        filedialog.asksaveasfilename(initialdir=folder, initialfile="745-605_4_acme_box.pdf",
                                     filetypes=[("PDF", "*.pdf")])
        time.sleep(0.5)


def another_program() -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title("Another program")
    root.geometry("260x110+740+600")
    root.mainloop()


class Hand:
    """The user's hand; what it really did, for comparing."""

    def __init__(self, story):
        self.user32 = ctypes.WinDLL("user32")
        self.user32.mouse_event.argtypes = (ctypes.c_uint32,) * 4 + (ctypes.c_size_t,)
        self.width, self.height = self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)
        self.x, self.y, self.story = self.width - 30, self.height - 60, story
        self.down_at = self.up_at = None      # (time, point) of the last real press and release

    def to(self, point, jump: int = 30) -> None:
        x0, y0 = self.x, self.y
        steps = max(1, round(max(abs(point[0] - x0), abs(point[1] - y0)) / jump))
        for step in range(1, steps + 1):
            self.x, self.y = x0 + (point[0] - x0) * step // steps, y0 + (point[1] - y0) * step // steps
            self.user32.mouse_event(MOVE | ABSOLUTE, self.x * 65536 // self.width + 1, self.y * 65536 // self.height + 1,
                                    0, 0)
            time.sleep(0.008)

    def press(self) -> None:
        self.down_at = (time.monotonic(), (self.x, self.y))
        self.story("hand", f"PRESS at {self.x},{self.y}")
        self.user32.mouse_event(DOWN, 0, 0, 0, 0)

    def release(self) -> None:
        self.up_at = (time.monotonic(), (self.x, self.y))
        self.story("hand", f"RELEASE at {self.x},{self.y}")
        self.user32.mouse_event(UP, 0, 0, 0, 0)

    def click(self, held: float) -> None:
        self.press()
        time.sleep(held)
        self.release()


def main() -> int:
    import customtkinter as ctk

    from switcher.config import Config
    from switcher.platform.win_savebar import Parts, WindowsSaveDialogs, _rect, user32
    from switcher.savebar_ui import SaveBarPanel

    order = Path(os.path.realpath(tempfile.mkdtemp(prefix="order-"))) / "ACME 4 pl"
    for name in ("one", "two", "three"):
        (order / name).mkdir(parents=True)
    seed = int(os.environ.get("MOUSE_SEED", "0")) or random.randrange(1, 10**6)
    rnd = random.Random(seed)
    lines: list[str] = []
    began = time.monotonic()

    def story(who: str, what: str) -> None:
        lines.append(f"{(time.monotonic() - began) * 1000:.0f} {who}: {what}")

    root = ctk.CTk()
    root.withdraw()
    config = Config()
    config.save_bar.enabled = config.save_bar.make_pdf_folder = True
    backend = SimpleNamespace(notify=lambda *a: story("notify", str(a)[:90]), save_bar_press=None, save_bar_keys={},
                              save_bar_dialog=0)
    system = WindowsSaveDialogs()
    panel = SaveBarPanel(root, SimpleNamespace(config=config, backend=backend, stop_event=threading.Event()), system)
    hand, jobs, done = Hand(story), queue.Queue(), threading.Event()
    wrong: list[str] = []
    made_up: list[str] = []
    counts = {"runs": 0, "clicks on a button": 0}

    # -- what the panel does ------------------------------------------------------------------------------------

    def button_under(point) -> int | None:
        if panel.position is None:
            return None
        x, y = point[0] - panel.position[0], point[1] - panel.position[1]
        if not (0 <= y < panel.size[1] and 0 <= x < panel.size[0]):
            return None
        edges = [0, *panel.gap_points, panel.size[0]]
        return next((i for i in range(len(edges) - 1) if edges[i] <= x < edges[i + 1]), None)

    pressed_on: dict[str, int | None] = {"down": None, "up": None}
    press, release = hand.press, hand.release

    def watched_press():
        pressed_on["down"], pressed_on["up"] = button_under((hand.x, hand.y)), None
        press()

    def watched_release():
        pressed_on["up"] = button_under((hand.x, hand.y))
        if pressed_on["down"] is not None and pressed_on["down"] == pressed_on["up"]:
            counts["clicks on a button"] += 1
        release()

    hand.press, hand.release = watched_press, watched_release
    started = panel._start

    def watched_start(index: int, dialog: int) -> None:
        counts["runs"] += 1
        now = time.monotonic()
        fresh = hand.up_at is not None and now - hand.up_at[0] < 0.6
        right = fresh and pressed_on["down"] == index and pressed_on["up"] == index
        story("PANEL", f"button {index} acts{'' if right else ' BY ITSELF'} (mouse at {hand.x},{hand.y}, dialog {dialog:#x})")
        if not right:
            wrong.append("\n".join(lines[-45:]))
        started(index, dialog)

    panel._start = watched_start
    hid, showed = system.hide, system.show

    def watched_hide(hwnd):
        if hwnd == panel.hwnd and panel.position is not None:
            story("panel", f"hides (front {system.foreground():#x})")
        hid(hwnd)

    def watched_show(hwnd, x, y):
        if hwnd == panel.hwnd:
            story("panel", f"shows at {x},{y} {panel.where}")
        showed(hwnd, x, y)

    system.hide, system.show = watched_hide, watched_show
    panel.start()

    # -- what Tk says -------------------------------------------------------------------------------------------

    def seen(event):
        kind = {4: "press", 5: "release", 7: "enter", 8: "leave"}[int(event.type)]
        real = hand.down_at if kind == "press" else hand.up_at if kind == "release" else None
        note = ""
        if kind in ("press", "release") and (real is None or time.monotonic() - real[0] > 0.25):
            note = " — MADE UP"
        story("Tk", f"{kind} {str(event.widget)[-28:]} at {event.x_root},{event.y_root}{note}")
        if note:
            made_up.append("\n".join(lines[-22:]))

    for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        root.bind_all(sequence, seen, add="+")

    def poll():
        while not jobs.empty():
            jobs.get()()
        if done.is_set():
            root.quit()
        else:
            root.after(20, poll)

    windows: list = []

    def open_window():
        top = ctk.CTkToplevel(root)
        top.geometry("300x140+640+420")
        ctk.CTkLabel(top, text="Внести в CRM").pack(pady=8)
        ctk.CTkButton(top, text="Закрыть", command=top.destroy).pack(pady=8)
        top.lift()
        top.focus_force()
        windows.append(top)

    def close_windows():
        while windows:
            with contextlib.suppress(Exception):
                windows.pop().destroy()

    # -- the user ------------------------------------------------------------------------------------------------

    def find_dialog() -> int:
        user32.FindWindowExW.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p)
        user32.FindWindowExW.restype = ctypes.c_void_p
        found = user32.FindWindowExW(None, None, "#32770", None)
        while found and not (user32.IsWindowVisible(found) and system.is_save_dialog(found)):
            found = user32.FindWindowExW(None, found, "#32770", None)
        return int(found or 0)

    def user() -> None:
        deadline = time.monotonic() + 25
        dialog = 0
        while time.monotonic() < deadline and not dialog:
            dialog = find_dialog()
            time.sleep(0.2)
        if not dialog:
            say("FAIL", "no save dialog opened")
            wrong.append("no dialog")
            return
        time.sleep(1.0)
        user32.SetWindowPos(dialog, None, 20, 20, 960, 560, 0x0004 | 0x0010)
        time.sleep(0.5)

        def title(offset=300):
            left, top, _right, _bottom = _rect(dialog)
            return left + offset, top + 12

        hand.to(title())
        hand.click(0.05)                                     # to the front
        while time.monotonic() < deadline and panel.position is None:
            time.sleep(0.1)
        if panel.position is None:
            say("FAIL", f"no panel: dialog {dialog:#x}, front {system.foreground():#x}, save dialog {system.is_save_dialog(dialog)}")
            wrong.append("no panel")
            return
        folder = system.folder(dialog)
        say("ok", f"seed {seed}; dialog {_rect(dialog)}, folder {folder}, panel {panel.position} {panel.size} {panel.where}, "
                  f"gaps {panel.gap_points}, screen {hand.width}x{hand.height}")

        def on_button(index=None):
            edges = [0, *panel.gap_points, panel.size[0]]
            i = rnd.randrange(len(edges) - 1) if index is None else index
            x, y = panel.position or (300, 110)
            return x + rnd.randint(edges[i] + 8, edges[i + 1] - 8), y + rnd.randint(3, panel.size[1] - 4)

        def in_list(empty=True):
            items = Parts(dialog).items
            left, top, right, bottom = _rect(items) if items else (300, 200, 800, 400)
            if empty:
                return right - rnd.randint(30, 120), bottom - rnd.randint(15, 60)
            return left + rnd.randint(40, 120), top + rnd.randint(30, 75)

        def pass_over():
            story("user", "passes over the panel")
            hand.to(on_button(), rnd.choice([8, 20, 45, 90]))
            time.sleep(rnd.choice([0, 0.02, 0.1, 0.3]))
            hand.to(on_button(), rnd.choice([8, 20, 45, 90]))

        def click_button(times=1):
            story("user", f"clicks a button of the panel{' twice' if times > 1 else ''}")
            hand.to(on_button(), 30)
            time.sleep(rnd.uniform(0.05, 0.2))
            for _ in range(times):
                hand.click(rnd.uniform(0.03, 0.16))
                time.sleep(rnd.uniform(0.05, 0.14))

        def click_list():
            story("user", "clicks in the list of files")
            hand.to(in_list(rnd.random() < .6), rnd.choice([30, 60, 120]))
            time.sleep(rnd.choice([0, 0.03, 0.12]))
            hand.click(rnd.uniform(0.05, 0.3))

        def drag_dialog():
            story("user", "drags the dialog by its title")
            start = title(rnd.randint(200, 500))
            hand.to(start, 40)
            hand.press()
            time.sleep(0.05)
            left, top, *_ = _rect(dialog)
            hand.to((start[0] + rnd.randint(-15, 40) - (left - 20) // 2, start[1] + rnd.randint(-8, 40) - (top - 20) // 2), 12)
            time.sleep(rnd.choice([0.02, 0.2]))
            hand.release()

        def slide_on():
            story("user", "presses beside the panel and slides on it")
            x, y = panel.position or (300, 110)
            hand.to((x + panel.size[0] + rnd.randint(15, 60), y + 10), 30)
            hand.press()
            time.sleep(0.05)
            hand.to(on_button(len(panel.gap_points)), 15)
            time.sleep(0.05)
            hand.release()

        def slide_off():
            story("user", "presses a button and slides off")
            hand.to(on_button(), 30)
            hand.press()
            time.sleep(0.05)
            hand.to(in_list(), 40)
            hand.release()

        def another_window():
            story("user", "goes to another program and back")
            hand.to((800, 650), 60)
            hand.click(0.08)
            time.sleep(rnd.uniform(0.1, 0.6))
            hand.to(title(), 60)
            hand.click(0.08)

        def leave_in_a_hurry():
            story("user", "presses a button and the dialog goes back meanwhile")
            hand.to(on_button(), 30)
            hand.press()
            user32.SetForegroundWindow(other_hwnd())
            time.sleep(rnd.uniform(0.1, 0.25))
            hand.release()
            time.sleep(0.2)
            hand.to(title(), 60)
            hand.click(0.08)

        def other_hwnd():
            user32.FindWindowW.restype = ctypes.c_void_p
            return ctypes.c_void_p(user32.FindWindowW(None, "Another program"))

        def own_window():
            story("user", "a window of Switcher opens, is dragged by its title and closed")
            jobs.put(open_window)
            time.sleep(0.7)
            hand.to((760, 520), 40)
            hand.to((760, 436), 20)
            hand.press()
            hand.to((760 + rnd.randint(-20, 20), 450), 6)
            time.sleep(rnd.choice([0.05, 0.3]))
            hand.release()
            time.sleep(rnd.choice([0, 0.2]))
            if rnd.random() < .5:
                jobs.put(close_windows)
            hand.to(title(), 60)
            hand.click(0.08)
            jobs.put(close_windows)

        deeds = [(pass_over, 30), (click_button, 14), (lambda: click_button(2), 8), (click_list, 22), (drag_dialog, 10),
                 (slide_on, 5), (slide_off, 5), (another_window, 6), (leave_in_a_hurry, 4), (own_window, 5)]
        end = time.monotonic() + SECONDS
        count = 0
        while time.monotonic() < end and len(wrong) < 4 and user32.IsWindow(dialog):
            count += 1
            rnd.choices([d for d, _ in deeds], [w for _, w in deeds])[0]()
            time.sleep(rnd.choice([0, 0.03, 0.1, 0.4]))
            now = system.folder(dialog)
            if now and Path(now[0]).name == "PDF" and rnd.random() < .3:
                story("user", "back to the order's folder")
                time.sleep(0.8)
                system.go_into(dialog, str(order))
        say("ok", f"{count} deeds; {counts}; by itself {len(wrong)}; Tk made up {len(made_up)}")

    def hand_thread():
        try:
            user()
        finally:
            done.set()

    def broken(what):
        wrong.append("check")
        say("FAIL", f"the check itself: {what.exc_type.__name__}: {what.exc_value} (line {what.exc_traceback.tb_lineno})")

    threading.excepthook = broken
    others = [subprocess.Popen([sys.executable, __file__, "--save-dialog", str(order)]),
              subprocess.Popen([sys.executable, __file__, "--another-program"])]
    try:
        threading.Thread(target=hand_thread, daemon=True).start()
        root.after(20, poll)
        root.mainloop()
    finally:
        for other in others:
            other.kill()
    for what in wrong[:3]:
        say("FAIL", f"a button acted by itself:\n{what}")
    for what in made_up[:4]:
        say("ok", f"Tk made this up:\n{what}")
    return 1 if wrong else 0


if __name__ == "__main__":
    if "--save-dialog" in sys.argv:
        save_dialog(sys.argv[-1])
    elif "--another-program" in sys.argv:
        another_program()
    else:
        faulthandler.dump_traceback_later(170, exit=True)
        sys.exit(main())
