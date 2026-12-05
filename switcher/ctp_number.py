"""The order number, given the way the shop's F7 gives it (``Insert_ID_and_CopyFileNames.ahk``).

One counter with F7: a text file with the next free number (F7 writes it as a bare number).  Unlike F7,
the file is opened for this PC alone while it is read and written, it is written in place (F7 deletes
and creates it again, and in that moment another PC sees no counter), and a counter that is missing or
not a number is never made up (F7 starts again from 1 — so in November orders got numbers from 1).

The order of the changes (a failure stops everything after it):
1. the folder is renamed, and the new name is checked on the disk — if Windows didn't rename it (a file
   in it is open), the number is not spent and nothing else changes (F7 marked the PDFs anyway and
   spent the number, and the next press gave the folder the next one: 26 folders in November);
2. the counter gets the next number — this number is spent, whatever happens next;
3. the PDFs are renamed — one that is not leaves the order unentered; the next press sees the folder's
   number and numbers what is missing.
"""

from __future__ import annotations

import contextlib
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from typing import Protocol

from . import ctp
from .ctp import (
    DAY,
    FOLDER_ID,
    GROUP,
    MAX_NAME,
    Disk,
    Location,
    Order,
    Refusal,
    join,
    split,
)

RETRIES = 5                  # the counter is busy (another PC): tries, a pause apart
RETRY_PAUSE = 0.2
MAX_ID = 99999               # F7's numbers have five digits; after 99999 it starts from 1
MONTH_CACHE_SECONDS = 600    # the month before changes little: its highest number is kept a while
CLIPBOARD_SEPARATOR = "\r\n       +       "   # F7's clipboard: the names, one per line, « + » before each


# --- the counter -------------------------------------------------------------------------------------

class CounterFile(Protocol):
    def read(self) -> int: ...
    def write(self, number: int) -> None: ...


class _LockedFile:
    def __init__(self, f, path: str):
        self.f, self.path = f, path

    def read(self) -> int:
        self.f.seek(0)
        raw = self.f.read(64)
        text = raw.decode("utf-8", "replace").lstrip("﻿").strip()
        if not text:
            raise Refusal(f"Нет счётчика номеров: файл «{self.path}» пустой. Скажите владельцу.")
        if not text.isdigit() or int(text) == 0:
            raise Refusal(f"Нет счётчика номеров: в «{self.path}» не номер, а «{text[:20]}». Скажите владельцу.")
        number = int(text)
        if number > MAX_ID:
            raise Refusal(f"Счётчик номеров дошёл до {number} — после {MAX_ID} номера кончаются. Скажите "
                          "владельцу, пусть поправит счётчик.")
        return number

    def write(self, number: int) -> None:
        self.f.seek(0)
        self.f.write(str(number).encode("ascii"))
        self.f.truncate()
        self.f.flush()
        os.fsync(self.f.fileno())


SHARING_VIOLATION, LOCK_VIOLATION = 32, 33
NOT_FOUND = (2, 3)           # no file, no folder
NO_NETWORK = (53, 64, 67, 1231, 1232)


def _open_alone(path: str):
    """The counter file opened for reading and writing by nobody else (BlockingIOError: someone has it)."""
    if sys.platform == "win32":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel32.CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                           wintypes.DWORD, wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        generic_read_write, open_existing, normal = 0x80000000 | 0x40000000, 3, 0x80
        handle = create(ctp.long_path(path), generic_read_write, 0, None, open_existing, normal, None)
        if handle in (None, wintypes.HANDLE(-1).value):
            error = ctypes.get_last_error()
            if error in (SHARING_VIOLATION, LOCK_VIOLATION):
                raise BlockingIOError(error, "busy")
            raise ctypes.WinError(error)
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        return os.fdopen(fd, "r+b", buffering=0)
    import fcntl

    f = open(path, "r+b", buffering=0)  # noqa: SIM115  (handed to the caller)
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise BlockingIOError(LOCK_VIOLATION, "busy") from None
    return f


@contextlib.contextmanager
def open_counter(path: str, sleep: Callable[[float], None] = time.sleep) -> Iterator[CounterFile]:
    """The counter file, held by this PC alone until the block ends.  Refusal if it is busy or missing."""
    path = path.strip()
    if not path:
        raise Refusal("Не задан файл счётчика номеров: укажите его в настройках Switcher (как у F7, counter.txt).")
    for attempt in range(RETRIES):
        try:
            f = _open_alone(path)
            break
        except BlockingIOError:
            if attempt == RETRIES - 1:
                raise Refusal("Счётчик номеров занят (номер берёт другой компьютер). Нажмите ещё раз.") from None
            sleep(RETRY_PAUSE)
        except OSError as exc:
            code = getattr(exc, "winerror", None) or exc.errno
            if isinstance(exc, FileNotFoundError) or code in NOT_FOUND:
                raise Refusal(f"Нет счётчика номеров: файла «{path}» нет. Скажите владельцу — сам Switcher "
                              "его не создаёт.") from None
            if code in NO_NETWORK:
                raise Refusal(f"Нет связи с папкой счётчика номеров («{path}»). Проверьте сеть и нажмите ещё "
                              "раз.") from None
            raise Refusal(f"Не открыть счётчик номеров «{path}»: {exc}") from None
    try:
        yield _LockedFile(f, path)
    finally:
        f.close()


# --- the highest number already given -----------------------------------------------------------------

_LOOKALIKE = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")   # «CЕНТЯБРЬ» with a Latin C
MONTHS = [re.compile(p) for p in (r"январ", r"феврал", r"март", r"апрел", r"ма[йя]", r"июн", r"июл", r"август",
                                  r"сентябр", r"октябр", r"ноябр", r"декабр")]


def month_of(name: str) -> int | None:
    """«ДЕКАБРЬ» → 12, «CЕНТЯБРЬ» (Latin C) → 9; None if it is not a month."""
    text = name.upper().translate(_LOOKALIKE).casefold()
    found = [i for i, p in enumerate(MONTHS, 1) if p.search(text)]
    return found[0] if len(found) == 1 else None


def _ids_in(path: str, disk: Disk, depth: int = 3) -> tuple[int, str]:
    """The highest folder number in a day (its root, ГОТОВ, ГОТОВ\\НА МАШИНАХ, НЕ ГОТОВ)."""
    best, where = 0, ""
    for entry in disk.list(path):
        if not entry.is_dir:
            continue
        m = FOLDER_ID.search(entry.name)
        if m and int(m.group(1)) > best:
            best, where = int(m.group(1)), entry.name
        elif not m and depth > 1 and GROUP.match(entry.name):
            sub, sub_where = _ids_in(join(path, entry.name), disk, depth - 1)
            if sub > best:
                best, where = sub, sub_where
    return best, where


def _month_ids(month_path: str, disk: Disk) -> tuple[int, str]:
    best, where = 0, ""
    for entry in disk.list(month_path):
        if entry.is_dir and DAY.match(entry.name.strip()):
            found, name = _ids_in(join(month_path, entry.name), disk)
            if found > best:
                best, where = found, name
    return best, where


_month_cache: dict[str, tuple[float, tuple[int, str]]] = {}
_month_lock = threading.Lock()


def highest_id(loc: Location, disk: Disk, clock: Callable[[], float] = time.monotonic) -> tuple[int, str]:
    """The highest folder number in the order's month and the month before; and the folder that has it."""
    month_path, _ = split(loc.day_path)
    year_path, _ = split(month_path)
    months = [(month_path, False)]
    prev_year, prev_month = (loc.day.year, loc.day.month - 1) if loc.day.month > 1 else (loc.day.year - 1, 12)
    prev_year_path = year_path if prev_year == loc.day.year else join(split(year_path)[0], str(prev_year))
    try:
        for entry in disk.list(prev_year_path):
            if entry.is_dir and month_of(entry.name) == prev_month:
                months.append((join(prev_year_path, entry.name), True))
    except FileNotFoundError:
        pass
    best, where = 0, ""
    try:
        for path, keep in months:
            key = path.casefold()
            with _month_lock:
                cached = _month_cache.get(key) if keep else None
            if cached and clock() - cached[0] < MONTH_CACHE_SECONDS:
                found = cached[1]
            else:
                found = _month_ids(path, disk)
                if keep:
                    with _month_lock:
                        _month_cache[key] = (clock(), found)
            if found[0] > best:
                best, where = found
    except OSError as exc:
        raise Refusal(f"Не прочитать папки месяца, чтобы проверить счётчик номеров: {exc}") from None
    return best, where


# --- renaming -----------------------------------------------------------------------------------------

class Files(Protocol):
    def rename(self, old: str, new: str) -> None: ...
    def exists(self, path: str) -> bool: ...
    def is_dir(self, path: str) -> bool: ...


class LocalFiles:
    def rename(self, old: str, new: str) -> None:
        os.rename(ctp.long_path(old), ctp.long_path(new))

    def exists(self, path: str) -> bool:
        return os.path.lexists(ctp.long_path(path))

    def is_dir(self, path: str) -> bool:
        return os.path.isdir(ctp.long_path(path))


def _why(exc: OSError) -> str:
    code = getattr(exc, "winerror", None)
    if code in (5, 32, 33):
        return "файл открыт в другой программе"
    return exc.strerror or str(exc)


def mark_pdfs(order: Order, order_id: str, files: Files, notify: Callable[[str], None] | None = None) -> None:
    """Give every PDF without a number the folder's one: NN after the highest there, in F7's order, without
    gaps (a PDF that can't be renamed doesn't take its NN, as in F7).  Refusal if any is left without."""
    pdf_dir = join(order.path, order.pdf_folder)
    last = max((p.number for p in order.pdfs if p.number is not None), default=0)
    failed: list[tuple[str, str]] = []
    renamed = False
    for p in order.pdfs:
        if p.number is not None:
            p.new_name = p.name
            continue
        new = ctp.pdf_with_id(p.name, order_id, last + 1)
        try:
            if len(new) > MAX_NAME:
                raise OSError(0, f"имя с номером длиннее {MAX_NAME} символов")
            if files.exists(join(pdf_dir, new)):
                raise FileExistsError(0, f"«{new}» уже есть")
            files.rename(join(pdf_dir, p.name), join(pdf_dir, new))
        except OSError as exc:
            failed.append((p.name, _why(exc)))
            p.new_name = p.name
            continue
        last += 1
        p.name = p.new_name = new
        p.order_id, p.number = order_id, last
        renamed = True
    if renamed and notify:
        notify(pdf_dir)
    if failed:
        name, why = failed[0]
        more = f" и ещё {len(failed) - 1}" if len(failed) > 1 else ""
        raise Refusal(f"Номер id_{order_id} присвоен, но не все PDF помечены: «{name}»{more} ({why}). "
                      "Закройте файл и нажмите F9 ещё раз — недостающие номера допишутся. В CRM не внесено.")


def give_number(order: Order, counter: Callable[[], contextlib.AbstractContextManager[CounterFile]], disk: Disk,
                files: Files, renamed: Callable[[str, str], None] | None = None,
                changed: Callable[[str], None] | None = None) -> str:
    """The order's number: its own if the folder has one (only PDFs without a number get it), else the
    counter's — the folder is renamed, the counter moves on, then the PDFs.  ``order`` is updated to the
    new names.  ``renamed(old, new)`` / ``changed(folder)`` tell Explorer (SHChangeNotify)."""
    if order.order_id:
        mark_pdfs(order, order.order_id, files, changed)
        return order.order_id
    # the folders are looked at before the counter is taken, to hold it for as short a time as can be (a
    # number given meanwhile on another PC moves the counter past it too)
    highest, where = highest_id(order.location, disk)
    with counter() as numbers:
        number = numbers.read()
        if number <= highest:
            raise Refusal(f"Счётчик номеров сбился: в счётчике {number}, а в папках этого и прошлого месяца уже "
                          f"есть {highest} («{where}»). Скажите владельцу. Ничего не изменено.")
        order_id = f"{number:05d}"
        new_name = ctp.folder_with_id(order.name, order_id)
        if len(new_name) > MAX_NAME:
            raise Refusal(f"Имя папки с номером длиннее {MAX_NAME} символов — Windows его не примет. Сократите имя.")
        ctp.number_pdfs(order, order_id)          # refuses a PDF name that would be too long, before renaming
        parent, _ = split(order.path)
        old_path, new_path = order.path, join(parent, new_name)
        if files.exists(new_path):
            raise Refusal(f"Папка «{new_name}» уже есть. Ничего не изменено.")
        try:
            files.rename(old_path, new_path)
        except OSError as exc:
            raise Refusal(f"Не переименовать папку заказа ({_why(exc)}): закройте файлы из неё — Corel, PDF, "
                          "просмотр — и нажмите ещё раз. Номер не потрачен.") from None
        if not files.is_dir(new_path) or files.exists(old_path):
            raise Refusal("Windows не переименовала папку заказа: закройте файлы из неё и нажмите ещё раз. "
                          "Номер не потрачен.")
        try:
            numbers.write(number + 1 if number < MAX_ID else 1)
        except OSError as exc:
            # the folder has the number: the next press sees it; the counter is checked against it then
            raise Refusal(f"Папка получила номер id_{order_id}, но счётчик номеров не записан ({exc}). Скажите "
                          "владельцу: следующий номер должен быть больше.") from None
    order.location.path, order.location.name = new_path, new_name
    order.order_id = order_id
    if renamed:
        renamed(old_path, new_path)
    mark_pdfs(order, order_id, files, changed)
    return order_id


def clipboard_text(order: Order) -> str:
    """The PDF names as F7 copies them (for typing into the CRM by hand)."""
    return CLIPBOARD_SEPARATOR.join(p.name for p in order.pdfs)
