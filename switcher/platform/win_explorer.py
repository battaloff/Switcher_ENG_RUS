"""Windows Explorer: what is selected on the open tab of an Explorer window («Внести в CRM», F9), and putting it on a
name typed in the other layout (listsearch.py).

The shell's own objects, called through their vtables with ctypes (no pywin32): ShellWindows lists
the Explorer windows; each one's top-level browser (IShellBrowser) tells its tab's window and gives
the view (IShellView → IFolderView), whose selection is an IShellItemArray of file system paths.
On Windows 11 a window has several tabs, and the one in front is the window's first
ShellTabWindowClass child.
"""

from __future__ import annotations

import ctypes
import logging
import time
import uuid
from collections.abc import Callable
from ctypes import wintypes

from .. import listsearch

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")
mpr = ctypes.WinDLL("mpr")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
user32.FindWindowExW.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
ole32.CoInitializeEx.restype = ctypes.c_long
ole32.CoCreateInstance.argtypes = (ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                   ctypes.POINTER(ctypes.c_void_p))
ole32.CoCreateInstance.restype = ctypes.c_long
ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
mpr.WNetGetConnectionW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
mpr.WNetGetConnectionW.restype = wintypes.DWORD
kernel32.GetFileAttributesW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetFileAttributesW.restype = wintypes.DWORD
shell32.SHChangeNotify.argtypes = (wintypes.LONG, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p)

EXPLORER_CLASSES = ("CabinetWClass", "ExploreWClass")
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_ALL = 0x17
GA_ROOT = 2
VT_I4 = 3
SVGIO_SELECTION, SVGIO_ALLVIEW, SVGIO_FLAG_VIEWORDER = 0x1, 0x2, 0x80000000
SVSI_SELECT_ONLY = 0x1 | 0x4 | 0x8 | 0x10        # selected, nothing else is, scrolled to, the keyboard's item
SIGDN_FILESYSPATH, SIGDN_NORMALDISPLAY = 0x80058000, 0
INVALID_ATTRIBUTES = 0xFFFFFFFF
SEES_A_NEW_NAME_IN = 1.5         # seconds
FILE_ATTRIBUTE_DIRECTORY = 0x10


def _guid(text: str) -> ctypes.Array:
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


CLSID_ShellWindows = _guid("9BA05972-F6A8-11CF-A442-00A0C90A8F39")
IID_IShellWindows = _guid("85CB6900-4D95-11CF-960C-0080C7F4EE85")
IID_IServiceProvider = _guid("6D5140C1-7436-11CE-8034-00AA006009FA")
SID_STopLevelBrowser = _guid("4C96BE40-915C-11CF-99D3-00AA004AE837")
IID_IShellBrowser = _guid("000214E2-0000-0000-C000-000000000046")
IID_IFolderView = _guid("CDE725B0-CCC9-4519-917E-325D72FAB4CE")
IID_IShellItemArray = _guid("B63EA76D-1F85-456F-A19C-48159EFA858B")


class VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("value", ctypes.c_longlong), ("extra", ctypes.c_longlong)]


def _call(ptr: int, index: int, *args, argtypes=()) -> int:
    """Method ``index`` of the COM object ``ptr``: its HRESULT."""
    vtable = ctypes.cast(ctypes.c_void_p(ptr), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[index])
    return fn(ptr, *args)


def _release(ptr: int | None) -> None:
    if ptr:
        _call(ptr, 2)


def _query(ptr: int, iid) -> int | None:
    out = ctypes.c_void_p()
    hr = _call(ptr, 0, iid, ctypes.byref(out), argtypes=(ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
    return out.value if hr >= 0 and out.value else None


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def is_explorer(hwnd: int) -> bool:
    return bool(hwnd) and class_name(hwnd) in EXPLORER_CLASSES


def _browser_of(window: int) -> int | None:
    """The top-level IShellBrowser of a ShellWindows item."""
    provider = _query(window, IID_IServiceProvider)
    if not provider:
        return None
    try:
        out = ctypes.c_void_p()
        hr = _call(provider, 3, SID_STopLevelBrowser, IID_IShellBrowser, ctypes.byref(out),
                   argtypes=(ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
        return out.value if hr >= 0 and out.value else None
    finally:
        _release(provider)


def _on_view(browser: int, work: Callable[[int], object], failed: object) -> object:
    """``work(IFolderView)`` of a browser's view."""
    view = ctypes.c_void_p()
    if _call(browser, 15, ctypes.byref(view), argtypes=(ctypes.POINTER(ctypes.c_void_p),)) < 0 or not view.value:
        return failed
    folder_view = None
    try:
        folder_view = _query(view.value, IID_IFolderView)
        return work(folder_view) if folder_view else failed
    finally:
        _release(folder_view)
        _release(view.value)


def _items(folder_view: int, which: int, name_kind: int) -> list[str]:
    """Names of the view's items; "" for one without such a name (a library, «Этот компьютер»… have no path)."""
    out = ctypes.c_void_p()
    hr = _call(folder_view, 8, which, IID_IShellItemArray, ctypes.byref(out),
               argtypes=(wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
    if hr < 0 or not out.value:
        return []                                              # there are none
    items = out.value
    try:
        count = wintypes.DWORD()
        if _call(items, 7, ctypes.byref(count), argtypes=(ctypes.POINTER(wintypes.DWORD),)) < 0:
            return []
        names = []
        for i in range(count.value):
            item = ctypes.c_void_p()
            if _call(items, 8, i, ctypes.byref(item), argtypes=(wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))) < 0:
                names.append("")
                continue
            try:
                name = ctypes.c_void_p()
                if _call(item.value, 5, name_kind, ctypes.byref(name),
                         argtypes=(wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))) >= 0 and name.value:
                    names.append(ctypes.wstring_at(name.value))
                    ole32.CoTaskMemFree(name.value)
                else:
                    names.append("")
            finally:
                _release(item.value)
        return names
    finally:
        _release(items)


def _put_on(folder_view: int, typed: str, other: str, may_move: Callable[[], bool], asked: float) -> str:
    """The list on the name that ``other`` begins, when none begins with ``typed``; see ``put_on``."""
    names = _items(folder_view, SVGIO_ALLVIEW | SVGIO_FLAG_VIEWORDER, SIGDN_NORMALDISPLAY)
    selected_count, current = ctypes.c_int(), ctypes.c_int(-1)
    _call(folder_view, 7, SVGIO_SELECTION, ctypes.byref(selected_count),
          argtypes=(wintypes.UINT, ctypes.POINTER(ctypes.c_int)))
    if selected_count.value:                                   # (a folder just opened has the keyboard's item, unselected)
        _call(folder_view, 10, ctypes.byref(current), argtypes=(ctypes.POINTER(ctypes.c_int),))
    number = listsearch.meant(names, typed, other, current.value)
    if number is None:
        return ""
    if time.monotonic() - asked > listsearch.PROMPT or not may_move():
        return "retype"
    hr = _call(folder_view, 15, number, SVSI_SELECT_ONLY, argtypes=(ctypes.c_int, wintypes.UINT))
    return "selected" if hr >= 0 else "retype"


def _window_hwnd(browser: int) -> int:
    hwnd = wintypes.HWND()
    if _call(browser, 3, ctypes.byref(hwnd), argtypes=(ctypes.POINTER(wintypes.HWND),)) < 0:
        return 0
    return hwnd.value or 0


def _on_tab(hwnd: int, work: Callable[[int], object]) -> object:
    """``work(IShellBrowser)`` of the tab in front of the Explorer window ``hwnd``; None if it is not found.

    Call it from a thread of its own: it starts COM there."""
    started = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED) >= 0       # (S_FALSE if this thread already has it)
    try:
        return _find_tab(hwnd, work)
    finally:
        if started:
            ole32.CoUninitialize()


def _find_tab(hwnd: int, work: Callable[[int], object]) -> object:
    tab = user32.FindWindowExW(hwnd, None, "ShellTabWindowClass", None) or 0
    windows = ctypes.c_void_p()
    if ole32.CoCreateInstance(CLSID_ShellWindows, None, CLSCTX_ALL, IID_IShellWindows, ctypes.byref(windows)) < 0:
        log.warning("Explorer: ShellWindows is not available")
        return None
    try:
        count = ctypes.c_long()
        _call(windows.value, 7, ctypes.byref(count), argtypes=(ctypes.POINTER(ctypes.c_long),))
        for i in range(count.value):
            index = VARIANT(vt=VT_I4, value=i)
            window = ctypes.c_void_p()
            if _call(windows.value, 8, index, ctypes.byref(window),
                     argtypes=(VARIANT, ctypes.POINTER(ctypes.c_void_p))) < 0 or not window.value:
                continue
            browser = None
            try:
                browser = _browser_of(window.value)
                if not browser:
                    continue
                own = _window_hwnd(browser)
                if (own == tab) if tab else (own and user32.GetAncestor(own, GA_ROOT) == hwnd):
                    return work(browser)
            finally:
                _release(browser)
                _release(window.value)
        return None
    finally:
        _release(windows.value)


def selected(hwnd: int) -> list[str] | None:
    """Paths selected on the tab in front of the Explorer window ``hwnd``, in the order they are seen there; None if it
    is not found."""
    return _on_tab(hwnd, lambda browser: _on_view(
        browser, lambda view: _items(view, SVGIO_SELECTION | SVGIO_FLAG_VIEWORDER, SIGDN_FILESYSPATH), []))


def select_again(hwnd: int, path: str) -> bool:
    """A renamed folder stays selected in Explorer by itself, but under its new name only a moment later."""
    deadline = time.monotonic() + SEES_A_NEW_NAME_IN
    while selected(hwnd) != [path]:
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def put_on(hwnd: int, typed: str, other: str, may_move: Callable[[], bool]) -> str | None:
    """A name typed in the other layout into the list of the Explorer window ``hwnd`` (listsearch.py): the list on it.

    "selected" — done; "retype" — it is there, but Explorer is busy or ``may_move()`` is against it; "" — nothing to
    do; None — the list is not found."""
    asked = time.monotonic()
    return _on_tab(hwnd, lambda browser: _on_view(
        browser, lambda view: _put_on(view, typed, other, may_move, asked), None))


def network_path(path: str) -> str:
    """A mapped network drive (Z:\\…) → its network path (\\\\server\\share\\…); others as they are."""
    if len(path) < 2 or path[1] != ":":
        return path
    size = wintypes.DWORD(1024)
    remote = ctypes.create_unicode_buffer(size.value)
    if mpr.WNetGetConnectionW(path[:2], remote, ctypes.byref(size)) != 0:
        return path
    return remote.value.rstrip("\\") + path[2:]


def is_folder(path: str) -> bool:
    from ..ctp import long_path

    attributes = kernel32.GetFileAttributesW(long_path(path))
    return attributes != INVALID_ATTRIBUTES and bool(attributes & FILE_ATTRIBUTE_DIRECTORY)


SHCNE_RENAMEFOLDER = 0x20000
SHCNE_UPDATEDIR = 0x1000
SHCNF_PATHW = 0x5


def renamed(old: str, new: str) -> None:
    """Tell Explorer a folder was renamed or moved, so that it shows it at once (no F5)."""
    shell32.SHChangeNotify(SHCNE_RENAMEFOLDER, SHCNF_PATHW, ctypes.c_wchar_p(old), ctypes.c_wchar_p(new))


def changed(folder: str) -> None:
    shell32.SHChangeNotify(SHCNE_UPDATEDIR, SHCNF_PATHW, ctypes.c_wchar_p(folder), None)
