"""«Подсчёт пластин» (F8 in Explorer and RustyFiles): how many plates an order folder makes, by the names of its PDFs,
and the folder signed with them: «Acme   (id_42262)» → «Acme   (id_42262)     31 pl».

It takes the place of the shop's AutoHotkey script («Лучше сделай всё в Switcher без зависимости от ahk»), so the rules
and the words are that script's; the owner checked them on 4387 folders signed by hand.  Where it goes another way:
parts of one PDF stay one file when F7 or F9 has numbered them, a name with no number or 0 for the plates is asked about,
a CorelDRAW file lying in the folder of a day does not make its orders «folders inside an order», and a PDF put into an
order that has its numbers already is asked about: the script left it out, and then F9 found more plates than were signed.

Pure: folders are read through a :class:`ctp.Disk` and renamed through :class:`ctp_number.Files`.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from . import ctp
from .ctp import Refusal, join, split
from .ctp_number import MAX_NAME, Files, why

GAP, SUFFIX = "     ", " pl"
ORDER_DEPTH = 4                      # <main>\<year>\<month>\<day>\<order>: nothing above is ever signed
HAS_ID = re.compile(r"^(.*\(id_\d+\))(.*)$", re.DOTALL)
# after the number of the order the signature is a number and a short word at the very end («8 pl», «8 зд», «4 p[l»):
# the operator's notes before it («3 стр К») stay
AFTER_ID = re.compile(r"\s*\d+\s*(?:[^\s\d]{1,5}|[^\s\d] [^\s\d])$")
WITHOUT_ID = re.compile(r"\s+\d+\s*(?:pl|зд)$", re.IGNORECASE)
AN_ORDER = re.compile(r"\(id_|\s\d+\s*(?:pl|зд)$", re.IGNORECASE)              # a folder that is itself an order
INSIDE_AN_ORDER = {"pdf", "df", "podf", "pdsf", "opd", "зва", "tif", "tiff"}   # «PDF» as it gets typed, and «TIFF»
PART = re.compile(r"_(?:часть|part)\s*\d+\s*(?=\.pdf$|\(id_)")
TRIES = (0.0, 0.7, 1.5)              # seconds before each: Windows itself holds a folder for a moment at times


@dataclass
class Found:
    """What the PDFs of a folder say."""
    counted: list[int] = field(default_factory=list)      # plates, file by file
    unknown: list[str] = field(default_factory=list)      # the number is not understood
    fresh: dict[str, int] = field(default_factory=dict)   # no order number, and others have one: new files? (plates)
    lines: list[str] = field(default_factory=list)        # every PDF: its plates, or why it does not count
    orders: str = ""                                      # a folder inside that shows there are other orders here

    @property
    def plates(self) -> int:
        return sum(self.counted)

    def sum(self) -> str:
        """«(5 + 4)», what the number is made of."""
        if len(self.counted) > 6:
            return f"({len(self.counted)} PDF)"
        return f"({' + '.join(map(str, self.counted))})" if len(self.counted) > 1 else ""


@dataclass
class Look:
    """A folder looked at; nothing is changed yet."""
    path: str
    name: str
    found: Found = field(default_factory=Found)
    problem: str = ""                                     # why it can't be signed
    new_name: str = ""                                    # its name with the signature

    @property
    def signed(self) -> bool:
        """It has this signature already («23 PL» is «23 pl»)."""
        return self.new_name.casefold() == self.name.casefold()

    def question(self) -> str:
        found = self.found
        return (f"«{self.name}»: {found.plates} pl по {len(found.counted)} PDF. Не понял число пластин здесь — эти PDF не "
                f"посчитаны:\n{_some(found.unknown)}\nВсё равно подписать папку?")

    def new_files(self) -> str:
        found = self.found
        return (f"«{self.name}»: у этих PDF нет номера, а у остальных он есть:\n{_some(list(found.fresh))}\nЭто новые файлы? "
                f"С ними будет {found.plates + sum(found.fresh.values())} pl, без них — {found.plates} pl.")

    def explain(self) -> str:
        """Shift+F8: how it is counted."""
        if self.problem:
            return self.problem
        return "\n".join([f"«{self.name}»", *self.found.lines, f"Итого {self.found.plates} pl  →  «{self.new_name}»"])


def look(path: str, roots: Iterable[str], disk: ctp.Disk, is_folder: Callable[[str], bool],
         network_path: Callable[[str], str] = str, new_files: bool = False) -> Look:
    """The folder and what F8 makes of it.  ``path``: as the window has it («Z:\\…»), so that it sees the new name;
    ``new_files``: see ``count``."""
    name = split(path)[1]
    seen = Look(path, name)
    try:
        seen.problem = _not_an_order(path, _depth(network_path(path), roots), disk, is_folder)
        found = seen.found = Found() if seen.problem else count(path, disk, new_files)
    except Refusal as refusal:
        seen.problem = f"«{name}» — {refusal}"
    if seen.problem:
        return seen
    if found.orders:
        seen.problem = (f"«{name}» — не трогаю: внутри лежат другие заказы («{found.orders}»). Выделите сами папки "
                        "заказов, можно сразу несколько.")
    elif not found.counted:
        reason = "не понял число пластин в имени PDF:" if found.unknown \
            else "нет PDF, где после размеров стоит число пластин (525-459_4_…)."
        seen.problem = "\n".join([f"«{name}» — {reason}", *found.lines])
    else:
        seen.new_name = signed(name, found.plates)
        if len(seen.new_name) > MAX_NAME:
            seen.problem = f"«{name}» — имя с подписью длиннее {MAX_NAME} символов, Windows его не примет. Сократите его."
    return seen


def _not_an_order(path: str, depth: int, disk: ctp.Disk, is_folder: Callable[[str], bool]) -> str:
    parent, name = split(path)
    if not is_folder(path):
        return f"«{name}» — это не папка."
    if depth < 0:
        return f"«{name}» — не трогаю: работаю только внутри основной папки CtP (она задана в настройках Switcher)."
    if depth < ORDER_DEPTH:
        return f"«{name}» — не трогаю: это папка года, месяца или дня, а не заказа."
    if ctp.GROUP.match(name):
        return f"«{name}» — не трогаю: это папка с заказами. Выделите сами папки заказов, можно сразу несколько."
    if _inside_an_order(name, parent, disk):
        return f"«{name}» — это подпапка заказа. Выделите саму папку заказа."
    return ""


def _depth(path: str, roots: Iterable[str]) -> int:
    """How deep in a main CtP folder: 0 — that folder itself, -1 — not in one."""
    for root in ctp.main_folders(roots):
        if (path + "\\").casefold().startswith(root.casefold() + "\\"):
            return len([part for part in path[len(root):].split("\\") if part])
    return -1


def _inside_an_order(name: str, parent: str, disk: ctp.Disk) -> bool:
    above = split(parent)[1]
    if re.search(r"\(id_\d+\)", above) or re.sub(r"[^a-zа-яё]", "", name.lower()) in INSIDE_AN_ORDER:
        return True
    if ctp.DAY.match(above.strip()) or ctp.GROUP.match(above):
        return False                                      # the folder of orders itself, whatever else lies in it
    return any(not item.is_dir and item.name.lower().endswith(".cdr") for item in _list(parent, disk))


def _list(path: str, disk: ctp.Disk) -> list[ctp.Entry]:
    try:
        return disk.list(path)
    except OSError as exc:
        raise Refusal(f"не могу прочитать папку «{split(path)[1]}»: {exc.strerror or exc}.") from None


def count(path: str, disk: ctp.Disk, new_files: bool = False) -> Found:
    """The PDFs of the order folder and of the folders in it («PDF»).  Deeper ones, or CorelDRAW files in a folder
    inside, mean that there are orders in it.

    When some PDFs have the order's number, only those count: one without it is the same file before it was numbered.
    One that none of them was called like, in the same folder, may be new; ``new_files``: it is, and counts."""
    found, pdfs, seen = Found(), [], set()                # pdfs: (name, what stands for the plates, its folder)
    found.orders = _scan(path, disk, 1, "", found, pdfs, seen)
    if found.orders:
        return found
    numbered = [(folder, ctp.unnumbered(name)) for name, _, folder in pdfs if _has_number(name)]
    folders, before = {folder for folder, _ in numbered}, {name for _, name in numbered}
    for name, token, folder in pdfs:
        plates = ctp.token_value(token)
        if numbered and not _has_number(name):
            if folder not in folders or ctp.unnumbered(name) in before:
                found.lines.append(f"     —   {name}   (без id — это тот же PDF)")
                continue
            if not new_files:
                found.fresh[name] = plates or 0
                found.lines.append(f"     ?   {name}   (без id, а у других он есть: новый файл?)")
                continue
        if plates:
            found.counted.append(plates)
            found.lines.append(f"{plates:6}   {name}")
        else:
            found.unknown.append(name)
            found.lines.append(f"     ?   {name}   (не понял «{token}»)")
    return found


def _has_number(name: str) -> bool:
    return "(id_" in name.lower()


def _scan(path: str, disk: ctp.Disk, depth: int, top: str, found: Found, pdfs: list, seen: set[str]) -> str:
    for item in _list(path, disk):
        name, here = item.name, top or item.name
        if item.is_dir:
            if depth == 1 and AN_ORDER.search(name):
                return name
            inside = _scan(join(path, name), disk, depth + 1, here, found, pdfs, seen) if depth < 3 else ""
            if inside:
                return inside
            continue
        kind = name.lower().rpartition(".")[2]
        if kind == "cdr" and depth >= 2 or kind == "pdf" and depth >= 3:
            return here
        if kind != "pdf":
            continue
        plate = ctp.PLATE_NAME.match(name)
        if not plate:
            found.lines.append(f"     —   {name}   (нет размеров в начале — не форма)")
            continue
        whole = PART.sub("", name.lower())
        key = ctp.unnumbered(whole) if whole != name.lower() else whole
        if key in seen:
            found.lines.append(f"     —   {name}   (часть того же PDF)")
            continue
        seen.add(key)
        pdfs.append((name, plate.group(1), path))
    return ""


def signed(name: str, plates: int) -> str:
    """«Имя» → «Имя     8 pl»; an old signature is replaced."""
    with_id = HAS_ID.match(name)
    base = with_id.group(1) + AFTER_ID.sub("", with_id.group(2)) if with_id else WITHOUT_ID.sub("", name)
    return f"{base.rstrip()}{GAP}{plates}{SUFFIX}"


def sign(seen: Look, files: Files, sleep: Callable[[float], None] = time.sleep) -> str:
    """The folder gets its signature; its new path.  Refusal if Windows does not rename it."""
    new = join(split(seen.path)[0], seen.new_name)
    if files.exists(new):
        raise Refusal(f"«{seen.name}» — рядом уже есть папка «{seen.new_name}».")
    reason = ""
    for wait in TRIES:
        sleep(wait)
        try:
            files.rename(seen.path, new)
            return new
        except OSError as exc:
            reason = why(exc)
    raise Refusal(f"«{seen.name}» — Windows не дал переименовать ({reason}). Скорее всего, открыт файл из этой папки "
                  "(Acrobat, Corel…): закройте его и нажмите F8 ещё раз.")


def _some(names: list[str]) -> str:
    return "\n".join([f"• {name}" for name in names[:10]] + ([f"… и ещё {len(names) - 10}"] if len(names) > 10 else []))
