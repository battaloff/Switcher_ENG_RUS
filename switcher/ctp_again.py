"""F9 on a folder entered before (in ГОТОВ or НА МАШИНАХ): what the CRM has against what it holds now.

The owner (24.12.2026): a client cancels one job of several, the operator takes its PDF out and counts the
plates again (F8) — «чтобы … сверялось с программой и заносило заново, если id повторяется, а количество
поменялось … Может название файлов поменяться и количество тоже».

Switcher adds rows to the CRM and never deletes them (the owner's rule), and a new row beside the old one
would charge the company twice.  So a changed order is entered again only once its old rows are deleted in
the CRM; until then the answer is which rows to delete.  And only an order the CRM has seen is entered from
ГОТОВ: one without a row there, alive or deleted, may have been entered in a way Switcher can't recognise.

Order numbers repeat (the counter began again; one number was on two folders), so a row is the folder's own
by the journal (this PC entered it), by a PDF name, or — all the names may have changed — by the client in them.

A folder with a number in the root of its day is compared the same way before it is entered: brought back
there with other PDFs in it, it was entered a second time (its names were not in the CRM).

Nothing here changes anything: ctp_enter does the entering, Shift+F9 shows ``Check.text``.
"""

from __future__ import annotations

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import ctp
from .ctp import Format, Order, Refusal
from .ctp_reader import CrmRow, client_words, reason_files

PLATES, BURN = "пластины", "обжиг"
SAME = "same"                 # the CRM has as many as the folder
CHANGED = "changed"           # it has another number (or another size of plate): to be deleted there first
MISSING = "missing"           # it has none: to be entered
LEFT = "left"                 # it has another number and that is the operator's doing: only told
ENTER_AGAIN = "Внести заново"
OTHER_ORDER = "Это другой заказ"
NAMES_SHOWN = 12


def count(row: CrmRow) -> int | float:
    """How many pieces a CRM row is for."""
    try:
        value = float(row.quantity.replace(" ", "").replace(",", "."))
    except ValueError:
        raise Refusal(f"Не понял количество в строке CRM №{row.id}: «{row.quantity}».") from None
    return int(value) if value.is_integer() else value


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
    deleted: CrmRow | None                        # the last one deleted there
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
            was = f"строка удалена (было {count(self.deleted)} шт)" if self.deleted else "нет"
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
    deleted: list[CrmRow]                         # … and those deleted there, the oldest first
    others: list[CrmRow]                          # in the CRM: the number and client, other files — another order?
    foreign: list[CrmRow]                         # in the CRM: the number, another client — another order
    lost: list[str]                               # names the CRM has and the folder has not
    added: list[str]                              # … and the other way round
    renamed: bool = False                         # not one name in common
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
        """The rows to delete in the CRM before the order may be entered again."""
        return [r for p in self.parts if p.state == CHANGED for r in p.rows]

    @property
    def by_hand(self) -> bool:
        """The files are the ones the CRM has, only the quantity is not theirs: an operator typed it so."""
        return bool(self.stale) and not self.lost and not self.added

    @property
    def missing(self) -> list[Part]:
        """What is to be entered (once nothing is ``stale``)."""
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
        return bool(self.stale or self.renamed or self.others and self.missing)

    def doubt(self, half: bool = False) -> bool:
        """Nothing is in the way of entering, but an operator has to say that it is right.  ``half``: F9 was
        entering the order and stopped half way, so what the CRM never had is just what is left."""
        return bool(self.missing) and bool(self.twin or self.strangers or self.never and not half)

    @property
    def button(self) -> str:
        """What the window's button says."""
        only = self.never and not self.stale and len(self.missing) == 1
        return f"Внести {self.never[0].what}" if only else ENTER_AGAIN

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
            return f"В CRM нет строки этого заказа (id_{self.order.order_id}) — ни внесённой, ни удалённой."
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
        return f"Количество в CRM то же — {self.plates.want} шт, заново не вношу."

    def _rows(self) -> list[str]:
        lines = []
        for title, rows in (("В CRM сейчас:", self.own), ("Удалено в CRM:", [] if self.own and not self.missing
                                                          else self.deleted[-2:])):
            if rows:
                lines += ["", title] + [f"  {r.short()}" for r in rows]
        return lines

    def _warning(self) -> list[str]:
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
        """«пластины 8 шт, обжиг 8 шт — на ACME LLC, П» (what is entered once nothing is in the way)."""
        wanted = [p for p in self.parts if p.state in (MISSING, CHANGED) and p.want]
        payment = f", {self.base.payment}" if self.base.payment else ""
        return ", ".join(f"{p.what} {p.want} шт" for p in wanted) + f" — на {self.base.company}{payment}"

    def _what_to_do(self, button: str) -> list[str]:
        press = f"нажмите «{button}»" if button else "нажмите F9 на этой папке"
        by_hand = (f"внесите руками: папка от {self.order.location.day:%d.%m.%Y}, а папки прошлых дней F9 вносит, "
                   "только если в настройках включено «Вносить папки прошлых дней». Дата новой строки в CRM в "
                   "любом случае будет сегодняшняя.")
        stale, strangers = self.stale, [f"  {r.short()}" for r in self.strangers]
        lines = []
        if stale:
            one = len(stale) == 1
            lines += ["Если это ошибка:" if self.by_hand else "Что сделать:", (
                f"  1. Удалите в CRM {'строку' if one else 'строки'} {_numbers(stale)}: Switcher сам строки не "
                f"удаляет. Если {'её' if one else 'их'} оставить, предприятию посчитают и старое количество, и "
                "новое.")]
            if len(self.plates.rows) > 1 and any(count(r) == self.plates.want for r in self.plates.rows):
                lines.append("      Если лишняя только одна из строк, удалите только её.")
            lines.append(f"  2. {press[0].upper()}{press[1:]}: Switcher проверит, что "
                         f"{'этой строки' if one else 'этих строк'} больше нет, и внесёт {self._what_f9_enters()}."
                         if self.may_enter else f"  2. Заново {by_hand}")
        elif self.missing and not self.may_enter:
            lines.append(f"Заново {by_hand}")
        elif self.missing:
            if strangers:
                lines += ["С этим номером в CRM есть ещё строка, но с другими файлами:", *strangers,
                          f"Если это другой заказ, {press}. Если этот же — не вносите: он уже в CRM."]
            elif self.never:
                lines.append(f"Если {self.never[0].what} надо посчитать, {press}.")
            elif self.twin:
                lines.append(f"Если заказ отменили, ничего делать не нужно. Если его надо внести снова, {press}.")
            else:
                lines.append(f"{press[0].upper()}{press[1:]}, чтобы внести заново.")
            lines.append(f"Будет внесено: {self._what_f9_enters()}.")
        elif strangers:
            lines += [("С этим номером в CRM есть ещё строка того же заказчика, но с другими файлами (похоже, другой "
                       "заказ):"), *strangers]
        if self.renamed:
            where = "" if button else "нажмите F9 и в его окне "
            other = (f"{where}нажмите «{OTHER_ORDER}»" if not self.order.location.done
                     else "верните папку в корень дня и нажмите F9 там")
            lines.append(f"Если это другой заказ с таким же номером, {other} — внесётся как обычно.")
        if self.burn.state == LEFT:
            after = f" и нажмите F9 — внесётся {self.burn.want} шт" if self.burn.want else ""
            if lines:
                lines.append("")
            lines.append("Обжиг в CRM внесён не так, как внесла бы F9, и Switcher его не трогает. Если это ошибка, "
                         f"удалите в CRM строку {_numbers(self.burn.rows)}{after}.")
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
    names = [p.new_name.casefold() for p in order.pdfs]
    clients = _clients(p.name for p in order.pdfs)
    named: list[CrmRow] = []
    alike: list[CrmRow] = []
    foreign: list[CrmRow] = []
    for row in rows:
        reason = row.reason.casefold()
        if row.id in entered or any(n in reason for n in names):
            named.append(row)
        elif clients & _clients(reason_files(row.reason)):
            alike.append(row)
        elif not row.deleted:
            foreign.append(row)
    own = [r for r in named if not r.deleted]
    others = [r for r in alike if not r.deleted]
    renamed = False
    if not named:                    # every name has changed: the client is what is left to go by
        own, others, renamed = others, [], bool(others)
    deleted = [r for r in named if r.deleted] or [r for r in alike if r.deleted]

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
        elif plates.state != SAME and burn.have == before:
            burn.state = CHANGED         # for all the plates, as F9 enters it: it changes with them
        else:
            burn.state = LEFT            # for a part of the plates, or without the word: an operator's decision
    elif burn.want:
        burn.state = MISSING

    source = own or deleted[-1:]
    reasons = [r.reason.casefold() for r in source]
    in_crm = list(dict.fromkeys(f for r in source for f in reason_files(r.reason)))
    lost = [f for f in in_crm if not any(n in f.casefold() for n in names)]
    added = [p.new_name for p in order.pdfs if not any(p.new_name.casefold() in reason for reason in reasons)]
    return Check(order, plates, burn, own, deleted, others, foreign, lost if source else [], added if source else [],
                 renamed, may_enter)


def check(order: Order, reader, settings, today: datetime.date, entry=None) -> Check:
    """Read the CRM and compare.  Refusal: the folder has no number, or the CRM can't be read.  ``entry``: the
    journal's (ctp_enter.Entry), if this PC entered the folder: its rows are looked for by their numbers."""
    if not order.order_id:
        raise Refusal("У папки нет номера (id_NNNNN) — значит, её не вносили. Верните её в корень дня и нажмите F9.")
    mine = entry.crm_rows if entry else []
    rows = [r for r in reader.order_rows(order.order_id, order.location.day, mine)
            if r.id not in mine or entry.made(r)]
    if entry:
        rows = sorted(rows + entry.gone({r.id for r in rows}), key=lambda r: r.id)
    return compare(order, rows, may_enter=settings.past_days or order.location.day == today, entered=mine)
