"""«Внести в CRM» (F9 in Explorer): reading an order folder of the CtP output share.

The shop's CtP output share is ``<main folder>\\<year>\\<month>\\<day>\\<order folder>``; the order
folder holds a ``PDF`` folder with one PDF per set of plates, named
``<plate size>_<plates>_<client>_<job>.pdf`` (``745-605_4+k_some client_job.pdf``).  F8 signs
the folder with the number of plates (``Order     9 pl``, ctp_plates.py); the shop's AutoHotkey script F7, or
F9 itself, gives it an order number (``Order   (id_63215)     9 pl``, PDFs ``… (id_63215_01).pdf``).  F9 enters
the order into the shop's CRM; this module decides, from names alone, whether a folder may be entered
and what its CRM row is.  Anything doubtful is a :class:`Refusal` with the reason for the operator:
he fixes the folder and presses again.

Pure: no Windows, no network.  The folder is read through a :class:`Disk`; tests give a fake one.
Client names, company names, shares and CRM addresses are never written here: they are the user's
settings (``config.CtpCrm``).
"""

from __future__ import annotations

import datetime
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol

# --- names the shop's scripts make ----------------------------------------------------------------

ID_TAG = re.compile(r"\(id_(\d{5})(?:_(\d+))?\)", re.IGNORECASE)        # F7's HasIdTag: (id_63215), (id_63215_01)
FOLDER_ID = re.compile(r"\(id_(\d{5})\)", re.IGNORECASE)
PDF_ID = re.compile(r"\(id_(\d{5})_(\d+)\)", re.IGNORECASE)
# F8's signature: spaces, the number, a space or none, «pl» («Acme     4 pl», «… 13 PL»)
SIGNATURE = re.compile(r"\s(\d+) ?pl$", re.IGNORECASE)
DAY = re.compile(r"^(\d{1,2})[.,](\d{1,2})[.,](\d{2})$")       # F7: 5.12.26, 21.10,26, 30,11,26
YEAR = re.compile(r"^\d{4}$")
# the day's folders of orders: ГОТОВ, НЕ ГОТОВ, НА МАШИНАХ, any case (F8's list)
GROUP = re.compile(r"^\s*((не\s*)?готов|на\s*ма[шщ]инах)\s*$", re.IGNORECASE)
DONE = re.compile(r"^\s*готов\s*$", re.IGNORECASE)
NOT_DONE = re.compile(r"^\s*не\s*готов\s*$", re.IGNORECASE)
ON_PRESS = re.compile(r"^\s*на\s*ма[шщ]инах\s*$", re.IGNORECASE)
DONE_NAME = "ГОТОВ"

_LOOKALIKE = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")   # «CЕНТЯБРЬ» with a Latin C
MONTHS = [re.compile(p) for p in (r"январ", r"феврал", r"март", r"апрел", r"ма[йя]", r"июн", r"июл", r"август",
                                  r"сентябр", r"октябр", r"ноябр", r"декабр")]


def month_of(name: str) -> int | None:
    """«ДЕКАБРЬ» → 12, «CЕНТЯБРЬ» (Latin C) → 9; None if it is not a month."""
    text = name.upper().translate(_LOOKALIKE).casefold()
    found = [i for i, p in enumerate(MONTHS, 1) if p.search(text)]
    return found[0] if len(found) == 1 else None

# --- the plates in a file: F8's TokenValue / PartValue, word for word -------------------------------

INKS = "cmykpсмукр"                                            # c m y k p, and the same keys on the Russian layout
PLATE_NAME = re.compile(r"^\d+(?:-\d+)+[zZ]?_([^_]*)_")        # sizes, then _plates_
_NUMBER = re.compile(r"[zя]?(\d+)")
_INK_RUN = re.compile(rf"((?:\d*[{INKS}]+)+)(\d*)")
_INK_GROUP = re.compile(rf"(\d*)([{INKS}]+)")


def part_value(part: str) -> int | None:
    """One part between «+»: «4» → 4, «z1» → 1, «myk» → 3, «k2p» → 3, «myk6» → 6; None: not understood."""
    p = part.strip().lower().replace("!", "1")                 # «Z!» is «Z1» with Shift held
    m = _NUMBER.fullmatch(p)
    if m:
        return int(m.group(1))
    m = _INK_RUN.fullmatch(p)
    if not m:
        return None
    letters, tail = m.group(1), m.group(2)
    # a number at the end is how many in all («myk6», «ck148»), but 3-4 digits after p are a
    # PANTONE number («kp8765»): then count the letters
    if tail and not (int(tail) >= 100 and letters[-1] in "pр"):
        return int(tail)
    # by letters: «k2p» = K + 2 PANTONE = 3, «6ck» = 6 × (C + K) = 12
    return sum((int(n) if n else 1) * len(inks) for n, inks in _INK_GROUP.findall(letters))


def token_value(token: str) -> int | None:
    """«4+myk6+k» → 4 + 6 + 1 = 11; None if any part is not understood."""
    total = 0
    for part in token.split("+"):
        value = part_value(part)
        if value is None:
            return None
        total += value
    return total


def plates_of(file_name: str) -> int | None:
    """Plates of a PDF by its name; None: no sizes at the start or the number is not understood."""
    m = PLATE_NAME.match(file_name.strip())
    return token_value(m.group(1)) if m else None


# --- the plate format at the start of a name --------------------------------------------------------

# a thickness in front of the sizes: 015-510-400 is 510×400 at 0.15 mm, 03-510-400 at 0.30
THICKNESS = {"015": "0.15", "03": "0.30", "05": "0.15"}
SIZE = re.compile(r"^[1-9]\d{2,3}$")
SIZE_MIN, SIZE_MAX = 250, 1600


@dataclass(frozen=True)
class Format:
    width: int
    height: int
    thickness: str | None = None                               # "0.15" / "0.30"; None: not in the name

    @property
    def sizes(self) -> str:
        return f"{self.width}-{self.height}"

    def __str__(self) -> str:
        text = f"{self.width} x {self.height}"
        return f"{text} - {self.thickness}" if self.thickness else text


def file_head(name: str) -> str:
    """The start of a file name up to the first «_»: «745-605», «015-510-400»."""
    return name.strip().split("_")[0].strip()


def parse_format(head: str) -> Format | None:
    """«745-605» → 745×605; «015-510-400» → 510×400 at 0.15; None: an extra digit or an unknown form
    («0015-510-400», «11460-1180», «745-065»)."""
    parts = head.split("-")
    thickness = None
    if len(parts) == 3:
        thickness = THICKNESS.get(parts[0])
        if thickness is None:
            return None
        parts = parts[1:]
    if len(parts) != 2 or not all(SIZE.match(p) and SIZE_MIN <= int(p) <= SIZE_MAX for p in parts):
        return None
    return Format(int(parts[0]), int(parts[1]), thickness)


# --- the client in a file name ----------------------------------------------------------------------

PARTY = re.compile(r"\s+-\s+|\s+для\s+|\s+for\s+", re.IGNORECASE)


def client_of_file(name: str) -> str:
    """The client: the third part of the name between «_», up to « - » / « для » / « for »
    («745-605_4_abc print для xyz_job.pdf» → «abc print»)."""
    parts = ID_TAG.sub("", re.sub(r"\.pdf$", "", name or "", flags=re.IGNORECASE)).split("_")
    rest = [p for p in parts[2:] if p.strip()]
    return PARTY.split(rest[0])[0].strip() if rest else ""


def client_key(client: str) -> str:
    """How a client is looked up in the settings' table: case and spaces do not matter."""
    return " ".join(client.casefold().split())


# --- names the owner counts as the shop's mistakes ---------------------------------------------------

CANCELLED = re.compile(r"отмен", re.IGNORECASE)
REDO = re.compile(r"perevivod|перевывод|(?<![a-zа-яё])(brak|брак)", re.IGNORECASE)
PART = re.compile(r"_(part|часть)\s*\d", re.IGNORECASE)
COPY = re.compile(r"\s[-—–]\s*(копия|copy)\b", re.IGNORECASE)
BURN = re.compile(r"обжиг|objig|obzhig", re.IGNORECASE)
NO_BURN = re.compile(r"без[\s_]*(обжиг|objig|obzhig)", re.IGNORECASE)   # «БЕЗ_ОБЖИГА», «без обжига»
JUNK = {"thumbs.db"}


def has_burn(name: str) -> bool:
    """«обжиг» in a name asks for a second CRM row (the plates are burnt); «без обжига» does not."""
    return bool(BURN.search(NO_BURN.sub("", name)))


# --- reading folders --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    name: str
    is_dir: bool


class Disk(Protocol):
    def list(self, path: str) -> list[Entry]:
        """What a folder holds; raises OSError."""
        ...


def long_path(path: str) -> str:
    """Windows reaches paths over 260 characters with \\\\?\\ (\\\\?\\UNC\\ for a network share)."""
    if sys.platform != "win32" or path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


class LocalDisk:
    def list(self, path: str) -> list[Entry]:
        with os.scandir(long_path(path)) as it:
            return [Entry(e.name, e.is_dir(follow_symlinks=False)) for e in it]


def join(*parts: str) -> str:
    return "\\".join(p.rstrip("\\") for p in parts)


def split(path: str) -> tuple[str, str]:
    parent, _, name = path.rstrip("\\").rpartition("\\")
    return parent, name


# --- the answer -------------------------------------------------------------------------------------

class Refusal(Exception):
    """Why the folder is not entered — shown to the operator as it is.  Nothing was changed."""

    everyone = False              # it is about this folder: the next one may be entered


class Trouble(Refusal):
    """Not the folder's fault: the network, the share, the counter of numbers, the CRM.  The next one would get the same
    answer, so folders that wait for their turn are not tried."""

    everyone = True


@dataclass
class Location:
    root: str                     # the main CtP folder it is in (as in the settings)
    day_path: str                 # <root>\<year>\<month>\<day>
    day: datetime.date
    path: str                     # the order folder
    name: str                     # its name
    done: bool = False            # in the day's ГОТОВ or НА МАШИНАХ: entered before, F9 compares it with the CRM


@dataclass
class Pdf:
    name: str                     # as on disk now
    plates: int
    format: Format
    client: str
    order_id: str | None = None   # the number in its (id_NNNNN_NN)
    number: int | None = None     # NN
    copy: bool = False            # «… — копия.pdf»
    new_name: str = ""            # with the order number (the same if it has one)


@dataclass
class Order:
    location: Location
    signed: int                   # N of «N pl»
    order_id: str | None          # the folder's (id_NNNNN); None: F9 gives it one
    pdf_folder: str               # the PDF folder's name as on disk
    pdfs: list[Pdf]               # in the order of the «Причина»: by NN, then the ones F9 numbers
    plates: int
    format: Format
    burn: bool                    # «обжиг»: a second CRM row
    client: str
    notes: list[str] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.location.path

    @property
    def name(self) -> str:
        return self.location.name


def _norm_root(root: str) -> str:
    return root.strip().rstrip("\\").replace("/", "\\")


def main_folder(root: str) -> str:
    """The main CtP folder of a folder set in the settings.  Operators pick the folder they work in —
    the year («…\\2026»), its month («…\\2026\\ДЕКАБРЬ») or a day («…\\2026\\ДЕКАБРЬ\\7.12.26»); the main
    folder is the one above the year, so that the next month and the next year are in it too."""
    names = root.split("\\")
    for back, looks_right in ((1, lambda rest: True),
                              (2, lambda rest: month_of(rest[0]) is not None),
                              (3, lambda rest: month_of(rest[0]) is not None and DAY.match(rest[1].strip()))):
        above = "\\".join(names[:-back])
        if len(names) > back and above.strip("\\") and YEAR.match(names[-back].strip()) \
                and looks_right(names[-back + 1:]):
            return above
    return root


def main_folders(roots: Iterable[str]) -> list[str]:
    """The main CtP folders of the settings."""
    return [main_folder(_norm_root(root)) for root in roots if root and root.strip()]


def locate(path: str, roots: Iterable[str]) -> Location:
    """Where the selected folder is; Refusal unless it is an order folder in the root of a day, or in the
    day's ГОТОВ / ГОТОВ\\НА МАШИНАХ (``done``)."""
    path = path.rstrip("\\")
    roots = main_folders(roots)
    if not roots:
        raise Refusal("Не задана основная папка CtP: укажите её в настройках Switcher (страница «Внести в CRM»).")
    for root in roots:
        prefix = root.casefold() + "\\"
        if not path.casefold().startswith(prefix):
            continue
        parts = path[len(prefix):].split("\\")
        if len(parts) < 4:
            raise Refusal("Это папка года, месяца или дня. Выделите саму папку заказа.")
        year, _month, day_name = parts[:3]
        rest = parts[3:]
        m = DAY.match(day_name.strip())
        if not YEAR.match(year.strip()) or not m:
            raise Refusal(f"Папка заказа должна лежать в папке дня (<год>\\<месяц>\\<день>), а здесь «{day_name}».")
        try:
            day = datetime.date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            raise Refusal(f"Не понял дату папки дня «{day_name}».") from None
        day_path = join(root, *parts[:3])
        if NOT_DONE.match(rest[0]):
            if len(rest) == 2:
                raise Refusal("Папка в «НЕ ГОТОВ» — не вносится.")
            raise Refusal("Выделите саму папку заказа.")
        done = bool(GROUP.match(rest[0]))
        if done:
            rest = rest[1:]
            if rest and ON_PRESS.match(rest[0]):
                rest = rest[1:]
        if len(rest) != 1 or GROUP.match(rest[0]):
            raise Refusal("Выделите саму папку заказа (это подпапка заказа или папка с заказами).")
        return Location(root, day_path, day, path, rest[0], done)
    raise Refusal("Работаю только внутри основной папки CtP (она задана в настройках Switcher).")


def read_order(path: str, roots: Iterable[str], disk: Disk, today: datetime.date | None = None,
               copies: str = "count", past_days: bool = False) -> Order:
    """Everything F9 needs to know about the order folder ``path``; raises Refusal.

    ``copies``: "count" — a «— копия» file is one more set (as F8 counts it), "refuse" — not entered.
    ``past_days``: enter folders of other days too (the CRM dates the row today).  A folder in ГОТОВ is read
    whatever its day: comparing it with the CRM changes nothing (ctp_enter checks the day before entering)."""
    loc = locate(path, roots)
    name = loc.name
    signed = SIGNATURE.search(name.rstrip())
    if not signed:
        raise Refusal("В имени папки нет подписи «N pl»: сначала посчитайте пластины (F8).")
    today = today or datetime.date.today()
    if loc.day != today and not past_days and not loc.done:
        raise Refusal(f"Папка не сегодняшнего дня ({loc.day:%d.%m.%Y}). CRM поставит строке сегодняшнюю дату, "
                      "поэтому такие папки вносятся руками (или включите это в настройках).")
    if CANCELLED.search(name):
        raise Refusal("В имени папки «отмена» — не вношу.")
    if REDO.search(name):
        raise Refusal("Перевывод или брак: такие папки вносят руками (на предприятие перевывода или брака).")
    folder_id = FOLDER_ID.search(name)
    order_id = folder_id.group(1) if folder_id else None

    try:
        items = disk.list(path)
    except OSError as e:
        raise Refusal(f"Не могу прочитать папку: {e.strerror or e}") from None
    dirs = [e.name for e in items if e.is_dir]
    if len(dirs) != 1 or dirs[0].strip().casefold() != "pdf":
        if not dirs:
            raise Refusal("В папке заказа нет папки «PDF».")
        if len(dirs) > 1:
            raise Refusal(f"В папке заказа должна быть одна папка «PDF», а их {len(dirs)}: "
                          + ", ".join(f"«{d}»" for d in sorted(dirs)) + ".")
        raise Refusal(f"В папке заказа должна быть папка «PDF», а здесь «{dirs[0]}».")
    tagged = [e.name for e in items if not e.is_dir and e.name.lower().endswith(".pdf") and ID_TAG.search(e.name)]
    if tagged:
        raise Refusal(f"PDF с номером лежит в самой папке заказа, а не в «PDF»: «{tagged[0]}».")
    pdf_folder = dirs[0]
    try:
        inside = disk.list(join(path, pdf_folder))
    except OSError as e:
        raise Refusal(f"Не могу прочитать папку «PDF»: {e.strerror or e}") from None
    if any(e.is_dir for e in inside):
        raise Refusal("В папке «PDF» есть другие папки.")
    other = sorted(e.name for e in inside if not e.name.lower().endswith(".pdf") and e.name.casefold() not in JUNK)
    if other:
        raise Refusal(f"В папке «PDF» есть не только PDF: «{other[0]}».")
    names = [e.name for e in inside if e.name.lower().endswith(".pdf")]
    if not names:
        raise Refusal("В папке «PDF» нет PDF.")

    pdfs = [_read_pdf(n, copies) for n in names]
    _check_numbers(pdfs, order_id)
    numbered = sorted((p for p in pdfs if p.number is not None), key=lambda p: p.number)
    fresh = sorted((p for p in pdfs if p.number is None), key=lambda p: f7_order(p.name))
    pdfs = numbered + fresh

    formats = {p.format for p in pdfs}
    if len(formats) > 1:
        raise Refusal("В папке PDF разных форматов: " + ", ".join(sorted({file_head(p.name) for p in pdfs})) + ".")
    plates = sum(p.plates for p in pdfs)
    if plates != int(signed.group(1)):
        beside = [e.name for e in items if e.name.lower().endswith(".pdf") and PLATE_NAME.match(e.name)]
        why = ""                                               # F8 counts some files otherwise (ctp_plates.count)
        if numbered and fresh:
            before = {unnumbered(p.name) for p in numbered}
            old = [p for p in fresh if unnumbered(p.name) in before] or fresh
            why = f" «{old[0].name}» здесь без номера, а у остальных он есть: если это старый файл, уберите его из «PDF»."
        elif beside and not numbered:
            why = f" F8 считает и «{beside[0]}» рядом с папкой «PDF»: перенесите его в «PDF» или уберите."
        raise Refusal(f"По файлам {plates} пл., в имени папки {signed.group(1)} — пересчитайте (F8).{why}")
    notes = []
    copies_found = [p for p in pdfs if p.copy]
    if copies_found:
        notes.append("учтена копия" if len(copies_found) == 1 else f"учтены копии ({len(copies_found)})")
    burn = has_burn(name) or any(has_burn(p.name) for p in pdfs)
    client = next((p.client for p in pdfs if p.client), "")
    order = Order(loc, int(signed.group(1)), order_id, pdf_folder, pdfs, plates, pdfs[0].format, burn, client, notes)
    if order_id:
        number_pdfs(order, order_id)                           # names with the number it already has
    return order


def _read_pdf(name: str, copies: str) -> Pdf:
    if name.startswith("-"):
        raise Refusal(f"Имя PDF начинается с «-» (похоже на дубль): «{name}».")
    if CANCELLED.search(name):
        raise Refusal(f"В имени PDF «отмена»: «{name}». Уберите этот файл из папки заказа, пересчитайте пластины "
                      "(F8) и нажмите ещё раз.")
    if PART.search(name):
        raise Refusal(f"Файл разбит на части (_Part1 / _Часть1): «{name}». Такие папки вносят руками.")
    copy = bool(COPY.search(name))
    if copy and copies == "refuse":
        raise Refusal(f"В папке «— копия»: «{name}». Такие папки вносят руками (или измените это в настройках).")
    head = file_head(name)
    fmt = parse_format(head)
    if fmt is None:
        raise Refusal(f"Лишняя цифра в размере или незнакомый формат «{head}»: «{name}».")
    plates = plates_of(name)
    if not plates:
        raise Refusal(f"Не понял число пластин в имени PDF: «{name}».")
    tag = ID_TAG.search(name)
    order_id = number = None
    if tag:
        if not PDF_ID.search(name) or len(ID_TAG.findall(name)) > 1:
            raise Refusal(f"Непонятный номер в имени PDF: «{name}».")
        order_id, number = tag.group(1), int(tag.group(2))
    return Pdf(name, plates, fmt, client_of_file(name), order_id, number, copy, name)


def unnumbered(name: str) -> str:
    """A PDF's name as it was before the order got its number, to compare: spaces and the case do not matter."""
    return ID_TAG.sub("", name.lower()).replace(" ", "")


def _check_numbers(pdfs: list[Pdf], order_id: str | None) -> None:
    if order_id is None:
        tagged = [p for p in pdfs if p.order_id]
        if tagged:
            raise Refusal(f"У папки нет номера, а у PDF есть (id_{tagged[0].order_id}): «{tagged[0].name}».")
        return
    alien = [p for p in pdfs if p.order_id and p.order_id != order_id]
    if alien:
        raise Refusal(f"Номер у PDF не тот, что у папки (id_{order_id}): «{alien[0].name}».")
    seen: set[int] = set()
    for p in pdfs:
        if p.number is not None:
            if p.number in seen:
                raise Refusal(f"Два PDF с одним номером _{p.number:02d}: «{p.name}».")
            seen.add(p.number)


def f7_order(name: str) -> str:
    """The order F7 numbers PDFs in: the order of names in the folder (NTFS sorts them by upper case)."""
    return name.upper()


# --- names with the order number (F7) ---------------------------------------------------------------

MAX_NAME = 255


def folder_with_id(name: str, order_id: str) -> str:
    """F7's InsertIdBeforeLastDigitRun: «Acme     4 pl» → «Acme   (id_63215)     4 pl»."""
    m = re.search(r"\d+(?=\D*$)", name)
    if not m:
        raise Refusal(f"В имени папки нет числа, перед которым ставится номер: «{name}».")
    return f"{name[:m.start()].strip()}   (id_{order_id})     {name[m.start():]}"


def pdf_with_id(name: str, order_id: str, number: int) -> str:
    """«745-605_4_x_y.pdf» → «745-605_4_x_y (id_63215_01).pdf»."""
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    tag = f"(id_{order_id}_{number:02d})"
    new = f"{stem} {tag}" if stem else tag
    return f"{new}.{ext}" if ext else new


def number_pdfs(order: Order, order_id: str) -> None:
    """Give the PDFs without a number theirs (``new_name``): the folder's number, NN after the highest
    one already there, in F7's order.  Refusal if a name would be longer than Windows allows."""
    last = max((p.number for p in order.pdfs if p.number is not None), default=0)
    for p in order.pdfs:
        if p.number is None:
            last += 1
            p.new_name = pdf_with_id(p.name, order_id, last)
        else:
            p.new_name = p.name
        if len(p.new_name) > MAX_NAME:
            raise Refusal(f"Имя PDF с номером длиннее {MAX_NAME} символов — Windows его не примет: «{p.name}».")


def reason(order: Order) -> str:
    """The CRM's «Причина»: the PDF names with numbers, joined by a line with « +»."""
    return "\n +\n".join(p.new_name for p in order.pdfs)


# --- the CRM row ------------------------------------------------------------------------------------

PRODUCT = re.compile(r"^\s*(\d+)\s*[xх×]\s*(\d+)\s*-\s*(\d+[.,]\d+)")
BURN_PRODUCT = re.compile(r"обжиг", re.IGNORECASE)


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    price_cash: str = ""          # Н
    price_listing: str = ""       # П

    @property
    def option(self) -> str:
        """What the form sends as ``product_name``: «<id>@<цена Н>@<цена П>»."""
        return f"{self.id}@{self.price_cash}@{self.price_listing}"


def product_format(name: str) -> Format | None:
    """«745 x 605 - 0.30-/10.08.2026» → 745×605 at 0.30; other products (burning, chemistry,
    «Offset Plastina… 745 x 605», sold empty) → None."""
    m = PRODUCT.match(name)
    return Format(int(m.group(1)), int(m.group(2)), m.group(3).replace(",", ".")) if m else None


def table_get(table: dict[str, str], *keys: str) -> str | None:
    folded = {k.strip().casefold(): v for k, v in table.items()}
    for key in keys:
        value = folded.get(key.casefold())
        if value and value.strip():
            return value.strip()
    return None


def plate_product(fmt: Format, head: str, table: dict[str, str], products: list[Product]) -> Product:
    """The CRM product for plates of this format: the settings' table «начало имени → продукция» first,
    else the CRM's own list by «W x H - thickness» (either way round).  Refusal if it is not certain."""
    wanted = fmt
    mapped = table_get(table, head, fmt.sizes, f"{fmt.height}-{fmt.width}")
    if mapped:
        wanted = product_format(mapped)
        if wanted is None:
            raise Refusal(f"В настройках у формата «{head}» продукция «{mapped}» — не понял её размер.")
    sizes = ((wanted.width, wanted.height), (wanted.height, wanted.width))
    found = []
    for p in products:
        f = product_format(p.name)
        if f and (f.width, f.height) in sizes and (wanted.thickness is None or f.thickness == wanted.thickness):
            found.append((p, f))
    if not found:
        raise Refusal(f"Нет продукции для формата «{head}» ({wanted}) в списке CRM: добавьте формат в настройках Switcher.")
    if len(found) > 1:
        raise Refusal(f"Для формата «{head}» в CRM несколько продукций ("
                      + ", ".join(p.name for p, _ in found[:4])
                      + "): укажите нужную в настройках Switcher (таблица «начало имени → продукция»).")
    return found[0][0]


def _letters(text: str) -> str:
    """Burning classes are typed in either alphabet: А1/A1, В0/B0."""
    return text.strip().upper().translate(str.maketrans("ABEKMHOPCTX", "АВЕКМНОРСТХ"))


def burn_class(fmt: Format, head: str, table: dict[str, str]) -> str:
    """The burning class of a format (А1, А2, А3, В0) from the settings; Refusal if it is not there —
    before anything is entered, so that half an order is never entered."""
    value = table_get(table, head, fmt.sizes, f"{fmt.height}-{fmt.width}")
    if not value:
        raise Refusal(f"Обжиг: нет класса обжига для формата «{fmt.sizes}» — добавьте его в настройках Switcher.")
    return _letters(value)


def burn_class_of(product: str) -> str:
    """The class a burning product is for: «обжиг офсет. форм А1» → «А1»."""
    return (_letters(product).split() or [""])[-1]


def burn_product(cls: str, products: list[Product]) -> Product:
    found = [p for p in products if BURN_PRODUCT.search(p.name) and _letters(p.name).endswith(" " + cls)]
    if len(found) != 1:
        raise Refusal(f"Обжиг: в списке CRM {'нет' if not found else 'несколько'} продукции «обжиг … {cls}».")
    return found[0]


def company_from_table(client: str, table: dict[str, str]) -> str | None:
    """The settings' table «заказчик → предприятие» (it comes before anything else)."""
    key = client_key(client)
    if not key:
        return None
    for k, v in table.items():
        if client_key(k) == key and v.strip():
            return v.strip()
    return None
