"""F9 on a folder entered before (in ГОТОВ or НА МАШИНАХ): what the CRM has against what it holds now.

The owner (24.12.2026): a client cancels one job of several, the operator takes its PDF out and counts the
plates again (F8) — «чтобы … сверялось с программой и заносило заново, если id повторяется, а количество
поменялось … Может название файлов поменяться и количество тоже».

A changed order keeps its row: Switcher puts the folder's number and file names into it on the CRM's page
«Изменить услугу», as an operator does (the owner, the same day: «Операторы не имеют права удалять, они могут
только менять существующее»).  A second row beside the first would charge the company twice, so nothing is
added while the order has one.  What an operator has to decide is left to him: several rows, another size of
plate, burning for a part of the plates.  A row only a director can delete.

And only an order the CRM has seen is entered from ГОТОВ: one without a row there may have been entered in a
way Switcher can't recognise.

Order numbers repeat (the counter began again; one number was on two folders), so a row is the folder's own
by the journal (this PC entered it), by a PDF name, or — all the names may have changed — by the client in them;
but not when its files lie in another folder with this number (an old folder copied for a new order).

A folder with a number in the root of its day is compared the same way before it is entered: brought back
there with other PDFs in it, it was entered a second time (its names were not in the CRM).

Nothing here changes anything: ctp_enter does the entering, Shift+F9 shows ``Check.text``.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import ctp
from .ctp import Format, Order, Refusal
from .ctp_reader import CrmRow, client_words, reason_files

PLATES, BURN = "пластины", "обжиг"
SAME = "same"                 # the CRM has as many as the folder
CHANGED = "changed"           # it has another number (or another size of plate): to be put right there
MISSING = "missing"           # it has none: to be entered
LEFT = "left"                 # it has another number and that is the operator's doing: only told
FIX_IN_CRM = "Исправить в CRM"
SAME_ORDER = "Тот же заказ, исправить"      # the same, when not one file name is the CRM's
ENTER_AGAIN = "Внести заново"
NAMES_SHOWN = 12


def count(row: CrmRow) -> int | float:
    """How many pieces a CRM row is for."""
    try:
        value = float(row.quantity.replace(" ", "").replace(",", "."))
    except ValueError:
        raise Refusal(f"Не понял количество в строке CRM №{row.id}: «{row.quantity}».") from None
    return int(value) if value.is_integer() else value


def _names(order: Order) -> list[str]:
    """The folder's PDF names, with the numbers they have or will get."""
    return [p.new_name.casefold() for p in order.pdfs]


def _has(row: CrmRow, names: Iterable[str]) -> bool:
    """One of these file names is in the row's «Причина»."""
    reason = row.reason.casefold()
    return any(name in reason for name in names)


def _numbers(rows: Iterable[CrmRow]) -> str:
    return " и ".join(f"№{r.id}" for r in rows)


def _clients(names: Iterable[str]) -> set:
    """The clients in file names, as typed (case and spaces aside) and in the common spelling."""
    found: set = set()
    for name in names:
        client = ctp.client_of_file(name)
        found |= {ctp.client_key(client), client_words(client)}
    return found - {"", ()}


def _formats(rows: Iterable[CrmRow]) -> set[Format]:
    """The plate sizes in the file names of these rows.  Not the rows' products: an operator may have chosen
    one by hand, and that is no change of the order."""
    heads = {ctp.file_head(name) for row in rows for name in reason_files(row.reason)}
    return {f for f in map(ctp.parse_format, heads) if f}


@dataclass
class Part:
    """Plates, or their burning: the CRM's rows of the order against the folder."""
    what: str
    want: int                                     # how many the folder has now (burning: 0 — none)
    rows: list[CrmRow]                            # in the CRM
    deleted: CrmRow | None                        # the last one Switcher entered and the CRM has no more
    state: str = ""                               # "" — none there and none wanted
    resized: set[Format] = field(default_factory=set)     # the sizes in the CRM when they are not the folder's

    @property
    def have(self) -> int | float:
        return sum(count(r) for r in self.rows)

    def line(self, size: Format) -> str:
        now = f"в папке {self.want} шт" if self.want else "в папке обжига нет"
        if self.state == SAME:
            return f"{self.what}: {self.want} шт — то же самое"
        if self.state == MISSING:
            was = f"строку удалили (было {count(self.deleted)} шт)" if self.deleted else "нет"
            return f"{self.what}: в CRM {was}, {now}"
        line = f"{self.what}: в CRM {self.have} шт, {now}"
        if self.resized and self.want:
            line += f"; формат в CRM {', '.join(sorted(f.sizes for f in self.resized))}, в папке {size.sizes}"
        return line


@dataclass
class Check:
    """The answer of the comparison."""
    order: Order
    plates: Part
    burn: Part
    own: list[CrmRow]                             # the order's rows in the CRM
    deleted: list[CrmRow]                         # … and those that are there no more, the oldest first
    others: list[CrmRow]                          # in the CRM: the number and client, other files — another order?
    foreign: list[CrmRow]                         # in the CRM: the number, another client — another order
    lost: list[str]                               # names the CRM has and the folder has not
    added: list[str]                              # … and the other way round
    guessed: bool = False                         # some of its rows are known by the client only …
    renamed: bool = False                         # … the plates' among them: not one name in common
    twins: list[str] = field(default_factory=list)        # renamed: other folders this row may be of
    may_enter: bool = True                        # False: a folder of another day, and the settings say no

    @property
    def parts(self) -> list[Part]:
        return [p for p in (self.plates, self.burn) if p.state]

    @property
    def known(self) -> bool:
        """The CRM has seen this order."""
        return bool(self.own or self.deleted)

    @property
    def stale(self) -> list[CrmRow]:
        """The rows with another number than the folder."""
        return [r for p in self.parts if p.state == CHANGED for r in p.rows]

    @property
    def fix(self) -> list[tuple[CrmRow, int]]:
        """The rows Switcher can put right, each with the number it gets: the plates' only row, and the
        burning's if it goes with the plates.  [] — nothing to put right, or it is for an operator."""
        if len(self.plates.rows) != 1 or self.plates.resized or not (self.stale or self.lost or self.added):
            return []
        if self.twins:                    # it may be the other folder's row
            return []
        with_it = len(self.burn.rows) == 1 and self.burn.want and self.burn.state in (SAME, CHANGED)
        return [(p.rows[0], p.want) for p in ([self.plates, self.burn] if with_it else [self.plates])]

    @property
    def by_hand(self) -> bool:
        """The files are the ones the CRM has, only the quantity is not theirs: an operator typed it so."""
        return bool(self.stale) and not self.lost and not self.added

    @property
    def missing(self) -> list[Part]:
        """What is to be entered."""
        return [p for p in self.parts if p.state == MISSING]

    @property
    def base(self) -> CrmRow:
        """The row whose company and Н/П the new ones get: it is the same order."""
        return (self.own or self.deleted)[-1]

    @property
    def twin(self) -> bool:
        """What was deleted in the CRM is what the folder still holds: a cancelled order, or a slip?"""
        return any(p.deleted and count(p.deleted) == p.want
                   and (_formats([p.deleted]) or {self.order.format}) == {self.order.format} for p in self.missing)

    @property
    def never(self) -> list[Part]:
        """What the CRM never had, while it has the rest of the order (plates entered without burning)."""
        return [p for p in self.missing if not p.deleted] if self.own else []

    @property
    def strangers(self) -> list[CrmRow]:
        """Rows in the CRM with this number that were not counted as the order's.  When it has none of its
        own there, any of them may be the order entered again by hand under other names."""
        return self.others if self.own else self.others + self.foreign

    @property
    def in_the_way(self) -> bool:
        """In the root of the day: what the CRM has keeps the folder from being entered as it is."""
        return bool(self.stale or self.guessed or self.others and self.missing)

    def doubt(self, half: bool = False) -> bool:
        """Nothing is in the way of entering, but an operator has to say that it is right.  ``half``: F9 was
        entering the order and stopped half way, so what the CRM never had is just what is left."""
        return bool(self.missing) and bool(self.twin or self.strangers or self.never and not half)

    @property
    def button(self) -> str:
        """What the window's button says."""
        if self.fix:
            return SAME_ORDER if self.renamed else FIX_IN_CRM
        return f"Внести {self.never[0].what}" if self.never and len(self.missing) == 1 else ENTER_AGAIN

    # -- what the operator reads -----------------------------------------------------------------------

    def tip(self) -> str:
        """Nothing changed: the tip at the cursor."""
        size = self.plates.rows[0].product.split(" - ")[0].strip()
        what = f"{self.plates.want} шт" + (" + обжиг" if self.burn.rows else "")
        return f"id_{self.order.order_id} · в CRM то же самое: {self.base.company} · {size} · {what}. Не вношу"

    @property
    def plain(self) -> bool:
        """The CRM has exactly what the folder holds: a tip is enough."""
        return (bool(self.own) and all(p.state == SAME for p in self.parts)
                and not (self.lost or self.added or self.others))

    def _title(self) -> str:
        if not self.known:
            return f"В CRM нет строки этого заказа (id_{self.order.order_id})."
        if self.stale:
            return "Количество в CRM не то, что в папке." if self.by_hand else "Заказ изменился после внесения в CRM."
        if self.never:
            return f"В CRM нет строки «{self.never[0].what}» этого заказа."
        if self.twin:
            return "Строку этого заказа в CRM удалили, а в папке столько же, сколько было."
        if self.missing:
            return "Строку этого заказа в CRM удалили, а заказ изменился."
        if self.plain:
            return "В CRM то же самое, вносить нечего."
        if self.lost or self.added:
            return f"Количество в CRM то же — {self.plates.want} шт, поменялись только имена файлов."
        return f"Количество в CRM то же — {self.plates.want} шт."

    def _rows(self) -> list[str]:
        lines = []
        for title, rows in (("В CRM сейчас:", self.own), ("Было в CRM, теперь нет:", [] if self.own and not self.missing
                                                          else self.deleted[-2:])):
            if rows:
                lines += ["", title] + [f"  {r.short()}" for r in rows]
        return lines

    def _warning(self) -> list[str]:
        if self.twins:
            return ["", (f"Ни одно имя файла не совпало, а папка с номером id_{self.order.order_id} есть ещё одна: "
                         f"«{self.twins[0]}». Чья это строка в CRM, Switcher не знает.")]
        if self.renamed:
            return ["", ("Ни одно имя файла не совпало: проверьте, что это тот же заказ, а не другой с таким же "
                         "номером.")]
        if self.by_hand:
            return ["", ("Файлы в CRM те же, что в папке: похоже, количество поставили руками. Если так и надо, "
                         "ничего не делайте.")]
        return []

    def _names(self) -> list[str]:
        lines = []
        there, not_there = ("Есть в CRM", "в CRM нет") if self.own else ("Было в CRM", "в CRM не было")
        for title, names in ((f"{there}, а в папке нет:", self.lost), (f"Есть в папке, а {not_there}:", self.added)):
            if names:
                lines += ["", title] + [f"  {n}" for n in names[:NAMES_SHOWN]]
                if len(names) > NAMES_SHOWN:
                    lines.append(f"  … и ещё {len(names) - NAMES_SHOWN}")
        return lines

    def _what_f9_enters(self) -> str:
        """«пластины 8 шт, обжиг 8 шт — на ACME LLC, П»."""
        payment = f", {self.base.payment}" if self.base.payment else ""
        return ", ".join(f"{p.what} {p.want} шт" for p in self.missing) + f" — на {self.base.company}{payment}"

    def _what_is_put_right(self, press: str) -> list[str]:
        rows = [row for row, _ in self.fix]
        where = f"в {'строке' if len(rows) == 1 else 'строках'} {_numbers(rows)}"
        if self.stale:
            was = count(self.stale[0])
            names = " и новые имена файлов" if self.lost or self.added else ""
            lines = [(f"{press}: {where} станет {self.plates.want} шт вместо {was}{names}. Новая строка не появится: "
                      "предприятие, Н/П, скидка и дата останутся, сумму и долг CRM пересчитает сама.")]
        else:
            lines = [f"{press}: {where} будут новые имена файлов. Количество и сумма не изменятся."]
        if self.missing:
            lines.append(f"Потом нажмите F9 ещё раз — внесётся {self._what_f9_enters()}.")
        return lines

    def _what_an_operator_puts_right(self) -> list[str]:
        """Why Switcher doesn't do it, and how it is done by hand."""
        by_hand = "В CRM это делается кнопкой «Изменить» у строки"
        if self.plates.resized:
            return [(f"Поменялся формат пластин: исправьте продукцию, количество и имена файлов руками. {by_hand} "
                     f"{_numbers(self.plates.rows)}.")]
        if len(self.plates.rows) > 1:
            return [(f"Строк-пластин у заказа {len(self.plates.rows)}, какую из них менять, Switcher не знает. "
                     f"Исправьте руками, чтобы вместе было {self.plates.want} шт. {by_hand}; удалить лишнюю может "
                     "только директор.")]
        return [(f"Исправьте руками количество обжига: {self.burn.want} шт. {by_hand} {_numbers(self.burn.rows)}. Потом "
                 f"нажмите F9 — внесётся {self._what_f9_enters()}.")]

    def _what_to_do(self, button: str) -> list[str]:
        press = f"нажмите «{button or self.button}»" if button else "нажмите F9 на этой папке"
        lines = []
        if self.fix:
            offered = "" if button else f" и в его окне «{self.button}»"
            lines += self._what_is_put_right(press[0].upper() + press[1:] + offered)
        elif self.twins:
            lines.append(f"Если заказ тот же, исправьте строку {_numbers(self.own)} в CRM руками (кнопка «Изменить»).")
        elif self.stale:
            lines += self._what_an_operator_puts_right()
        elif self.guessed and self.missing and not self.order.location.done:
            lines.append(f"Если заказ тот же, перенесите папку в «ГОТОВ» и нажмите F9 там — внесётся "
                         f"{self._what_f9_enters()}.")
        elif self.missing and not self.may_enter:
            lines.append(f"Заново внесите руками: папка от {self.order.location.day:%d.%m.%Y}, а папки прошлых дней F9 "
                         "вносит, только если в настройках включено «Вносить папки прошлых дней». Дата новой строки в "
                         "CRM в любом случае будет сегодняшняя.")
        elif self.missing:
            if self.strangers:
                lines += ["С этим номером в CRM есть ещё строка, но с другими файлами:",
                          *(f"  {r.short()}" for r in self.strangers),
                          f"Если это другой заказ, {press}. Если этот же — не вносите: он уже в CRM."]
            elif self.never:
                lines.append(f"Если {self.never[0].what} надо посчитать, {press}.")
            elif self.twin:
                lines.append(f"Если заказ отменили, ничего делать не нужно. Если его надо внести снова, {press}.")
            else:
                lines.append(f"{press[0].upper()}{press[1:]}, чтобы внести заново.")
            lines.append(f"Будет внесено: {self._what_f9_enters()}.")
        elif self.strangers:
            lines += [("С этим номером в CRM есть ещё строка того же заказчика, но с другими файлами (похоже, другой "
                       "заказ):"), *(f"  {r.short()}" for r in self.strangers)]
        if self.guessed and not (self.fix and not self.renamed):
            back = ", верните папку в корень дня" if self.order.location.done else ""
            lines.append(f"Если это другой заказ, уберите из имени папки номер «(id_{self.order.order_id})»{back} и "
                         "нажмите F9: она получит свой номер и внесётся как обычно.")
        if self.burn.rows and not self.burn.want:
            lines.append(f"Обжига в папке больше нет, а в CRM он есть: строку {_numbers(self.burn.rows)} может удалить "
                         "только директор.")
        elif self.burn.state == LEFT:
            lines.append(f"Обжиг в CRM внесён не на все пластины, Switcher его не трогает. Если это ошибка, исправьте "
                         f"строку {_numbers(self.burn.rows)} руками: в CRM кнопка «Изменить».")
        return lines

    def text(self, button: str = "") -> str:
        """The window: what differs and what to do about it.  ``button``: the window has it (F9); without —
        Shift+F9, which tells what F9 would do."""
        if not self.known:
            lines = [self._title()]
            if self.foreign:
                lines += ["", "Есть строка с этим номером, но файлы или заказчик в ней другие:"]
                lines += [f"  {r.short()}" for r in self.foreign]
            lines += ["", ("Проверьте в CRM, внесён ли заказ. Если нет, верните папку в корень дня и нажмите F9 — "
                           "внесётся как обычно.")]
            return "\n".join(lines)
        payment = f" · {self.base.payment}" if self.base.payment else ""
        lines = [self._title(), "", f"id_{self.order.order_id} · {self.base.company}{payment}"]
        lines += [f"  {p.line(self.order.format)}" for p in self.parts]
        what = self._what_to_do(button)
        return "\n".join(lines + self._rows() + self._warning() + ([""] + what if what else []) + self._names())


def compare(order: Order, rows: list[CrmRow], may_enter: bool = True, entered: Iterable[int] = ()) -> Check:
    """The folder against the CRM's rows with its number (``Reader.order_rows``).  ``entered``: the numbers of
    the rows the journal has for this folder — its own, whatever the names in them."""
    entered = set(entered)
    names = _names(order)
    clients = _clients(p.name for p in order.pdfs)
    named: list[CrmRow] = []
    alike: list[CrmRow] = []
    foreign: list[CrmRow] = []
    for row in rows:
        if row.id in entered or _has(row, names):
            named.append(row)
        elif clients & _clients(reason_files(row.reason)):
            alike.append(row)
        else:
            foreign.append(row)
    own, others, guessed = [r for r in named if not r.deleted], alike, []
    # every name has changed: the client is what is left to go by.  The plates and the burning each: a change
    # that stopped half way leaves them with different names
    for burning in (False, True):
        if not any(r.burn == burning for r in named) and (order.burn or not burning):
            by_client = [r for r in others if r.burn == burning]
            own, others = own + by_client, [r for r in others if r.burn != burning]
            guessed += by_client
    own.sort(key=lambda r: r.id)
    deleted = [r for r in named if r.deleted]

    def last(burn: bool) -> CrmRow | None:
        return next((r for r in reversed(deleted) if r.burn == burn), None)

    plates = Part(PLATES, order.plates, [r for r in own if not r.burn], last(False))
    burn = Part(BURN, order.plates if order.burn else 0, [r for r in own if r.burn], last(True))
    sizes = _formats(own)
    if sizes and sizes != {order.format}:
        plates.resized = burn.resized = sizes
    if not plates.rows:
        plates.state = MISSING
    else:
        plates.state = SAME if plates.have == plates.want and not plates.resized else CHANGED
    if burn.rows:
        before = plates.have if plates.rows else count(plates.deleted) if plates.deleted else None
        if burn.have == burn.want and not burn.resized:
            burn.state = SAME
        elif burn.want and plates.state != SAME and burn.have == before:
            burn.state = CHANGED         # for all the plates, as F9 enters it: it changes with them
        else:
            burn.state = LEFT            # for a part of the plates (an operator's decision), or no burning any
                                         # more (a row only a director can delete)
    elif burn.want:
        burn.state = MISSING

    # the names in the CRM: not those of a row Switcher doesn't touch
    source = [r for part in (plates, burn) if part.state != LEFT for r in part.rows] or deleted[-1:]
    reasons = [r.reason.casefold() for r in source]
    in_crm = list(dict.fromkeys(f for r in source for f in reason_files(r.reason)))
    lost = [f for f in in_crm if not any(n in f.casefold() for n in names)]
    added = [p.new_name for p in order.pdfs if not any(p.new_name.casefold() in reason for reason in reasons)]
    return Check(order, plates, burn, own, deleted, others, foreign, lost if source else [], added if source else [],
                 guessed=bool(guessed), renamed=bool(guessed) and (not named or not guessed[0].burn),
                 may_enter=may_enter)


def _day_folders(root: str, day: datetime.date, disk: ctp.Disk) -> list[str]:
    """<root>\\<year>\\<month>\\<day> as it is spelled there."""
    found = []
    year = ctp.join(root, str(day.year))
    for month in disk.list(year):
        if month.is_dir and ctp.month_of(month.name) == day.month:
            for item in disk.list(ctp.join(year, month.name)):
                m = ctp.DAY.match(item.name.strip()) if item.is_dir else None
                if m and (int(m.group(1)), int(m.group(2)), 2000 + int(m.group(3))) == (day.day, day.month, day.year):
                    found.append(ctp.join(year, month.name, item.name))
    return found


def _other_folders(order: Order, day_path: str, disk: ctp.Disk, depth: int = 2) -> list[str]:
    """The other folders of a day with this order's number (in its root, ГОТОВ, НА МАШИНАХ, НЕ ГОТОВ)."""
    found = []
    for item in disk.list(day_path):
        path = ctp.join(day_path, item.name)
        number = ctp.FOLDER_ID.search(item.name) if item.is_dir else None
        if number and number.group(1) == order.order_id and path.casefold() != order.path.casefold():
            found.append(path)
        elif item.is_dir and depth and ctp.GROUP.match(item.name):
            found += _other_folders(order, path, disk, depth - 1)
    return found


def folders_with_the_number(order: Order, rows: list[CrmRow], disk: ctp.Disk) -> dict[str, list[str]]:
    """The other folders with this order's number, on its day and the days of these ``rows``: name → its PDFs.
    An operator copies an old folder for a new order of the client, and its number goes along."""
    days = {order.location.day}
    for row in rows:
        day = re.fullmatch(r"(\d\d)\.(\d\d)\.(\d{4})", row.date)
        if day:
            days.add(datetime.date(*map(int, reversed(day.groups()))))
    found: dict[str, list[str]] = {}
    try:
        for day in days:
            for day_path in _day_folders(order.location.root, day, disk):
                for folder in _other_folders(order, day_path, disk):
                    files = found.setdefault(ctp.split(folder)[1], [])
                    for item in disk.list(folder):
                        if item.is_dir and item.name.strip().casefold() == "pdf":
                            files += [f.name.casefold() for f in disk.list(ctp.join(folder, item.name))
                                      if f.name.lower().endswith(".pdf")]
    except FileNotFoundError:                        # moved this very moment, or a day before the share began
        pass
    except OSError as exc:
        raise Refusal(f"Не прочитать папки с номером id_{order.order_id}: {exc}") from None
    return found


def check(order: Order, reader, settings, today: datetime.date, disk: ctp.Disk, entry=None) -> Check:
    """Read the CRM and compare.  Refusal: the folder has no number, or the CRM can't be read.  ``entry``: the
    journal's (ctp_enter.Entry), if this PC entered the folder: its rows are looked for by their numbers."""
    if not order.order_id:
        raise Refusal("У папки нет номера (id_NNNNN) — значит, её не вносили. Верните её в корень дня и нажмите F9.")
    mine = entry.crm_rows if entry else []
    rows = [r for r in reader.order_rows(order.order_id, order.location.day, mine)
            if r.id not in mine or entry.made(r)]
    if entry:
        rows = sorted(rows + entry.gone({r.id for r in rows}), key=lambda r: r.id)
    unknown = [r for r in rows if r.id not in mine and not _has(r, _names(order))]
    folders = folders_with_the_number(order, unknown, disk) if unknown else {}
    # a row that names a PDF of another folder is that folder's; a folder without a row of its own may be the
    # one an unknown row was entered for
    theirs = {r.id for r in unknown if any(_has(r, files) for files in folders.values())}
    result = compare(order, [r for r in rows if r.id not in theirs], entered=mine,
                     may_enter=settings.past_days or order.location.day == today)
    if result.renamed:
        result.twins = [name for name, files in folders.items()
                        if not any(_has(r, files) for r in rows if not r.burn)]
    return result
