"""CustomTkinter with buttons that answer a click on them and nothing else.

CustomTkinter 6 runs a button's command on <ButtonRelease-1> and never asks where the mouse was pressed.  On
Windows such an event need not be a release at all: Tk makes presses and releases up by comparing the mouse button
now with what it saw last, and it sees only what happens over its own windows and a quarter of a second after the
mouse has left them (tkWinPointer.c).  The mouse leaves the «Сохранить как» panel, a click in the list of files
begins at that moment: Tk remembers «pressed», never sees the end of it, and says «released» to the next button of
ours the mouse comes over.  So the panel made a folder "PDF" by itself (the user, 25.12.2026: «даже если нечего не
нажимаешь а просто проводишь мышкой»), and any button could go the same way, «Исправить в CRM» too.

Here a button acts when the mouse was pressed on it and let go on it.  If the mouse comes over it with its button
held, it was pressed elsewhere, and the press Tk then reports is made up; if the mouse comes back with its button
up, the press before is over: it was let go where Tk did not see.

Every module takes CustomTkinter from here (``from .ctk import ctk``), so that no button is made without this.
tools/windows_mouse_check.py tries it on CI with a real mouse.
"""

from __future__ import annotations

import ctypes
import sys
import time
from types import SimpleNamespace

import customtkinter as ctk

HELD_FOR = 4.0        # seconds; a release later than that after the press is one Tk made up: it missed the real one
VK_LBUTTON, BUTTON1 = 0x01, 0x100

Button = ctk.CTkButton
library = SimpleNamespace(_draw=Button._draw, _on_enter=Button._on_enter, _on_release=Button._on_release)
_user32 = ctypes.WinDLL("user32") if sys.platform == "win32" else None


def _held(event) -> bool:
    """Is the mouse button down, as of the Windows message Tk is at?  (The event says only what Tk saw last.)"""
    if _user32 is not None:
        return bool(_user32.GetKeyState(VK_LBUTTON) & 0x8000)
    return bool(event.state & BUTTON1)


def _parts(button: Button) -> list:
    """The windows a button is made of; the caption and the picture come and go with configure()."""
    return [part for part in (button._canvas, button._text_label, button._image_label) if part is not None]


def forget_press(button: Button) -> None:
    """The button went out of sight: whatever is «released» on it next was not pressed on it."""
    button.switcher_pressed, button.switcher_came_held = None, False


def _draw(self, *args, **kwargs) -> None:
    library._draw(self, *args, **kwargs)
    for part in _parts(self):
        if not hasattr(part, "switcher_presses"):
            part.switcher_presses = True
            part.bind("<ButtonPress-1>", lambda _event: _on_press(self), add="+")


def _on_enter(self, event=None) -> None:
    if event is not None:                                # None: the library itself, after the blink of a click
        held = _held(event)
        if not held:
            self.switcher_pressed = None
        self.switcher_came_held = held and self.switcher_pressed is None
    library._on_enter(self, event)


def _on_press(button: Button) -> None:
    if button.switcher_came_held:
        button.switcher_came_held = False
    else:
        button.switcher_pressed = time.monotonic()


def _on_release(self, event=None) -> None:
    pressed = self.switcher_pressed
    forget_press(self)
    if pressed is None or time.monotonic() - pressed > HELD_FOR:
        return
    if not self._mouse_inside and not self._click_animation_running and event is not None:
        # pressed on the button's edge and let go on its caption: to the library the mouse has left the button
        self._mouse_inside = self.winfo_containing(event.x_root, event.y_root) in _parts(self)
    library._on_release(self, event)


Button.switcher_pressed, Button.switcher_came_held = None, False
Button._draw, Button._on_enter, Button._on_release = _draw, _on_enter, _on_release
