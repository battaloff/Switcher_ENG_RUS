"""Windows: layouts via WinAPI (GetKeyboardLayout / WM_INPUTLANGCHANGEREQUEST)."""

from __future__ import annotations

import ctypes
import logging
import os
import threading
import time
from collections.abc import Callable, Sequence
from ctypes import wintypes

from ..layouts import EN, RU, Stroke
from ..savebar_early import EarlyKeys, Key
from .base import BaseBackend, numpad_key
from .win_clipboard import Selection, System

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HKL = ctypes.c_void_p
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetKeyboardLayout.argtypes = (wintypes.DWORD,)
user32.GetKeyboardLayout.restype = HKL
class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


user32.GetLastInputInfo.argtypes = (ctypes.POINTER(LASTINPUTINFO),)
user32.GetLastInputInfo.restype = wintypes.BOOL
kernel32.GetTickCount.restype = wintypes.DWORD
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
_MODIFIER_VKS = (("shift", 0x10), ("ctrl", 0x11), ("alt", 0x12), ("cmd", 0x5B), ("cmd", 0x5C))
user32.GetKeyboardLayoutList.argtypes = (ctypes.c_int, ctypes.POINTER(HKL))
user32.GetKeyboardLayoutList.restype = ctypes.c_int
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostMessageW.restype = wintypes.BOOL
user32.GetKeyState.argtypes = (ctypes.c_int,)
user32.GetKeyState.restype = ctypes.c_short
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD))
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
advapi32.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.GetTokenInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD))
advapi32.GetTokenInformation.restype = wintypes.BOOL


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT),
    ]


user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
user32.GetGUIThreadInfo.restype = wintypes.BOOL

WM_INPUTLANGCHANGEREQUEST = 0x0050
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY, TOKEN_ELEVATION = 0x0008, 20
ERROR_ACCESS_DENIED = 5
VK_CAPITAL = 0x14
VK_BACK, VK_TAB, VK_RETURN = 0x08, 0x09, 0x0D
VK_SHIFT, VK_LEFT = 0x10, 0x25
VK_MASK = 0xE8  # unassigned: a key no program reacts to
_SHORTCUT_VK = {"ctrl": 0x11, "c": 0x43, "v": 0x56}  # Switcher's own Ctrl+C / Ctrl+V: VK_CONTROL, VK_C, VK_V
# Tag in dwExtraInfo of every key we send.  The hook drops exactly these, so keys
# the user (or an automated check) types while we are typing are never lost.
OWN_INPUT = 0x53574348  # "SWCH"
# AutoHotkey tags the keys it sends too (KEY_IGNORE and its SendLevel variants): its hotstrings and
# hotkeys typing text, not the user.  Such keys are not the user's word, and they must not count
# towards trusting injected input (TRUST_INJECTED_AFTER) either.
AHK_INPUT = range(0xFFC3D44F - 2 - 100, 0xFFC3D44F + 1)
WM_KEYDOWN, WM_SYSKEYDOWN, LLKHF_EXTENDED = 0x0100, 0x0104, 0x01
_MODIFIER_VK_CODES = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
_PRIMARY_LANG = {0x09: EN, 0x19: RU}
# Windows' own tools that always run as administrator: nobody types text there, so no warning
_SYSTEM_TOOLS = {"taskmgr", "mmc", "regedit", "consent", "logonui", "useraccountcontrolsettings"}

_VK = {0x30 + i: str(i) for i in range(10)}
_VK.update({0x41 + i: chr(ord("a") + i) for i in range(26)})
_VK.update({
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`",
    0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
})
_VK_OF = {code: vk for vk, code in _VK.items()} | {" ": 0x20}


def _lang_of(hkl: int | None) -> str | None:
    if not hkl:
        return None
    return _PRIMARY_LANG.get(hkl & 0x3FF)


def _token_elevated(process) -> bool | None:
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return True if ctypes.get_last_error() == ERROR_ACCESS_DENIED else None
    try:
        elevated, size = wintypes.DWORD(), wintypes.DWORD()
        if not advapi32.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(elevated),
                                            ctypes.sizeof(elevated), ctypes.byref(size)):
            return None
        return bool(elevated.value)
    finally:
        kernel32.CloseHandle(token)


def process_elevated(pid: int | None = None) -> bool | None:
    """Whether a process (this one by default) runs as administrator; None when that cannot be told.

    Windows keeps a program that is not elevated out of an elevated one: its keyboard hook gets no
    keys typed there, and the keys it sends are dropped.
    """
    if pid is None:
        return _token_elevated(kernel32.GetCurrentProcess())
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        return _token_elevated(handle)
    finally:
        kernel32.CloseHandle(handle)


class WindowsBackend(BaseBackend):
    VK_CODES = _VK

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._hkls: dict[str, int] = {}
        self._app_cache: tuple[int, float, str] = (0, 0.0, "")
        self._pending_layout: tuple[str | None, float] = (None, 0.0)
        self._watchdog = None
        self._watchdog_retry_at = 0.0
        self._away = False
        self._foreign = False  # the last key went by was typed by AutoHotkey
        self._save_dialogs = None
        try:
            self._self_elevated = process_elevated()
        except Exception:
            log.exception("could not tell whether Switcher runs as administrator")
            self._self_elevated = None
        self._elevated_pids: dict[int, bool] = {}
        self.elevated_apps: list[str] = []  # programs Windows keeps Switcher out of
        # the «Сохранить как» panel (savebar_ui.py): its hotkeys work only in the dialog it is on,
        # and the dialog never gets them (Ctrl+Shift+1 would change its view)
        self.save_bar_dialog = 0
        self.save_bar_keys: dict[tuple[frozenset, int], int] = {}
        self.save_bar_press = None
        self._save_bar_held: set[int] = set()
        self.save_bar_early: EarlyKeys | None = None  # Ctrl+V and Enter wait while one of its buttons is at work
        # «Внести в CRM» (ctp_ui.py): F9 / Shift+F9 work only in a window of Explorer (like the shop's F8) or of
        # RustyFiles; anywhere else the key is the program's own
        self.explorer_keys: dict[tuple[frozenset, int], str] = {}   # (modifiers, key code) → action
        self.explorer_press = None                                  # called with (action, that window)
        self._explorer_held: set[int] = set()
        self._selection = Selection(lambda key: self._shortcut(("ctrl", key)), self.type_text, System(self._process_name))
        self._refresh_layouts()

    def _refresh_layouts(self) -> None:
        count = user32.GetKeyboardLayoutList(0, None)
        buf = (HKL * max(count, 1))()
        count = user32.GetKeyboardLayoutList(count, buf)
        found: dict[str, int] = {}
        for hkl in buf[:count]:
            lang = _lang_of(hkl)
            if lang and lang not in found:
                found[lang] = hkl
        self._hkls = found

    def _foreground_thread(self) -> tuple[int, int]:
        hwnd = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return tid, pid.value

    def current_layout(self) -> str | None:
        tid, _ = self._foreground_thread()
        actual = _lang_of(user32.GetKeyboardLayout(tid))
        pending, since = self._pending_layout
        if pending and actual != pending and time.monotonic() - since < 0.5:
            # we asked for a switch a moment ago; keys typed now reach the window after it applies
            return pending
        self._pending_layout = (None, 0.0)
        return actual

    def set_layout(self, lang: str) -> bool:
        if lang not in self._hkls:
            self._refresh_layouts()
        hkl = self._hkls.get(lang)
        if not hkl:
            self.notify(f"Раскладка {lang.upper()} не установлена в Windows")
            return False
        hwnd = user32.GetForegroundWindow()
        tid, _ = self._foreground_thread()
        info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        if user32.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.hwndFocus:
            hwnd = info.hwndFocus
        posted = bool(user32.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 0, ctypes.c_ssize_t(hkl).value))
        if posted:
            self._pending_layout = (lang, time.monotonic())
        else:
            log.warning("could not ask %s to switch to %s (error %d)", self.active_app() or "?", lang,
                        ctypes.get_last_error())
        return posted

    def active_app(self) -> str:
        _, pid = self._foreground_thread()
        cached_pid, stamp, name = self._app_cache
        now = time.monotonic()
        if pid == cached_pid and now - stamp < 2.0:
            return name
        name = self._process_name(pid)
        self._app_cache = (pid, now, name)
        return name

    @staticmethod
    def _process_name(pid: int) -> str:
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.splitext(os.path.basename(buf.value))[0]
            return ""
        finally:
            kernel32.CloseHandle(handle)

    def _out_of_reach(self, pid: int) -> bool:
        """Whether Windows keeps Switcher out of this process (it runs as administrator, Switcher does not).

        Told once per process; the first time also in the log and, once per program, to the user.
        """
        if not pid or pid == os.getpid() or self._self_elevated:
            return False
        known = self._elevated_pids.get(pid)
        if known is not None:
            return known
        if len(self._elevated_pids) > 1000:  # process ids get reused
            self._elevated_pids.clear()
        elevated = self._elevated_pids[pid] = bool(process_elevated(pid))
        if not elevated:
            return False
        name = self._process_name(pid) or "программа"
        log.warning("%s runs as administrator: Windows lets Switcher neither see nor type keys there", name)
        if name not in self.elevated_apps and name.lower() not in _SYSTEM_TOOLS:
            self.elevated_apps.append(name)
            self.notify(f"{name} запущена от имени администратора — Windows не даёт Switcher в ней "
                        "исправлять и дописывать. Запустите её обычным образом (или Switcher — тоже от "
                        "имени администратора).")
        return True

    @staticmethod
    def _window_pid(hwnd) -> int:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _foreground_changed(self, hwnd: int) -> None:
        self._out_of_reach(self._window_pid(hwnd))

    def _keys_go_elsewhere(self) -> bool:
        """The hook misses keys because they go to a program Windows keeps it out of: not a dead hook."""
        try:
            return self._out_of_reach(self._window_pid(user32.GetForegroundWindow()))
        except Exception:
            log.exception("could not check the program in front")
            return False

    def _describe(self, key):
        """The char the focused window gets, from the physical key and *its* layout.

        pynput translates keys with the wrong layout (it reports "hello" while
        Notepad receives "руддщ"), so only its letter case is trusted.
        """
        if isinstance(key, self._pk.Key):
            return super()._describe(key)
        vk = getattr(key, "vk", None)
        numpad = numpad_key(vk, self.current_layout())
        if numpad is not None:
            return "char", numpad[0], numpad[1]
        code = self.VK_CODES.get(vk) if vk is not None else None
        lang = self.current_layout() if code else None
        if lang is None:
            return super()._describe(key)
        real = self.keyboard.layouts[lang].char(Stroke(code, self._shift))
        if real.isalpha():
            hint = key.char if key.char and len(key.char) == 1 and key.char.isalpha() else None
            upper = hint.isupper() if hint else self._shift != bool(user32.GetKeyState(VK_CAPITAL) & 1)
            real = real.upper() if upper else real.lower()
        return "char", real, code

    def _listener_options(self) -> dict:
        return {"win32_event_filter": self._hook_filter}

    def _hook_filter(self, msg, data) -> bool:
        """Runs in the hook for every key: tells the watchdog the hook is alive, drops our own keys.

        Keys typed by AutoHotkey are dropped too, and the word being tracked is forgotten when it
        starts typing: the text on screen is no longer what Switcher saw being typed.
        """
        watchdog = self._watchdog
        if watchdog is not None:
            watchdog.hook_saw_event()
        extra = data.dwExtraInfo or 0
        if extra == OWN_INPUT:
            return False
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        if (extra & 0xFFFFFFFF) in AHK_INPUT:
            if down and data.vkCode not in _MODIFIER_VK_CODES and not self._foreign:
                self._foreign = True
                self._tell("foreign-input")
            return False
        if ((self.save_bar_dialog or self._save_bar_held) and self._save_bar_key(down, data.vkCode)
                or self.save_bar_early and self.save_bar_early.busy and self._early_key(down, data)
                or (self.explorer_keys or self._explorer_held) and self._explorer_key(down, data.vkCode)):
            listener = self._listeners[0] if self._listeners else None
            if listener is not None:
                listener.suppress_event()  # raises: the key goes nowhere else
            return False
        if down:
            self._foreign = False
        return True

    def _save_bar_key(self, down: bool, vk: int) -> bool:
        """A hotkey of the «Сохранить как» panel (runs it); True: keep the key from everyone else.
        Never raises: an error in the hook would stop the keyboard listener."""
        try:
            if not down:
                if vk in self._save_bar_held:
                    self._save_bar_held.discard(vk)
                    return True
                return False
            keys = self.save_bar_keys
            if not any(code == vk for _, code in keys) or int(user32.GetForegroundWindow() or 0) != self.save_bar_dialog:
                return False
            index = keys.get((self._held_mods(), vk))
            if index is None:
                return False
            if vk not in self._save_bar_held:  # not again while the key repeats
                self._save_bar_held.add(vk)
                press = self.save_bar_press
                if press is not None:
                    press(index)
                threading.Thread(target=self._mask_modifiers, name="switcher-mask", daemon=True).start()
            return True
        except Exception:
            log.exception("save bar hotkey failed")
            return False

    def _early_key(self, down: bool, data) -> bool:
        """A key pressed while a button of that panel is at work (savebar_early.py); True: the window gets it later.
        Never raises: an error in the hook would stop the keyboard listener."""
        try:
            key = Key(self._held_mods(), data.vkCode, data.scanCode, bool(data.flags & LLKHF_EXTENDED))
            if not self.save_bar_early.keeps(down, key, int(user32.GetForegroundWindow() or 0)):
                return False
            if down:
                self._tell("unseen-letter" if key.writes else "foreign-input")
                if key.mods >= {"ctrl", "shift"}:
                    threading.Thread(target=self._mask_modifiers, name="switcher-mask", daemon=True).start()
            return True
        except Exception:
            log.exception("a key pressed too early")
            return False

    def _explorer_key(self, down: bool, vk: int) -> bool:
        """A hotkey of «Внести в CRM» pressed in a window of Explorer or RustyFiles (runs it); True: keep the key
        from everyone else.  Never raises: an error in the hook would stop the keyboard listener."""
        try:
            if not down:
                if vk in self._explorer_held:
                    self._explorer_held.discard(vk)
                    return True
                return False
            keys = self.explorer_keys
            if not any(code == vk for _, code in keys):
                return False
            action = keys.get((self._held_mods(), vk))
            if action is None:
                return False
            from .win_explorer import is_explorer
            from .win_rustyfiles import is_rustyfiles

            hwnd = int(user32.GetForegroundWindow() or 0)
            if not (is_explorer(hwnd) or is_rustyfiles(hwnd)):
                return False
            if vk not in self._explorer_held:  # not again while the key repeats
                self._explorer_held.add(vk)
                press = self.explorer_press
                if press is not None:
                    threading.Thread(target=press, args=(action, hwnd), name="switcher-crm", daemon=True).start()
                threading.Thread(target=self._mask_modifiers, name="switcher-mask", daemon=True).start()
            return True
        except Exception:
            log.exception("Explorer hotkey failed")
            return False

    def _mask_modifiers(self) -> None:
        """A key nobody uses (like AutoHotkey's menu mask key): without it, Ctrl+Shift or Alt+Shift
        pressed and released with the swallowed key in between would switch the layout, and Alt would
        open the program's menu."""
        from pynput._util.win32 import KEYBDINPUT

        try:
            self._send([(VK_MASK, 0, 0), (VK_MASK, 0, KEYBDINPUT.KEYUP)])
        except Exception:
            log.debug("could not send the mask key", exc_info=True)

    def _tell(self, what: str) -> None:
        """The controller: something is typed that it does not see."""
        from ..controller import KeyEvent

        sink = self._sink
        if sink:
            try:
                sink(KeyEvent("press", what, app=self.active_app(), time=time.monotonic()))
            except Exception:
                log.exception("could not tell of %s", what)

    def start(self, sink) -> None:
        # (win_lists is asked at the first letter typed, which must not wait for it to load)
        from . import win_lists  # noqa: F401
        from .win_watchdog import HookWatchdog

        super().start(sink)
        self._watchdog = HookWatchdog(self._restart_keyboard_hook, self._keys_go_elsewhere)
        self._watchdog_retry_at = time.monotonic() + 30  # give it time to start
        self._watchdog.start()
        try:
            from .win_events import SaveDialogWatcher

            self._save_dialogs = SaveDialogWatcher(self._save_dialog_opened, on_foreground=self._foreground_changed)
            self._save_dialogs.start()
        except Exception:
            log.exception("could not watch for save dialogs")

    def in_save_dialog(self) -> bool:
        from .win_events import is_save_window

        hwnd = user32.GetForegroundWindow()
        return bool(hwnd) and is_save_window(hwnd)

    def one_line(self) -> bool:
        from .win_lists import one_line

        return one_line()

    def in_a_list(self) -> bool:
        from .win_lists import has_keyboard

        return has_keyboard()

    def find_in_list(self, typed: str, meant: str, may_move: Callable[[], bool]) -> str:
        from .win_lists import find

        return find(typed, meant, may_move)

    SAVE_DIALOG_RECHECKS = 3  # a dialog still setting itself up may miss the first requests

    def _save_dialog_opened(self, hwnd: int, rechecks: int | None = None) -> None:
        from ..controller import KeyEvent

        if self._sink:
            self._sink(KeyEvent("press", "save-dialog", layout=self.current_layout(), app=self.active_app(),
                                time=time.monotonic()))
        rechecks = self.SAVE_DIALOG_RECHECKS if rechecks is None else rechecks
        if rechecks > 0:
            threading.Timer(0.8, self._recheck_save_dialog, args=(hwnd, rechecks - 1, time.monotonic())).start()

    def _recheck_save_dialog(self, hwnd: int, rechecks: int, asked_at: float) -> None:
        if self.last_key_at > asked_at:
            return  # the user is typing (or switched the layout themselves): theirs from now on
        if user32.GetForegroundWindow() == hwnd and self.current_layout() != EN:
            log.info("the save dialog is still not on English: asking again")
            self._save_dialog_opened(hwnd, rechecks)

    def stop(self) -> None:
        if self._save_dialogs is not None:
            self._save_dialogs.stop()
            self._save_dialogs = None
        if self._watchdog is not None:
            self._watchdog.stop()
            self._watchdog = None
        super().stop()

    def _held_mods(self) -> frozenset[str]:
        return frozenset(name for name, vk in _MODIFIER_VKS if user32.GetAsyncKeyState(vk) & 0x8000)

    #: our own input is tagged (OWN_INPUT), so injected keys from elsewhere can be trusted when they
    #: are all there is: a remote desktop session or keyboard software sends the user's keys that way
    TRUST_INJECTED_AFTER = 30
    #: a break this long (night, lunch, sleep, a locked screen) and the hook is reinstalled on return
    AWAY_AFTER = 300.0

    @staticmethod
    def idle_seconds() -> float:
        """Since the last keyboard or mouse input in this session."""
        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        return ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0

    def _restart_keyboard_hook(self, missed: bool = True) -> None:
        super()._restart_keyboard_hook(missed)
        if self._watchdog is not None:
            self._watchdog.hook_restarted()

    def heal(self) -> str | None:
        fixed = super().heal()
        idle = self.idle_seconds()
        if idle >= self.AWAY_AFTER:
            self._away = True
        elif self._away and idle < 30:
            # back at the computer: whatever happened meanwhile (sleep, lock, a hook Windows dropped
            # unnoticed), a fresh hook costs nothing
            self._away = False
            log.info("back after a break: reinstalling the keyboard hook")
            self._restart_keyboard_hook(missed=False)
            fixed = fixed or "hook after a break"
        watchdog = self._watchdog
        if watchdog is not None and not watchdog.running and time.monotonic() > self._watchdog_retry_at:
            # without it a hook Windows drops is never noticed; retry now and then, not every check
            self._watchdog_retry_at = time.monotonic() + 600
            log.error("the hook watchdog is not running: starting a new one")
            from .win_watchdog import HookWatchdog

            watchdog.stop()
            self._watchdog = HookWatchdog(self._restart_keyboard_hook, self._keys_go_elsewhere)
            self._watchdog.start()
            fixed = fixed or "watchdog"
        return fixed

    @staticmethod
    def _send(keys: list[tuple[int, int, int]]) -> None:
        """SendInput a batch of (vk, scan, flags), tagged as ours; a batch is never split by other input."""
        from pynput._util.win32 import INPUT, INPUT_union, KEYBDINPUT, SendInput

        events = [INPUT(type=INPUT.KEYBOARD, value=INPUT_union(ki=KEYBDINPUT(
            wVk=vk, wScan=scan, dwFlags=flags, dwExtraInfo=OWN_INPUT))) for vk, scan, flags in keys]
        SendInput(len(events), ctypes.byref((INPUT * len(events))(*events)), ctypes.sizeof(INPUT))

    def press_keys(self, codes: Sequence[str]) -> None:
        """Press keys by their places, without Shift, as the user would.  RustyFiles' list hears only keys: characters
        reach a window of its library just where it takes text."""
        from pynput._util.win32 import KEYBDINPUT

        for code in codes:
            vk = _VK_OF.get(code)
            if vk is not None:
                scan = user32.MapVirtualKeyW(vk, 0)
                self._send([(vk, scan, 0), (vk, scan, KEYBDINPUT.KEYUP)])
                if self.delay:
                    time.sleep(self.delay)

    def _shortcut(self, combo: tuple[str, str]) -> None:
        """Ctrl+C / Ctrl+V by key codes, in one batch tagged as ours.  pynput finds the key for a letter
        through the layout of Switcher's own thread, and where that has no Latin «c» (Russian) it sends the
        character instead: Ctrl and a «c» no program takes for Ctrl+C, and Shift+Pause did nothing."""
        from pynput._util.win32 import KEYBDINPUT

        mod, key = _SHORTCUT_VK.get(combo[0]), _SHORTCUT_VK.get(combo[1])
        if mod is None or key is None:
            super()._shortcut(combo)
            return
        # nothing is ignored after it, as base.py does where our own keys can't be told from others: in a remote desktop a
        # second Shift+Pause within 0.3 s was not heard
        self._send([(mod, 0, 0), (key, 0, 0), (key, 0, KEYBDINPUT.KEYUP), (mod, 0, KEYBDINPUT.KEYUP)])

    def copy_selection(self) -> str | None:
        text = self._selection.copy()
        self._tell_if_kept()
        return text

    def restore_clipboard(self) -> None:
        self._selection.put_back()

    def replace_selection(self, text: str) -> bool:
        done = self._selection.replace(text)
        self._tell_if_kept()
        return done

    def _tell_if_kept(self) -> None:
        if self._selection.kept:
            who = self._selection.keeper
            busy, close = (f"программой «{who}»", "её") if who else ("другой программой", "программу, которая за ним следит")
            self.notify(f"Текст не изменён: буфер обмена занят {busy}. Нажмите ещё раз, а если не поможет, закройте {close}.")

    def select_back(self, count: int) -> None:
        """Shift+Left ``count`` times in one batch, tagged as ours (the hook ignores it)."""
        from pynput._util.win32 import KEYBDINPUT

        if not 0 < count <= self.MAX_RESELECT:
            return
        extended = 0x0001  # KEYEVENTF_EXTENDEDKEY: the arrow keys, not the numpad's
        keys = [(VK_SHIFT, 0, 0)]
        keys += [(VK_LEFT, 0, flags) for _ in range(count) for flags in (extended, extended | KEYBDINPUT.KEYUP)]
        keys.append((VK_SHIFT, 0, KEYBDINPUT.KEYUP))
        self._send(keys)

    def backspace(self, count: int) -> None:
        from pynput._util.win32 import KEYBDINPUT

        for _ in range(count):
            self._send([(VK_BACK, 0, 0), (VK_BACK, 0, KEYBDINPUT.KEYUP)])
            if self.delay:
                time.sleep(self.delay)

    def type_text(self, text: str) -> None:
        """Type as Unicode characters, never as virtual keys.

        pynput sends plain Latin letters as virtual keys, which the target app
        translates with *its* layout — and our layout switch may not have
        reached it yet, turning "hello" into "руддщ".  Unicode input does not
        depend on the layout.
        """
        from pynput._util.win32 import KEYBDINPUT

        for ch in text:
            if ch in "\n\t":
                vk = VK_RETURN if ch == "\n" else VK_TAB
                self._send([(vk, 0, 0), (vk, 0, KEYBDINPUT.KEYUP)])
            else:
                encoded = ch.encode("utf-16-le")
                units = [int.from_bytes(encoded[i:i + 2], "little") for i in range(0, len(encoded), 2)]
                self._send([(0, unit, KEYBDINPUT.UNICODE | flags) for flags in (0, KEYBDINPUT.KEYUP)
                            for unit in units])
            if self.delay:
                time.sleep(self.delay)

    def caps_lock_on(self) -> bool | None:
        return bool(user32.GetKeyState(VK_CAPITAL) & 1)

    def detect_ru_variant(self) -> str | None:
        return "pc"
