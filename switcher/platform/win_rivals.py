"""Windows: another keyboard-layout switcher running beside Switcher — Punto Switcher.

Two switchers fight over the same keys: both answer Pause and Shift+Pause and both retype words, so
the text comes out mangled.  The user's video: «Пантон в сьнл» and Pause gave «Пантонссьнmyk», with
Punto's own «Отмена невозможна.» on every press.  Switcher finds such a program, says so, and with the
user's yes closes it and takes it out of the user's startup (the Run key and the Startup folder; what an
administrator set up for every user is left as it is, and said).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

RIVALS = {"punto.exe": "Punto Switcher"}  # process (lower case) → its name for the user
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

QUESTION = ("Рядом со Switcher работает {name}. Два переключателя раскладки мешают друг другу: оба отвечают на "
            "Pause и Shift+Pause и оба исправляют слова, и текст портится.\n\n"
            "Закрыть {name} и убрать его из автозапуска Windows?\n\n"
            "Удалить его совсем можно в «Параметры» → «Приложения».")


def rivals_in(processes) -> dict[str, list[int]]:
    """Which of ``processes`` (pairs of an exe name and a process id) are other layout switchers: their
    names for the user → process ids."""
    found: dict[str, list[int]] = {}
    for exe, pid in processes:
        name = RIVALS.get(str(exe).lower())
        if name:
            found.setdefault(name, []).append(int(pid))
    return found


def exe_of(name: str) -> str:
    return next(exe for exe, shown in RIVALS.items() if shown == name)


def startup_hits(run_values: dict[str, str], startup_files: list[str], exe: str) -> tuple[list[str], list[str]]:
    """The Run-key values and the Startup-folder files that start ``exe``."""
    stem = Path(exe).stem.lower()
    values = [name for name, command in run_values.items() if stem in str(command).lower()]
    files = [path for path in startup_files if stem in Path(path).name.lower()]
    return values, files


# -- Windows ----------------------------------------------------------------------------------------

def running() -> dict[str, list[int]]:
    """Other layout switchers running now; empty when it cannot be told."""
    try:
        return rivals_in(_processes())
    except OSError:
        log.debug("could not list the processes", exc_info=True)
        return {}


def _processes() -> list[tuple[str, int]]:
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        found = []
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found.append((entry.szExeFile, entry.th32ProcessID))
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return found
    finally:
        kernel32.CloseHandle(snapshot)


def close(pids: list[int]) -> int:
    """End the processes; how many ended."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    ended = 0
    for pid in pids:
        handle = kernel32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if not handle:
            log.warning("cannot end process %s: %s", pid, ctypes.WinError(ctypes.get_last_error()))
            continue
        try:
            if kernel32.TerminateProcess(handle, 0):
                ended += 1
        finally:
            kernel32.CloseHandle(handle)
    return ended


def _startup_folder() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _run_values(root) -> dict[str, str]:
    import winreg

    values: dict[str, str] = {}
    try:
        with winreg.OpenKey(root, RUN_KEY) as key:
            index = 0
            while True:
                try:
                    name, data, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                values[name] = str(data)
                index += 1
    except OSError:
        pass
    return values


def remove_autostart(exe: str) -> tuple[list[str], bool]:
    """Take ``exe`` out of the current user's startup (Run-key values, Startup-folder shortcuts): what was
    removed, for the user, and whether it still starts for every user (an administrator's setting)."""
    import winreg

    folder = _startup_folder()
    files = [str(path) for path in folder.iterdir()] if folder.is_dir() else []
    names, shortcuts = startup_hits(_run_values(winreg.HKEY_CURRENT_USER), files, exe)
    removed = []
    if names:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                for name in names:
                    winreg.DeleteValue(key, name)
                    removed.append(f"«{name}» из автозапуска")
        except OSError:
            log.warning("could not take %s out of the Run key", exe, exc_info=True)
    for path in shortcuts:
        try:
            os.remove(path)
            removed.append(f"ярлык «{Path(path).name}» из папки автозагрузки")
        except OSError:
            log.warning("could not remove %s", path, exc_info=True)
    for_everyone = bool(startup_hits(_run_values(winreg.HKEY_LOCAL_MACHINE), [], exe)[0])
    return removed, for_everyone


def ask(text: str) -> bool:
    """A Yes/No question over every window; True for «Да»."""
    import ctypes

    flags = 0x4 | 0x30 | 0x10000 | 0x40000  # MB_YESNO | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST
    return ctypes.windll.user32.MessageBoxW(None, text, "Switcher", flags) == 6  # IDYES
