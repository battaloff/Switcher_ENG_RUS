"""Switcher's buttons act on a click on them and at no other time (Windows: a real mouse, a real save dialog).

The user (25.12.2026): «Почему иногда программа создаёт сама папку pdf? даже если нечего не нажимаешь а просто
проводишь мышкой» — switcher/ctk.py tells why.  A hand does here, to the «Сохранить как» panel and to a window like
F9's, all that made a button act by itself, then clicks them, then does everything at random.  Which button was under
the mouse when it was really pressed and let go is asked of Windows, not of Tk.

    python tools/windows_mouse_check.py [seed] [--library]     --library: CustomTkinter's own buttons, which must fail

Tk looks where the mouse is 250 ms after it came over a window of ours, and again every 250 ms while it is there
(tkWinPointer.c, MouseTimerProc).  To be missed by Tk, a click must be going on at that moment: so the hand passes
over a button quickly, presses elsewhere at once and holds for HOLD seconds.
"""

from __future__ import annotations

import contextlib
import ctypes
import faulthandler
import logging
import os
import queue
import random
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SWITCHER_HOME", tempfile.mkdtemp(prefix="switcher-mouse-"))
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true"
LIBRARY = "--library" in sys.argv
SECONDS = float(os.environ.get("MOUSE_SECONDS", "30"))          # of doing things at random
MOVE, DOWN, UP, ABSOLUTE = 0x0001, 0x0002, 0x0004, 0x8000
GA_ROOT = 2
HOLD = 0.35
BLINK = 0.13          # seconds; the library blinks a button after a click and does not hear another one so soon
CRM, CLOSE = "«Исправить в CRM»", "«Закрыть»"
ANSWERS = "answers.txt"     # beside the order's folder: what the save dialogs answered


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
        answer = filedialog.asksaveasfilename(initialdir=folder, initialfile="745-605_4_acme_box.pdf",
                                              filetypes=[("PDF", "*.pdf")])
        with open(Path(folder).parent / ANSWERS, "a", encoding="utf-8") as answers:
            answers.write(f"saved as {answer}\n" if answer else "cancelled\n")
        time.sleep(0.5)


def another_program() -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title("Another program")
    root.geometry("260x110+740+600")
    root.mainloop()


class Hand:
    """The user's hand, and what of ours was under the mouse when it was pressed and let go."""

    def __init__(self, story):
        self.user32 = ctypes.WinDLL("user32")
        self.user32.mouse_event.argtypes = (ctypes.c_uint32,) * 4 + (ctypes.c_size_t,)
        self.user32.WindowFromPoint.argtypes = (wintypes.POINT,)
        self.user32.WindowFromPoint.restype = wintypes.HWND
        self.width, self.height = self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)
        self.x, self.y, self.story = self.width - 30, self.height - 60, story
        self.names: dict[int, str] = {}                 # a window's handle → the button of ours it is a part of
        self.clicks: list[SimpleNamespace] = []         # pressed and let go on the same button
        self.last: SimpleNamespace | None = None        # … the last thing the hand did, if it was a click
        self.pressed_on, self.let_go = None, 0.0

    def under(self) -> str | None:
        return self.names.get(self.user32.WindowFromPoint(wintypes.POINT(self.x, self.y)) or 0)

    def to(self, point, jump: int = 30) -> None:
        x0, y0 = self.x, self.y
        steps = max(1, round(max(abs(point[0] - x0), abs(point[1] - y0)) / jump))
        for step in range(1, steps + 1):
            self.x, self.y = x0 + (point[0] - x0) * step // steps, y0 + (point[1] - y0) * step // steps
            self._send(MOVE | ABSOLUTE)
            time.sleep(0.008)

    def _send(self, what: int) -> None:
        self.user32.mouse_event(what, self.x * 65536 // self.width + 1, self.y * 65536 // self.height + 1, 0, 0)

    def press(self, at=None) -> None:
        """``at``: the mouse jumps there and is pressed in one event, as a pen and remote control programs do."""
        self.x, self.y = at or (self.x, self.y)
        self.pressed_on, self.last = self.under(), None
        self.story("hand", f"PRESS at {self.x},{self.y} on {self.pressed_on}{' in one jump' if at else ''}")
        self._send(MOVE | ABSOLUTE | DOWN if at else DOWN)

    def release(self) -> None:
        on, now = self.under(), time.monotonic()
        self.story("hand", f"RELEASE at {self.x},{self.y} on {on}")
        if on is not None and on == self.pressed_on:
            self.last = SimpleNamespace(on=on, at=now, answered=False, may_be_lost=now - self.let_go < BLINK)
            self.clicks.append(self.last)
        self.let_go = now
        self._send(UP)

    def click(self, held: float = 0.08, at=None) -> None:
        self.press(at)
        for shift in (1, -1):                           # a hand is never quite still
            time.sleep(held / 3)
            self.x += shift
            self._send(MOVE | ABSOLUTE)
        time.sleep(held / 3)
        self.release()


def main() -> int:
    from switcher import ctk as ours
    from switcher.config import Config
    from switcher.platform.win_savebar import (
        Parts,
        WindowsSaveDialogs,
        _rect,
        get_text,
        user32,
    )
    from switcher.savebar_ui import SaveBarPanel

    if LIBRARY:
        for name, method in ours.library.items():
            setattr(ours.Button, name, method)
    ctk = ours.ctk
    order = Path(os.path.realpath(tempfile.mkdtemp(prefix="order-"))) / "ACME 4 pl"
    for name in ("one", "two", "three"):
        (order / name).mkdir(parents=True)
    seed = next((int(a) for a in sys.argv[1:] if a.isdigit()), 0) or random.randrange(1, 10**6)
    rnd, began = random.Random(seed), time.monotonic()
    lines: list[str] = []

    def story(who: str, what: str) -> None:
        lines.append(f"{(time.monotonic() - began) * 1000:.0f} {who}: {what}")

    class Story(logging.Handler):
        def emit(self, record):
            story("log", record.getMessage())

    logging.getLogger("switcher").setLevel(logging.INFO)
    logging.getLogger("switcher").addHandler(Story())
    root = ctk.CTk()
    root.withdraw()
    config = Config()
    config.save_bar.enabled = config.save_bar.make_pdf_folder = True
    backend = SimpleNamespace(notify=lambda *a: story("notify", str(a)[:90]), save_bar_press=None, save_bar_keys={},
                              save_bar_dialog=0)
    system = WindowsSaveDialogs()
    panel = SaveBarPanel(root, SimpleNamespace(config=config, backend=backend, stop_event=threading.Event()), system)
    hand, jobs, done = Hand(story), queue.Queue(), threading.Event()
    handles: dict[str, int] = {}                        # a button's name → its handle
    wrong: list[str] = []
    counts = {"clicks": 0, "by itself": 0, "lost": 0, "jumps": 0}

    # -- Tk's side: what the buttons do, what Tk says ------------------------------------------------------------

    def know(button, name: str) -> None:
        handles[name] = button._canvas.winfo_id()
        hand.names.update({part.winfo_id(): name for part in (button._canvas, button._text_label)})

    def acts(name: str) -> None:
        click = next((c for c in hand.clicks if not c.answered and c.on == name and time.monotonic() - c.at < 3), None)
        story("BUTTON", f"{name} acts{'' if click else ' BY ITSELF'} (the mouse at {hand.x},{hand.y})")
        if click:
            click.answered = True
        else:
            counts["by itself"] += 1
            wrong.append(f"{name} acted by itself:\n" + "\n".join(lines[-40:]))

    started, hid, showed = panel._start, system.hide, system.show

    def watched_start(index: int, dialog: int) -> None:
        acts(f"button {index}")
        started(index, dialog)

    def watched_hide(hwnd):
        if hwnd == panel.hwnd and panel.position is not None:
            story("panel", f"hides (front {system.foreground():#x})")
        hid(hwnd)

    been_inside: set[int] = set()                       # the dialogs the panel has stood in

    def watched_show(hwnd, x, y):
        if hwnd == panel.hwnd:
            story("panel", f"shows at {x},{y} {panel.where}")
            if panel.where == "inside":
                been_inside.add(panel.dialog)
            elif panel.dialog in been_inside:           # there is room for it: the dialogs here are wide
                counts["jumps"] += 1
        showed(hwnd, x, y)

    panel._start, system.hide, system.show = watched_start, watched_hide, watched_show
    panel.start()
    for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        root.bind_all(sequence, lambda e: story("Tk", f"{'press' if int(e.type) == 4 else 'release'} "
                                                      f"{str(e.widget)[-28:]} at {e.x_root},{e.y_root}"), add="+")
    built = [None]

    def poll():
        if panel._built != built[0]:
            built[0] = panel._built
            for index, button in enumerate(panel.window.winfo_children()):
                know(button, f"button {index}")
        while not jobs.empty():
            job, answered = jobs.get()
            job()
            answered.set()
        if done.is_set():
            root.quit()
        else:
            root.after(20, poll)

    def in_tk(job, wait: bool = True) -> None:
        answered = threading.Event()
        jobs.put((job, answered))
        if wait:
            answered.wait(10)

    window: dict = {}

    def open_window(left: int, top: int) -> None:
        """A window like F9's."""
        close_window()
        made = window["top"] = ctk.CTkToplevel(root)
        made.title("Внести в CRM")
        made.geometry(f"320x150+{left}+{top}")
        made.attributes("-topmost", True)
        for name in (CRM, CLOSE):
            button = ctk.CTkButton(made, text=name, command=lambda name=name: acts(name))
            button.pack(pady=14)
            know(button, name)
        made.lift()
        made.focus_force()

    def close_window() -> None:
        with contextlib.suppress(Exception):
            window.pop("top").destroy()

    # -- the user ------------------------------------------------------------------------------------------------

    user32.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    user32.FindWindowExW.restype = user32.FindWindowW.restype = user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)

    def find_dialog() -> int:
        found = user32.FindWindowExW(None, None, "#32770", None)
        while found and not (user32.IsWindowVisible(found) and system.is_save_dialog(found)):
            found = user32.FindWindowExW(None, found, "#32770", None)
        return int(found or 0)

    def until(true, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while not true():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.03)
        return True

    def take_dialog(seconds: float) -> int:
        """The save dialog when it is there, put in its place."""
        seen: list[int] = []                      # (a second look found it half-built once, and gone)
        until(lambda: seen.append(find_dialog()) or seen[-1], seconds)
        found = seen[-1]
        if found:
            time.sleep(1.0)
            user32.SetWindowPos(found, None, 20, 20, 960, 560, 0x0004 | 0x0010)
            time.sleep(0.5)
        return found

    def user() -> None:
        dialog = take_dialog(25)
        if not dialog:
            say("FAIL", "no save dialog opened")
            wrong.append("no dialog")
            return

        # places

        def title():
            left, top, _right, _bottom = _rect(dialog)
            return left + rnd.randint(200, 500), top + 12

        gaps: list[str] = []

        def control(what: str) -> tuple[int, tuple[int, int, int, int]]:
            """A window of the dialog (a name in Parts) and where it is.  While the dialog opens a folder there may be
            none for a moment."""
            began, looks = time.monotonic(), 0
            while True:
                found = getattr(Parts(dialog), what) or 0
                place = _rect(found)
                if place[2] > place[0]:
                    break
                looks += 1
                if time.monotonic() - began > 2:
                    raise RuntimeError(f"no {what} for 2 s, the dialog is {'there' if user32.IsWindow(dialog) else 'gone'}")
                time.sleep(0.02)
            if looks:
                gaps.append(f"{what} {(time.monotonic() - began) * 1000:.0f} ms")
            return found, place

        def in_list():
            _left, _top, right, bottom = control("items")[1]
            return right - rnd.randint(30, 120), bottom - rnd.randint(15, 60)

        def in_name():
            left, top, right, bottom = control("file_edit")[1]
            return rnd.randint((left + right) // 2, right - 40), (top + bottom) // 2

        def on(name: str):
            left, top, right, bottom = _rect(handles[name])
            return rnd.randint(left + 8, right - 8), rnd.randint(top + 4, bottom - 5)

        def some() -> str:
            return f"button {rnd.randrange(len(panel.buttons))}"

        def last() -> str:
            return f"button {len(panel.buttons) - 1}"

        def beside_panel():
            _left, top, right, _bottom = _rect(handles[last()])
            return right + rnd.randint(15, 60), top + 10

        def window_parts():
            """The window's title and its cross."""
            left, top, right, _bottom = _rect(user32.GetAncestor(handles[CRM], GA_ROOT))
            return (left + 150, top + 15), (right - 30, top + 15)

        # deeds

        def working() -> bool:
            return any(thread.name == "switcher-save-bar" for thread in threading.enumerate())

        def front() -> None:
            """The save dialog is in front, in the order's folder, the panel on it and done with its work."""
            until(lambda: not working(), 8)
            if system.foreground() != dialog:
                hand.to(title(), 60)
                hand.click()
            if (system.folder(dialog) or ("",))[0] != str(order):
                system.go_into(dialog, str(order))
            until(lambda: panel.position is not None, 3)

        def pass_over(name: str | None = None, jump: int = 30) -> None:
            hand.to(on(name or some()), jump)

        def aim(name: str, jump: int = 30) -> None:
            """Over the button for certain: the panel moves with the dialog."""
            for _ in range(8):
                hand.to(on(name), jump)
                time.sleep(rnd.uniform(0.05, 0.15))
                if hand.under() == name:
                    return
                time.sleep(0.2)

        def click_in_list(held: float = HOLD) -> None:
            hand.to(in_list(), 90)
            hand.click(held)

        def click_in_name() -> None:
            hand.to(in_name(), 120)
            hand.click(0.05)

        def drag(start, held: float = HOLD) -> None:
            hand.to(start, 90)
            hand.press()
            time.sleep(0.05)
            hand.to((start[0] + rnd.randint(-15, 25), start[1] + rnd.randint(-6, 14)), 6)
            time.sleep(held)
            hand.release()

        def slide_on() -> None:
            hand.to(beside_panel())
            hand.press()
            time.sleep(0.05)
            hand.to(on(last()), 15)
            time.sleep(0.05)
            hand.release()

        def slide_off(back: bool = False) -> None:
            name = some()
            aim(name)
            hand.press()
            time.sleep(0.05)
            hand.to(in_list(), 40)
            if back:
                hand.to(on(name), 40)
                time.sleep(0.05)
            hand.release()

        def edge_to_caption(name: str) -> None:
            left, top, right, bottom = _rect(handles[name])
            hand.to((left + 2, (top + bottom) // 2))
            hand.press()
            time.sleep(0.05)
            hand.to(((left + right) // 2, (top + bottom) // 2), 8)
            time.sleep(0.05)
            hand.release()

        def another_window() -> None:
            hand.to((800, 650), 60)
            hand.click()
            time.sleep(rnd.uniform(0.1, 0.6))
            front()

        def leave_in_a_hurry() -> None:
            """Another program comes to the front while a button is pressed."""
            hand.to(on(some()))
            hand.press()
            user32.SetForegroundWindow(user32.FindWindowW(None, "Another program"))
            time.sleep(rnd.uniform(0.1, 0.25))
            hand.release()
            if hand.last:
                hand.last.may_be_lost = True            # the panel may have been hidden meanwhile
            time.sleep(0.5)
            front()

        def click(name: str, held: float = 0.08) -> None:
            aim(name)
            hand.click(held)

        def click_while_tk_is_busy(name: str) -> None:
            in_tk(lambda: time.sleep(0.8), wait=False)
            time.sleep(0.1)
            hand.to(on(name), 40)
            time.sleep(0.05)
            hand.click()

        def our_window() -> None:
            """Opens, is dragged by its title, passed over, maybe clicked, and closed."""
            in_tk(lambda: open_window(600, 380))
            time.sleep(0.6)
            pass_over(CRM)
            drag(window_parts()[0], rnd.choice([0.05, HOLD]))
            time.sleep(rnd.choice([0.05, 0.4]))
            pass_over(CRM, rnd.choice([10, 30, 60]))
            if rnd.random() < .5:
                hand.click(rnd.uniform(0.03, 0.16))
                time.sleep(0.2)
            pass_over(CLOSE)
            hand.to(window_parts()[1], 60)
            hand.click(rnd.choice([0.05, HOLD]))
            time.sleep(0.3)
            in_tk(close_window)
            front()

        # what comes of it

        before = [0]

        def saved(what: str) -> bool:
            """Has the dialog closed?  Nobody here presses «Сохранить» or «Отмена»: then the panel did."""
            nonlocal dialog
            if user32.IsWindow(dialog):
                return False
            time.sleep(0.4)
            answer = (order.parent / ANSWERS).read_text(encoding="utf-8").splitlines()[-1]
            wrong.append(f"{what}: the dialog closed by itself, {answer}:\n" + "\n".join(lines[-45:]))
            dialog = take_dialog(8)
            return True

        def nothing(what: str) -> None:
            """No button may have acted since the last such call."""
            time.sleep(0.5)
            itself, before[0] = counts["by itself"] - before[0], counts["by itself"]
            pdf = not counts["clicks"] and (order / "PDF").exists()          # later it is made by a click
            results.append(f"{what}: {f'{itself} BY ITSELF' if itself else 'nothing'}{', PDF made' if pdf else ''}")
            if pdf:
                if not itself:
                    wrong.append(f"{what}: the folder PDF is there")
                system.go_into(dialog, str(order))
                with contextlib.suppress(OSError):
                    (order / "PDF").rmdir()

        def acts_on(what: str, deed) -> None:
            """The deed is a click on a button, and the button must act.  (Once more if not: the panel may have moved.)"""
            for _ in range(2):
                deed()
                good = hand.last is not None and until(lambda: hand.last.answered, 2)
                if good:
                    break
                story("hand", f"{what}: LOST")
                counts["lost"] += 1
                time.sleep(1)
            results.append(f"{what}: {'acts' if good else 'LOST'}")
            if not good:
                wrong.append(f"{what}: the button did not act:\n" + "\n".join(lines[-40:]))
            time.sleep(0.3)

        def report(part: str) -> None:
            say("ok", f"{part} (seed {seed}): " + "; ".join(results))
            results.clear()

        results: list[str] = []
        hand.to(title())
        hand.click()                                    # to the front
        if not until(lambda: panel.position is not None and "button 0" in handles, 20):
            say("FAIL", f"no panel: dialog {dialog:#x}, front {system.foreground():#x}")
            wrong.append("no panel")
            return
        say("ok", f"dialog {_rect(dialog)}, panel {panel.position} {panel.size} {panel.where}, screen "
                  f"{hand.width}x{hand.height}")

        # nothing is clicked, nothing may happen
        for _ in range(3):
            pass_over()
        nothing("the mouse over the panel")
        for _ in range(3):
            pass_over()
            click_in_list()
            time.sleep(0.2)
            pass_over()
        nothing("a click in the list, over the panel")
        for _ in range(2):
            pass_over()
            drag(title())
            time.sleep(0.6)
            pass_over()
        nothing("the dialog dragged, over the panel")
        for _ in range(2):
            slide_on()
            time.sleep(0.2)
        nothing("pressed beside the panel, let go on it")
        for _ in range(2):
            slide_off()
            time.sleep(0.1)
            pass_over()
        nothing("pressed on it, let go in the list")
        report("the panel left alone")

        # a click is a click
        def after_the_list(deed):
            return lambda: (front(), click_in_list(0.05), time.sleep(0.4), deed())

        for index in range(len(panel.buttons)):
            acts_on(f"button {index}", lambda index=index: (front(), click(f"button {index}")))
        acts_on("slid off and back", lambda: (front(), slide_off(back=True)))
        acts_on("pressed on the edge, let go on the caption", lambda: (front(), edge_to_caption("button 1")))
        acts_on("Tk busy meanwhile", after_the_list(lambda: click_while_tk_is_busy("button 1")))
        acts_on("a quick one right after the list", lambda: (front(), click_in_list(), click("button 0", 0.03)))
        for name in ("button 1", "button 2"):
            acts_on("a tap: the mouse jumps there pressed", after_the_list(lambda name=name: hand.click(at=on(name))))
        report("clicks on the panel")
        counts["clicks"], before[0] = len(hand.clicks), counts["by itself"]

        # the panel opens "PDF" while the user clicks elsewhere in the dialog: the file must not be saved meanwhile
        for where, place in (("the file name", in_name), ("the list", in_list)):
            opened = []
            for wait in (0, 0.03, 0.06, 0.1, 0.2):
                front()
                name, spot = get_text(control("file_edit")[0]), place()       # (the user sees where it is beforehand)
                aim("button 0")
                hand.click(0.05)
                time.sleep(wait)
                hand.click(0.05, at=spot)
                until(lambda: not working(), 8)
                if not saved(f"a click in {where} {wait * 1000:.0f} ms after the panel's button"):
                    opened.append((system.folder(dialog) or ("",))[0] == str(order / "PDF"))
                    now = get_text(control("file_edit")[0])
                    if now != name:
                        wrong.append(f"the file name changed: {name!r}, now {now!r}")
            results.append(f"a click in {where} right after the button: nothing saved {len(opened)} of 5, "
                           f"PDF open {sum(opened)}")
        report("the user in a hurry")

        # a window like F9's
        front()
        in_tk(lambda: open_window(250, 380))
        time.sleep(0.8)
        for _ in range(2):
            pass_over(CRM)
            drag(window_parts()[0])
            time.sleep(0.2)
            pass_over(CRM)
            pass_over(CLOSE)
        nothing("the window dragged, over its buttons")
        for jump, how in ((30, ""), (500, " in one bound")):         # else the window's margin is what Tk tells «released»
            for _ in range(2):
                pass_over(CRM)
                click_in_list()
                time.sleep(0.2)
                pass_over(CRM, jump)
            nothing(f"a click in another program, over its buttons{how}")
        acts_on(CRM, lambda: click(CRM))
        for moves in (True, False):                     # closed by its cross; the next opens with a button under the mouse
            (left, top, *_), (x, y, *_) = _rect(user32.GetAncestor(handles[CRM], GA_ROOT)), _rect(handles[CRM])
            pass_over(CLOSE)
            hand.to(window_parts()[1], 90)
            hand.click(HOLD)
            time.sleep(0.4)
            in_tk(lambda dx=x - left + 40, dy=y - top + 12: open_window(hand.x - dx, hand.y - dy))
            time.sleep(0.8)
            if hand.under() != CRM:
                say("ok", f"the window opened beside the mouse: {hand.x},{hand.y}, the button at {_rect(handles[CRM])}")
            if moves:
                hand.to((hand.x + 5, hand.y + 3), 1)
                nothing("the next window opens under the mouse")
            else:
                acts_on("a click without a move on a window that has just opened", hand.click)
        in_tk(close_window)
        report("a window of ours")

        # everything at random
        front()
        hand.clicks.clear()
        deeds = [(lambda: pass_over(jump=rnd.choice([8, 20, 45, 90])), 30), (lambda: click(some(), rnd.uniform(.03, .16)), 16),
                 (lambda: click_in_list(rnd.uniform(0.05, HOLD)), 22), (lambda: drag(title(), rnd.uniform(0.02, HOLD)), 10),
                 (slide_on, 5), (slide_off, 5), (lambda: slide_off(back=True), 3), (another_window, 5),
                 (leave_in_a_hurry, 4), (our_window, 6), (click_in_name, 14)]
        end, count, clicks, lost, closed = time.monotonic() + SECONDS, 0, 0, 0, 0
        while time.monotonic() < end and len(wrong) < 4 and dialog:
            if saved("at random"):
                closed += 1
                continue
            count += 1
            rnd.choices([deed for deed, _ in deeds], [weight for _, weight in deeds])[0]()
            time.sleep(rnd.choice([0, 0.03, 0.1, 0.4]))
            old = [c for c in hand.clicks if c.answered or time.monotonic() - c.at > 1.5]
            for one in old:
                hand.clicks.remove(one)
                clicks += 1
                if not one.answered and not one.may_be_lost:
                    lost += 1
                    story("hand", f"the click on {one.on} was LOST")
                    say("ok", "a click no button answered:\n" + "\n".join(lines[-25:]))
            if panel.position is None or rnd.random() < .3:
                time.sleep(0.4)
                front()
        results.append(f"{count} deeds, {clicks} clicks, {lost} lost, {counts['by itself'] - before[0]} by itself, "
                       f"{closed} dialogs closed, the panel jumped out of the dialog {counts['jumps']} times")
        counts["clicks"] += clicks
        counts["lost"] += lost
        if lost > 1 + clicks // 5:
            wrong.append(f"{lost} of {clicks} clicks were lost")
        if gaps:
            results.append(f"parts of the dialog missing for a moment: {gaps}")
        report("at random")

    def hand_thread():
        try:
            user()
        finally:
            done.set()

    def broken(what):
        wrong.append("check")
        say("FAIL", f"the check itself: {what.exc_type.__name__}: {what.exc_value} (line {what.exc_traceback.tb_lineno})")
        done.set()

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
    say("ok" if counts["by itself"] or not LIBRARY else "FAIL", f"all: {counts}")
    if LIBRARY:
        return 0 if counts["by itself"] else 1
    for what in wrong[:4]:
        say("FAIL", what)
    return 1 if wrong else 0


if __name__ == "__main__":
    if "--save-dialog" in sys.argv:
        save_dialog(sys.argv[-1])
    elif "--another-program" in sys.argv:
        another_program()
    else:
        faulthandler.dump_traceback_later(180 + SECONDS, exit=True)
        sys.exit(main())
