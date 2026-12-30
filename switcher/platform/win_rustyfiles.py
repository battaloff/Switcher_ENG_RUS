"""RustyFiles on Windows: is a window its own, and what is selected there (see ``switcher/rustyfiles.py``)."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import time
from ctypes import wintypes

from .. import rustyfiles
from .win_explorer import class_name

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD))
kernel32.GetCurrentProcessId.restype = wintypes.DWORD
kernel32.ProcessIdToSessionId.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
kernel32.WaitNamedPipeW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD)
kernel32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.HANDLE)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.PeekNamedPipe.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                   ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD))
kernel32.ReadFile.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                              ctypes.c_void_p)
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

GENERIC_READ, OPEN_EXISTING, QUERY_LIMITED = 0x80000000, 3, 0x1000
INVALID_HANDLE = ctypes.c_void_p(-1).value
NO_PIPE_FOR = 0.4        # seconds; between two answers there is no pipe for a moment
ANSWERS_IN = 4.0         # RustyFiles itself gives its window 2 s
VK_CONTROL, VK_SPACE, KEYUP = 0x11, 0x20, 0x0002
MODIFIERS = (0x10, VK_CONTROL, 0x12, 0x5B, 0x5C)         # Shift, Ctrl, Alt, both Win keys


def program_of(hwnd: int) -> str:
    """The .exe a window belongs to."""
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process))
    handle = kernel32.OpenProcess(QUERY_LIMITED, False, process.value)
    if not handle:
        return ""
    try:
        path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return path.value if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(handle)


def is_rustyfiles(hwnd: int) -> bool:
    return bool(hwnd) and class_name(hwnd) in rustyfiles.WINDOW_CLASSES \
        and os.path.basename(program_of(hwnd)).lower() == f"{rustyfiles.NAME}.exe"


def show_the_switch(program: str) -> None:
    """Its settings, on the switch that lets Switcher see what is selected."""
    subprocess.Popen([program, rustyfiles.SHOW_THE_SWITCH], close_fds=True)


def pipe_name() -> str:
    session = wintypes.DWORD()
    kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(session))
    return rf"\\.\pipe\rustyfiles-state-{os.environ.get('USERNAME', '').lower()}-{session.value}"


def ask() -> str | None:
    """RustyFiles' answer; "" — it has no such pipe (its switch is off), None — it does not answer."""
    name, start = pipe_name(), time.monotonic()
    while True:
        kernel32.WaitNamedPipeW(name, 1000)
        pipe = kernel32.CreateFileW(name, GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
        if pipe != INVALID_HANDLE:
            break
        error, waited = ctypes.get_last_error(), time.monotonic() - start
        if waited > NO_PIPE_FOR:
            log.info("RustyFiles: no answer (error %d)", error)
            return "" if error == 2 else None                  # ERROR_FILE_NOT_FOUND
        time.sleep(0.02)
    try:
        answer, chunk = bytearray(), ctypes.create_string_buffer(1 << 16)
        ready, got = wintypes.DWORD(), wintypes.DWORD()
        while kernel32.PeekNamedPipe(pipe, None, 0, None, ctypes.byref(ready), None):     # until it closes its end
            if ready.value:
                if not kernel32.ReadFile(pipe, chunk, len(chunk), ctypes.byref(got), None) or not got.value:
                    break
                answer += chunk.raw[:got.value]
            elif time.monotonic() - start > ANSWERS_IN:
                log.warning("RustyFiles does not answer")
                return None
            else:
                time.sleep(0.005)
        return answer.decode("utf-8", "replace")
    finally:
        kernel32.CloseHandle(pipe)


def select_again(hwnd: int, path: str) -> bool:
    """RustyFiles drops the selection of a folder another program has renamed, and leaves its cursor on that row.  The
    folder, ``path`` now, gets it back, so that the next key works at once.  Nothing is pressed when the cursor is on
    another row by then, the window is not in front, or the user is pressing Ctrl, Shift, Alt or Win themselves."""
    from .windows import WindowsBackend

    pressed = False
    for _ in range(30):
        time.sleep(0.05)                                       # it sees the new name a moment later
        try:
            answer = ask() or "{}"
            chosen = rustyfiles.selected(answer, hwnd)
            if chosen == [path]:
                return True
            if not pressed and chosen == [] and rustyfiles.cursor(answer, hwnd) == path \
                    and int(user32.GetForegroundWindow() or 0) == hwnd \
                    and not any(user32.GetAsyncKeyState(key) & 0x8000 for key in MODIFIERS):
                WindowsBackend._send([(VK_CONTROL, 0, 0), (VK_SPACE, 0, 0), (VK_SPACE, 0, KEYUP), (VK_CONTROL, 0, KEYUP)])
                pressed = True
        except (rustyfiles.SwitchedOff, ValueError):
            return False
    return False


def selected(hwnd: int) -> list[str] | None:
    """Paths selected in the RustyFiles window ``hwnd``; None if it does not say.  SwitchedOff: it may not."""
    answer = ask()
    if answer is None:
        return None
    try:
        if not answer:
            raise rustyfiles.SwitchedOff
        paths = rustyfiles.selected(answer, hwnd)
    except rustyfiles.SwitchedOff:
        raise rustyfiles.SwitchedOff(program_of(hwnd)) from None
    except ValueError:
        log.warning("RustyFiles answered something else: %.200s", answer)
        return None
    if paths is None:
        log.info("RustyFiles does not say what is selected in the window %#x: %.300s", hwnd, answer)
    return paths
