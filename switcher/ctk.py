"""CustomTkinter with buttons that answer a click on them and nothing else.

CustomTkinter 6 runs a button's command on <ButtonRelease-1> and never asks where the mouse was pressed.  On
Windows such an event need not be a release at all: Tk makes presses and releases up by comparing the mouse button
now with what it saw last, and it sees only what happens over its own windows and a quarter of a second after the
mouse has left them (tkWinPointer.c).  The mouse leaves the «Сохранить как» panel, a click in the list of files
begins at that moment: Tk remembers «pressed», never sees the end of it, and says «released» to the next button of
ours the mouse comes over.  So the panel made a folder "PDF" by itself (the user, 25.12.2026: «даже если нечего не
нажимаешь а просто проводишь мышкой»), and any button could go the same way, «Исправить в CRM» too.

What Tk says is not enough to tell a click: the mouse sliding over with its button held looks the same as a tap of
a pen.  So Windows is asked: ``mouse`` hears the messages of Tk's own thread, which name the window each real press
goes to, and a button acts only while the message that ends a press on it is being handled.

Every module takes CustomTkinter from here (``from .ctk import ctk``), so that no button is made without this.
tools/windows_mouse_check.py tries it on CI with a real mouse.
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import sys
from ctypes import wintypes

import customtkinter as ctk

log = logging.getLogger(__name__)

WH_MOUSE, HC_ACTION = 7, 0
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0200, 0x0201, 0x0202, 0x0203

Button = ctk.CTkButton
library = {"_draw": Button._draw, "_on_release": Button._on_release}


class Mouse:
    """The left mouse button over our windows, as Windows tells it to Tk's thread."""

    def __init__(self):
        self.listens = sys.platform != "win32"       # elsewhere the events are real ones: nothing to listen to
        self.hears = False
        self.pressed = 0                             # the window it was pressed on, until it is let go
        self.clicked = 0                             # … and then, while the message that let it go is being handled

    def heard(self, message: int, window: int, captured: bool) -> None:
        """A mouse message for one of our windows, just before Tk gets it.  ``captured``: Tk holds the mouse, as it
        does from a press to its end."""
        self.clicked = 0
        if message in (WM_LBUTTONDOWN, WM_LBUTTONDBLCLK):
            self.pressed = window
        elif message == WM_LBUTTONUP:
            self.pressed, self.clicked = 0, self.pressed
        elif not captured:
            self.pressed = 0                         # that press has ended, and not on a window of ours

    def click_ends_on(self, windows: list[int]) -> bool:
        clicked, self.clicked = self.clicked, 0
        return not self.hears or clicked in windows

    def listen(self) -> None:
        """Called on Tk's thread, which the hook belongs to."""
        self.listens = True
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        procedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, procedure, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = user32.GetCapture.restype = wintypes.HANDLE
        user32.CallNextHookEx.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = (wintypes.HANDLE,)

        class Info(ctypes.Structure):                # MOUSEHOOKSTRUCT
            _fields_ = (("at", wintypes.POINT), ("window", wintypes.HWND), ("part", wintypes.UINT),
                        ("extra", ctypes.c_size_t))

        def hook(code, message, info):
            if code == HC_ACTION:
                self.heard(message, ctypes.cast(info, ctypes.POINTER(Info)).contents.window or 0,
                           bool(user32.GetCapture()))
            return user32.CallNextHookEx(None, code, message, info)

        self._hook = procedure(hook)                 # kept: Windows calls it as long as the thread lives
        handle = user32.SetWindowsHookExW(WH_MOUSE, self._hook, None, ctypes.WinDLL("kernel32").GetCurrentThreadId())
        if handle:
            self.hears = True
            atexit.register(user32.UnhookWindowsHookEx, handle)
        else:
            log.error("no mouse hook (error %d): buttons go by what Tk says", ctypes.get_last_error())


mouse = Mouse()


def _draw(self, *args, **kwargs) -> None:
    if not mouse.listens:
        mouse.listen()
    library["_draw"](self, *args, **kwargs)


def _on_release(self, event=None) -> None:
    parts = [part for part in (self._canvas, self._text_label, self._image_label) if part is not None]
    if not mouse.click_ends_on([part.winfo_id() for part in parts]):
        return
    if not self._mouse_inside and not self._click_animation_running and event is not None:
        # pressed on the button's edge and let go on its caption: to the library the mouse has left the button
        self._mouse_inside = self.winfo_containing(event.x_root, event.y_root) in parts
    library["_on_release"](self, event)


Button._draw, Button._on_release = _draw, _on_release
