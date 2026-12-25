"""A button of Switcher answers a click on it, never the mouse passing over it (Windows, a real mouse).

The user (25.12.2026): «Почему иногда программа создаёт сама папку pdf? даже если нечего не нажимаешь а просто
проводишь мышкой».  CustomTkinter 6 runs a button's command on <ButtonRelease-1>, wherever the mouse was pressed,
and Tk for Windows makes that event up: it compares the mouse button now with what it saw last, and a quarter of a
second after the mouse has left its window it looks once more (tkWinPointer.c, MouseTimerProc).  A press in
another program at that moment is remembered, its release is never seen, and the next time the mouse comes over a
button of ours Tk says «released» to it.

The panel's window and the mouse are real here; the save dialog it stands on is made up, and its folder is a
temporary one.
"""

from __future__ import annotations

import ctypes
import faulthandler
import os
import queue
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
OTHER = (150, 360, 500, 250)                  # another program's window: left, top, width, height
EMPTY = (850, 560)                            # a place on the desktop with no window of ours


def say(kind: str, text: str) -> None:
    print(f"{kind}: {text}", flush=True)
    if ON_CI:
        escaped = text.replace("%", "%25").replace("\n", "%0A")
        print(f"::{'error' if kind == 'FAIL' else 'notice'} title=Mouse::{escaped}", flush=True)


def another_program() -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title("Another program")
    left, top, width, height = OTHER
    root.geometry(f"{width}x{height}+{left}+{top}")
    root.attributes("-topmost", True)
    root.mainloop()


class Mouse:
    """The user's hand: real mouse input, as the driver sends it."""

    def __init__(self):
        self.user32 = ctypes.WinDLL("user32")
        self.user32.mouse_event.argtypes = (ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                            ctypes.c_size_t)
        self.width, self.height = self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)
        self.x, self.y = EMPTY

    def to(self, point, seconds: float = 0.12) -> None:
        steps = max(1, round(seconds / 0.01))
        x0, y0 = self.x, self.y
        for step in range(1, steps + 1):
            self.x = x0 + (point[0] - x0) * step // steps
            self.y = y0 + (point[1] - y0) * step // steps
            self.user32.mouse_event(MOVE | ABSOLUTE, self.x * 65536 // self.width + 1, self.y * 65536 // self.height + 1,
                                    0, 0)
            time.sleep(seconds / steps)

    def press(self) -> None:
        self.user32.mouse_event(DOWN, 0, 0, 0, 0)

    def release(self) -> None:
        self.user32.mouse_event(UP, 0, 0, 0, 0)

    def click(self, held: float = 0.09) -> None:
        self.press()
        time.sleep(held)
        self.release()


def main() -> int:
    import customtkinter as ctk

    from switcher.config import Config
    from switcher.platform.win_savebar import WindowsSaveDialogs
    from switcher.savebar import Geometry
    from switcher.savebar_ui import SaveBarPanel

    order = Path(tempfile.mkdtemp(prefix="order-")) / "ACME 4 pl"
    order.mkdir()

    class MadeUpDialog(WindowsSaveDialogs):
        """No dialog: only where it would be.  The panel's own window is Windows' (prepare, show, hide)."""

        def __init__(self):
            super().__init__()
            self.front, self.copied = 1, []

        def foreground(self):
            return self.front

        def is_save_dialog(self, hwnd):
            return True

        def alive(self, hwnd):
            return True

        def dialog_rect(self, hwnd):
            return 80, 60, 1000, 700

        def geometry(self, hwnd, measure=True):
            return Geometry((80, 60, 1000, 700), (80, 100, 1000, 134), 100, 1.0)

        def folder(self, hwnd):
            return str(order), order.name

        def go_into(self, hwnd, folder, timeout=4.0):
            return True

        def caret_to_start(self, hwnd):
            pass

        def copy(self, text):
            self.copied.append(text)

        def focus(self, hwnd):
            pass

    root = ctk.CTk()
    root.withdraw()
    config = Config()
    config.save_bar.enabled = config.save_bar.make_pdf_folder = True
    backend = SimpleNamespace(notify=lambda *a: None, save_bar_press=None, save_bar_keys={}, save_bar_dialog=0)
    dialog = MadeUpDialog()
    panel = SaveBarPanel(root, SimpleNamespace(config=config, backend=backend, stop_event=threading.Event()), dialog)
    panel.start()

    story, begun, jobs, failed, done = [], time.monotonic(), queue.Queue(), [], threading.Event()
    clicks: list[str] = []

    def seen(event):
        names = {4: "press", 5: "release", 7: "enter", 8: "leave"}
        story.append(f"{(time.monotonic() - begun) * 1000:.0f} {names.get(int(event.type), event.type)}")

    for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        root.bind_all(sequence, seen, add="+")

    def poll():
        while not jobs.empty():
            job, answered = jobs.get()
            job()
            answered.set()
        if done.is_set():
            root.quit()
        else:
            root.after(20, poll)

    def in_tk(job):
        answered = threading.Event()
        jobs.put((job, answered))
        answered.wait(10)

    def result(name: str, expected: bool) -> None:
        """Did the panel's button act (it copies the folder's name and makes "PDF")?"""
        time.sleep(0.4)
        pdf = order / "PDF"
        acted = pdf.exists() or bool(dialog.copied) or bool(clicks)
        times = len(dialog.copied) + len(clicks)
        text = (f"{name}: {'acted' if acted else 'nothing'}"
                f"{' (PDF made)' if pdf.exists() else ''}{f', {times} times' if times > 1 else ''}; Tk saw: {story or '—'}")
        right = acted == expected and times <= 1
        say("ok" if right else "FAIL", text)
        if not right:
            failed.append(name)
        if pdf.exists():
            pdf.rmdir()
        dialog.copied.clear()
        clicks.clear()
        story.clear()

    def user() -> None:
        mouse = Mouse()
        mouse.to(EMPTY, 0.05)
        deadline = time.monotonic() + 15
        while panel.position is None and time.monotonic() < deadline:
            time.sleep(0.05)
        if panel.position is None:
            say("FAIL", "the panel did not appear")
            failed.append("panel")
            return
        x, y = panel.position
        button = (x + 40, y + panel.size[1] // 2)
        end = (x + panel.size[0] - 20, button[1])
        list_of_files = (OTHER[0] + 200, OTHER[1] + 150)
        say("ok", f"the panel is at {panel.position}, {panel.size}; the button at {button}; screen {mouse.width}x{mouse.height}")
        time.sleep(1.0)                      # the other program's window is up
        story.clear()

        def over_the_panel():
            mouse.to(button)
            time.sleep(0.1)
            mouse.to(end, 0.3)
            time.sleep(0.05)

        for _ in range(3):
            over_the_panel()
            mouse.to(EMPTY)
        result("the mouse only passes over the panel", False)

        for quick in (0.03, 0.08, 0.14, 0.20):
            over_the_panel()
            mouse.to(list_of_files, quick)               # off to the list of files …
            mouse.click(held=0.3)                        # … and a click there, while Tk looks once more
            time.sleep(0.3)
            result(f"a click in another program {quick * 1000:.0f} ms after the panel", False)
            over_the_panel()
            result("… and the mouse passes over the panel again", False)
            mouse.to(EMPTY)

        # the panel goes away under a pressed button (the dialog closed), and comes back
        mouse.to(button)
        mouse.press()
        time.sleep(0.06)
        dialog.front = 0
        time.sleep(0.2)
        mouse.release()
        time.sleep(0.3)
        mouse.to(EMPTY)
        dialog.front = 1
        time.sleep(0.8)
        over_the_panel()
        result("the panel went away under a pressed button, came back, the mouse passes over it", False)
        mouse.to(EMPTY)

        # a window of ours opens right under the mouse (F9: «Исправить в CRM»)
        over_the_panel()
        mouse.to(list_of_files, 0.08)
        mouse.click(held=0.3)
        time.sleep(0.3)
        mouse.to(EMPTY)
        window = {}

        def open_window():
            top = window["top"] = ctk.CTkToplevel(root)
            top.geometry(f"260x120+{EMPTY[0] - 130}+{EMPTY[1] - 60}")
            top.attributes("-topmost", True)
            ctk.CTkButton(top, text="Исправить в CRM", command=lambda: clicks.append("CRM")).pack(fill="both", expand=True)

        in_tk(open_window)
        time.sleep(0.8)
        mouse.to((EMPTY[0] + 12, EMPTY[1] + 6))
        result("a window with a button opens under the mouse", False)
        mouse.click()
        result("a click on that button", True)
        in_tk(lambda: window["top"].destroy())

        mouse.to(button)
        time.sleep(0.1)
        mouse.click()
        result("a click on the panel", True)
        mouse.to(EMPTY)
        time.sleep(0.4)
        mouse.to(button)
        mouse.press()
        time.sleep(0.05)
        mouse.to(EMPTY)
        mouse.release()
        result("pressed on the panel, let go elsewhere", False)
        mouse.to(list_of_files)
        mouse.press()
        time.sleep(0.05)
        mouse.to(button)
        mouse.release()
        result("pressed elsewhere, let go on the panel", False)
        over_the_panel()
        mouse.to(list_of_files, 0.08)
        mouse.press()
        mouse.to(button, 0.1)                            # back over the panel with the button held
        time.sleep(0.3)
        mouse.release()
        result("pressed elsewhere right after the panel, let go on it", False)
        mouse.to(EMPTY)
        time.sleep(0.4)
        mouse.to(button)
        time.sleep(0.05)
        mouse.click(held=0.03)
        result("a quick click on the panel after all that", True)

    def hand():
        try:
            user()
        finally:
            done.set()

    def broken(what):
        failed.append("check")
        say("FAIL", f"the check itself: {what.exc_type.__name__}: {what.exc_value} (line {what.exc_traceback.tb_lineno})")

    threading.excepthook = broken

    other = subprocess.Popen([sys.executable, __file__, "--another-program"])
    try:
        threading.Thread(target=hand, daemon=True).start()
        root.after(20, poll)
        root.mainloop()
    finally:
        other.kill()
    print("failed:", failed or "nothing")
    return 1 if failed else 0


if __name__ == "__main__":
    if "--another-program" in sys.argv:
        another_program()
    else:
        faulthandler.dump_traceback_later(100, exit=True)
        sys.exit(main())
