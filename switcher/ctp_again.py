"""F9 on a folder entered before (in ГОТОВ or НА МАШИНАХ): what the CRM has against what it holds now.

The owner (24.12.2026): a client cancels one job of several, the operator takes its PDF out and counts the
plates again (F8) — «чтобы … сверялось с программой и заносило заново, если id повторяется, а количество
поменялось … Может название файлов поменяться и количество тоже»; and «А если оператор внёс с неправильными
размерами? И хочет исправить».

A changed order keeps its row: Switcher puts the folder's number, product and file names into it on the CRM's
page «Изменить услугу», as an operator does (the owner, the same day: «Операторы не имеют права удалять, они могут
только менять существующее»).  A second row beside the first would charge the company twice, so nothing is
added while the order has one.  What an operator has to decide is left to him: several rows, burning for a part
of the plates.  A row only a director can delete.

And only an order the CRM has seen is entered from ГОТОВ: one without a row there may have been entered in a
way Switcher can't recognise.

Order numbers repeat (the counter began again; one number was on two folders), so a row is the folder's own
1. by a PDF name, or by the journal (this PC entered it);
2. by the job in the names: a wrong size or number of plates is put right in every one of them;
3. by the client, and then the operator is asked whether it is the same order.
But when another folder with the number holds the files of that row (an old folder copied for a new order, an
order divided into two), only an operator can say whose the row is: nothing is offered then.  Before 0.9.9 F9
offered to put a copy's number and names into the first order's row.

A folder with a number in the root of its day is compared the same way before it is entered: brought back
there with other PDFs in it, it was entered a second time (its names were not in the CRM).

Nothing here changes anything: ctp_enter does the entering, Shift+F9 shows ``Check.text``.
"""

from __future__ import annotations

import datetime
import itertools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import ctp
from .ctp import Order, Product, Refusal
from .ctp_reader import ORDER_DAYS_BEFORE, CrmRow, client_words, reason_files

PLATES, BURN = "пластины", "обжиг"
SAME = "same"                 # the CRM has as many as the folder
CHANGED = "changed"           # it has another number, or another product: to be put right there
MISSING = "missing"           # it has none: to be entered
LEFT = "left"                 # it has another number and that is the operator's doing: only told
FIX_IN_CRM = "Исправить в CRM"
SAME_ORDER = "Тот же заказ, исправить"      # the same, when not one file name is the CRM's
ENTER = "Внести"
ENTER_AGAIN = "Внести заново"
NAMES_SHOWN = 12
ENTERED_LATE = 14             # days: how long after a folder's day its row may be dated (folders of past days)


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
    """One of these names is in the row's «Причина»."""
    reason = row.reason.casefold()
    return any(name in reason for name in names)


def jobs(names: Iterable[str]) -> set[str]:
    """The client and the job in file names, without the size, the plates and the number: «1030-790_4_acme_box
    (id_00042_01).pdf» → «acme_box».  A client alone is no job: he has many."""
    found = set()
    for name in names:
        parts = re.sub(r"\.pdf$", "", ctp.ID_TAG.sub("", name).strip(), flags=re.IGNORECASE).split("_", 2)
        if len(parts) == 3 and "_" in parts[2].strip("_ "):
            found.add(" ".join(parts[2].casefold().split()))
    return found


def _list(things: list[str]) -> str:
    """«a, b и c»."""
    return " и ".join([", ".join(things[:-1]), things[-1]] if len(things) > 1 else things)


def _lines(rows: list[CrmRow], one: str = "строку", many: str = "строки") -> str:
    """«строку №4», «строки №4 и №5»."""
    return f"{one if len(rows) == 1 else many} {_list([f'№{r.id}' for r in rows])}"


def _clients(names: Iterable[str]) -> set:
    """The clients in file names, as typed (case and spaces aside) and in the common spelling."""
    found: set = set()
    for name in names:
        client = ctp.client_of_file(name)
        found |= {ctp.client_key(client), client_words(client)}
    return found - {"", ()}


def _heads(rows: Iterable[CrmRow]) -> list[str]:
    """The plate sizes in the file names of these rows, as they are there: «1030-790»."""
    heads = {ctp.file_head(name) for row in rows for name in reason_files(row.reason)}
    return sorted(h for h in heads if ctp.parse_format(h))


def _folders(names: list[str]) -> str:
    """«ещё одна папка: «…»», «ещё папки: «…» и «…»»."""
    shown = _list([f"«{name}»" for name in names[:3]]) + (f" и другие, всего {len(names)}" if len(names) > 3 else "")
    return f"ещё {'одна папка' if len(names) == 1 else 'папки'}: {shown}"


def _a_number_of_its_own(order: Order) -> str:
    """What to do with a folder that got another order's number."""
    names = ", а из имён PDF такие же" if any(ctp.ID_TAG.search(p.name) for p in order.pdfs) else ""
    back = ", верните папку в корень дня" if order.location.done else ""
    return (f"уберите из имени папки номер «(id_{order.order_id})»{names}{back} и нажмите F9: она получит свой номер и "
            "внесётся как обычно.")


def a_copy(order: Order) -> str:
    return f"Если это новый заказ, а папку скопировали вместе с номером, {_a_number_of_its_own(order)}"


def same_product(in_crm: str, needed: str) -> bool:
    """The same plates (sizes either way round, the thickness) or the same class of burning; the date of the
    price list in a name doesn't matter.  A product that is no plates by its name is not called another one."""
    want, have = ctp.product_format(needed), ctp.product_format(in_crm)
    if want:
        return have is None or ({have.width, have.height}, have.thickness) == ({want.width, want.height}, want.thickness)
    return ctp.burn_class_of(in_crm) == ctp.burn_class_of(needed)


def _short(product: str) -> str:
    """«745 x 605 - 0.30-/10.08.2026» → «745 x 605 - 0.30»."""
    return str(ctp.product_format(product) or product)


@dataclass
class Needed:
    """The products the folder's files need, from the CRM's list; None — it can't be told, ``why``."""
    plates: Product | None = None
    burn: Product | None = None
    why: str = ""


def needed(order: Order, settings, products: list[Product]) -> Needed:
    head, found = ctp.file_head(order.pdfs[0].name), Needed()
    try:
        found.plates = ctp.plate_product(order.format, head, settings.products, products)
        if order.burn:
            found.burn = ctp.burn_product(ctp.burn_class(order.format, head, settings.burn_classes), products)
    except Refusal as why:
        found.why = str(why)
    return found


@dataclass
class Part:
    """Plates, or their burning: the CRM's rows of the order against the folder."""
    what: str
    want: int                                     # how many the folder has now (burning: 0 — none)
    rows: list[CrmRow]                            # in the CRM
    deleted: CrmRow | None                        # the last one Switcher entered and the CRM has no more
    product: Product | None = None                # what its files need (None: it can't be told)
    state: str = ""                               # "" — none there and none wanted

    @property
    def have(self) -> int | float:
        return sum(count(r) for r in self.rows)

    @property
    def wrong(self) -> str:
        """The product in the CRM, if the files need another one."""
        return next((r.product for r in self.rows if self.product and not same_product(r.product, self.product.name)), "")

    def line(self) -> str:
        now = f"в папке {self.want} шт" if self.want else "в папке обжига нет"
        if self.state == SAME:
            return f"{self.what}: {self.want} шт — то же самое"
        if self.state == MISSING:
            was = f"строку удалили (было {count(self.deleted)} шт)" if self.deleted else "нет"
            return f"{self.what}: в CRM {was}, {now}"
        line = f"{self.what}: " + (f"{self.want} шт" if self.have == self.want else f"в CRM {self.have} шт, {now}")
        if self.wrong and self.want:
            line += f"; продукция в CRM {_short(self.wrong)}, по файлам {_short(self.product.name)}"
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
    kin: list[CrmRow]                             # … its files lie in another folder; when there are none of its own
    foreign: list[CrmRow]                         # in the CRM: the number, another client — another order
    lost: list[str]                               # names the CRM has and the folder has not
    added: list[str]                              # … and the other way round
    by_job: bool = False                          # some of its rows are known by the job in the names only …
    guessed: bool = False                         # … or by the client only
    renamed: bool = False                         # … the plates' among them: not one name in common
    may_enter: bool = True                        # False: a folder of another day, and the settings say no
    no_product: str = ""                          # the sizes in the names are not the CRM's, and why the product for
                                                  # them can't be told
    unsure: str = ""                              # why it can't be told whose the rows are: nothing is offered then
    another: list[str] = field(default_factory=list)      # the other folders with the number (``unsure``, ``kin``)

    @property
    def parts(self) -> list[Part]:
        return [p for p in (self.plates, self.burn) if p.state]

    @property
    def known(self) -> bool:
        """The CRM has seen this order."""
        return bool(self.own or self.deleted)

    @property
    def stale(self) -> list[CrmRow]:
        """The rows with another number or product than the folder."""
        return [r for p in self.parts if p.state == CHANGED for r in p.rows]

    @property
    def fix(self) -> list[tuple[CrmRow, int, Product | None]]:
        """The rows Switcher can put right, each with the number it gets and the product (None — it has the right
        one): the plates' only row, and the burning's if it goes with the plates.  [] — nothing to put right, or
        it is for an operator."""
        if self.unsure or self.no_product or len(self.plates.rows) != 1 or not (self.stale or self.lost or self.added):
            return []
        with_it = len(self.burn.rows) == 1 and self.burn.want and self.burn.state in (SAME, CHANGED)
        return [(p.rows[0], p.want, p.product if p.wrong else None)
                for p in ([self.plates, self.burn] if with_it else [self.plates])
                if p.state == CHANGED or self.lost or self.added]

    @property
    def by_hand(self) -> bool:
        """The files are the ones the CRM has, only the quantity or the product is not theirs: an operator
        entered it so."""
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
                   and {ctp.parse_format(h) for h in _heads([p.deleted])} <= {self.order.format} for p in self.missing)

    @property
    def never(self) -> list[Part]:
        """What the CRM never had, while it has the rest of the order (plates entered without burning)."""
        return [p for p in self.missing if not p.deleted] if self.own else []

    @property
    def strangers(self) -> list[CrmRow]:
        """Rows in the CRM with this number that were not counted as the order's.  When it has none of its
        own there, any of them may be the order entered again by hand under other names."""
        return self.others + self.kin + ([] if self.own else self.foreign)

    @property
    def in_the_way(self) -> bool:
        """In the root of the day: what the CRM has keeps the folder from being entered as it is."""
        return bool(self.unsure or self.stale or self.by_job or self.guessed
                    or (self.others or self.kin) and self.missing)

    def doubt(self, half: bool = False) -> bool:
        """Nothing is in the way of entering, but an operator has to say that it is right.  ``half``: F9 was
        entering the order and stopped half way, so what the CRM never had is just what is left."""
        return bool(self.missing) and bool(self.twin or self.strangers or self.never and not half)

    @property
    def button(self) -> str:
        """What the window's button says."""
        if self.fix:
            return SAME_ORDER if self.renamed else FIX_IN_CRM
        if not self.known:
            return ENTER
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
                and not (self.lost or self.added or self.others or self.unsure))

    def _title(self) -> str:
        if self.unsure:
            return "Switcher не знает, чья это строка в CRM, и ничего не менял."
        if self.stale:
            if self.by_hand:
                return ("Количество в CRM не то, что в папке." if any(p.have != p.want for p in self.parts if p.rows)
                        else "Продукция в CRM не та, что по файлам.")
            return "Заказ изменился после внесения в CRM."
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
        if self.unsure:
            return ["", self.unsure]
        if self.renamed:
            return ["", ("Ни одно имя файла не совпало: проверьте, что это тот же заказ, а не другой с таким же "
                         "номером.")]
        if self.by_hand:
            text = ("Файлы в CRM те же, что в папке: похоже, строку заполнили или правили руками. Если так и надо, "
                    "ничего не делайте.")
            if self.plates.wrong:
                text += " Если ошибка в размере у самих файлов, переименуйте их."
            return ["", text]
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

    def _whose(self) -> list[str]:
        """It can't be told whose the rows are: what each answer comes to."""
        lines = [a_copy(self.order)]
        by_hand = []
        if self.stale or self.lost or self.added:
            by_hand.append(f"исправьте {_lines(self.own)} в CRM руками (кнопка «Изменить»)")
        if self.missing:
            by_hand.append(f"внесите руками {self._what_f9_enters()}")
        if self.another:
            lines.append("Если наоборот, скопирована другая папка, уберите номер у неё, а если она лишняя — саму папку, "
                         "и нажмите F9 ещё раз.")
            if by_hand:
                lines.append(f"Если это один заказ в разных папках, {_list(by_hand)}.")
        else:
            lines.append(f"Если заказ тот же, {_list(by_hand) or 'он уже в CRM'}.")
        return lines

    def _what_is_put_right(self, press: str) -> list[str]:
        renamed = ["новые имена файлов"] if self.lost or self.added else []
        changes = []
        for row, number, product in self.fix:
            new = [f"{number} шт вместо {count(row)}"] if count(row) != number else []
            new += [f"{_short(product.name)} вместо {_short(row.product)}"] if product else []
            changes.append((row, new + renamed))
        if len(changes) == 1:
            (row, new), = changes
            lines = [f"{press}: в строке №{row.id} {'будут' if new == renamed else 'будет'} {_list(new)}."]
        else:
            lines = [f"{press}, и в CRM будет:"]
            lines += [f"  {'обжиг' if row.burn else 'пластины'}, строка №{row.id}: {_list(new)}" for row, new in changes]
        lines.append("Новая строка не появится: предприятие, Н/П, скидка и дата останутся, сумму и долг CRM "
                     "пересчитает сама." if self.stale else "Количество и сумма не изменятся.")
        if self.missing:
            lines.append(f"Потом нажмите F9 ещё раз — внесётся {self._what_f9_enters()}.")
        return lines

    def _what_an_operator_puts_right(self) -> list[str]:
        """Why Switcher doesn't do it, and how it is done by hand."""
        by_hand = "В CRM это делается кнопкой «Изменить» у"
        if self.no_product:
            rows = [r for p in self.parts if p.state != LEFT for r in p.rows]
            return [(f"Размер в именах файлов другой: в CRM {_list(_heads(self.own))}, в папке "
                     f"{ctp.file_head(self.order.pdfs[0].name)}. Какая для него продукция, Switcher не знает: "
                     f"{self.no_product} Или исправьте руками. {by_hand} {_lines(rows, 'строки', 'строк')}.")]
        part = self.plates if self.plates.rows else self.burn
        right = f"{part.want} шт" + (f" {_short(part.product.name)}" if part.wrong else "")
        if len(self.plates.rows) > 1:
            return [(f"Строк-пластин у заказа {len(self.plates.rows)}, какую из них менять, Switcher не знает. "
                     f"Исправьте руками, чтобы вместе было {right}. {by_hand} строки; удалить лишнюю может только "
                     "директор.")]
        return [(f"Исправьте руками обжиг: {right}. {by_hand} {_lines(self.burn.rows, 'строки', 'строк')}. Потом нажмите "
                 f"F9 — внесётся {self._what_f9_enters()}.")]

    def _what_to_do(self, button: str) -> list[str]:
        press = f"нажмите «{button or self.button}»" if button else "нажмите F9 на этой папке"
        lines = []
        if self.fix:
            offered = "" if button else f" и в его окне «{self.button}»"
            lines += self._what_is_put_right(press[0].upper() + press[1:] + offered)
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
            lines.append(f"Если это другой заказ, {_a_number_of_its_own(self.order)}")
        if self.burn.rows and not self.burn.want:
            lines.append(f"Обжига в папке больше нет, а в CRM он есть: {_lines(self.burn.rows)} может удалить только "
                         "директор.")
        elif self.burn.state == LEFT:
            error = (f"Продукция у него тоже не та: нужна «{self.burn.product.name}», исправьте" if self.burn.wrong else
                     "Если это ошибка, исправьте")
            lines.append(f"Обжиг в CRM внесён не на все пластины, Switcher его не трогает. {error} "
                         f"{_lines(self.burn.rows)} руками: в CRM кнопка «Изменить».")
        return lines

    def _not_in_the_crm(self, button: str) -> list[str]:
        """The window for a folder none of the CRM's rows is of."""
        number, done = self.order.order_id, self.order.location.done
        if self.kin:
            press = (f"нажмите «{button}»" if button else "верните эту папку в корень дня и нажмите F9 там" if done else
                     f"нажмите F9 на этой папке и в его окне «{self.button}»")
            return [f"С номером id_{number} в CRM уже есть строка того же заказчика:",
                    *(f"  {r.short()}" for r in self.kin),
                    f"С этим номером есть {_folders(self.another)}.", "",
                    ("Если это тот же заказ, только исправленный, уберите другую папку или номер из её имени и нажмите F9 "
                     f"ещё раз: Switcher исправит {_lines(self.kin)}, новая не появится."),
                    f"Если это отдельный заказ или вторая часть того же, {press}: добавится новая строка."]
        lines = [f"В CRM нет строки этого заказа (id_{number})."]
        if self.foreign:
            lines += ["", "Есть строка с этим номером, но файлы или заказчик в ней другие:"]
            lines += [f"  {r.short()}" for r in self.foreign]
        return lines + ["", ("Проверьте в CRM, внесён ли заказ. Если нет, верните папку в корень дня и нажмите F9 — "
                             "внесётся как обычно.")]

    def text(self, button: str = "") -> str:
        """The window: what differs and what to do about it.  ``button``: the window has it (F9); without —
        Shift+F9, which tells what F9 would do."""
        if not self.known:
            return "\n".join(self._not_in_the_crm(button))
        payment = f" · {self.base.payment}" if self.base.payment else ""
        lines = [self._title(), "", f"id_{self.order.order_id} · {self.base.company}{payment}"]
        lines += [f"  {p.line()}" for p in self.parts]
        what = self._whose() if self.unsure else self._what_to_do(button)
        return "\n".join(lines + self._rows() + self._warning() + ([""] + what if what else []) + self._names())


def compare(order: Order, rows: list[CrmRow], products: Needed, may_enter: bool = True,
            entered: Iterable[int] = (), held: Iterable[int] = ()) -> Check:
    """The folder against the CRM's rows with its number (``Reader.order_rows``).  ``products``: what its files
    need.  ``entered``: the numbers of the rows the journal has for this folder — its own, whatever the names in
    them.  ``held``: those of the rows whose files lie in another folder with the number."""
    entered, held = set(entered), set(held)
    names = _names(order)
    clients, work = _clients(p.name for p in order.pdfs), jobs(names)
    named: list[CrmRow] = []
    by_job: list[CrmRow] = []
    by_client: list[CrmRow] = []
    kin: list[CrmRow] = []
    foreign: list[CrmRow] = []
    for row in rows:
        files = reason_files(row.reason)
        if row.id in entered or _has(row, names):
            named.append(row)
        elif work & jobs(files) or clients & _clients(files):
            (kin if row.id in held else by_job if work & jobs(files) else by_client).append(row)
        elif row.id not in held:                      # else another client's, and its folder is there
            foreign.append(row)
    # every name has changed: the job is what is left to go by, then the client.  The plates and the burning
    # each: a change that stopped half way leaves them with different names
    same_job: list[CrmRow] = []
    guessed: list[CrmRow] = []
    for burning in (False, True):
        if any(r.burn == burning for r in named) or burning and not order.burn:
            continue
        found = [r for r in by_job if r.burn == burning]
        same_job += found
        guessed += [] if found else [r for r in by_client if r.burn == burning]
    own = sorted([r for r in named if not r.deleted] + same_job + guessed, key=lambda r: r.id)
    counted = {r.id for r in own}
    others = [r for r in by_job + by_client if r.id not in counted]
    deleted = [r for r in named if r.deleted]

    def last(burn: bool) -> CrmRow | None:
        return next((r for r in reversed(deleted) if r.burn == burn), None)

    plates = Part(PLATES, order.plates, [r for r in own if not r.burn], last(False), products.plates)
    burn = Part(BURN, order.plates if order.burn else 0, [r for r in own if r.burn], last(True), products.burn)
    sizes = {ctp.parse_format(h) for h in _heads(own)}
    unknown = bool(products.why and plates.rows and sizes and sizes != {order.format})
    if not plates.rows:
        plates.state = MISSING
    else:
        plates.state = SAME if plates.have == plates.want and not plates.wrong and not unknown else CHANGED
    if burn.rows:
        before = plates.have if plates.rows else count(plates.deleted) if plates.deleted else None
        if burn.have == burn.want:
            burn.state = CHANGED if burn.wrong else SAME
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
    certain = bool(named or same_job)
    return Check(order, plates, burn, own, deleted, others, [] if plates.rows else kin, foreign,
                 lost if source else [], added if source else [], by_job=bool(same_job), guessed=bool(guessed),
                 renamed=bool(guessed) and (not certain or not guessed[0].burn), may_enter=may_enter,
                 no_product=products.why if unknown else "")


# --- the other folders with the number ------------------------------------------------------------------------

def _date(text: str) -> datetime.date | None:
    """«05.12.2026» (CrmRow.date)."""
    try:
        day, month, year = map(int, text.split("."))
        return datetime.date(year, month, day)
    except ValueError:
        return None


def _day(name: str) -> datetime.date | None:
    """The day of a folder «5.12.26»."""
    m = ctp.DAY.match(name.strip())
    try:
        return datetime.date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except ValueError:
        return None


def _day_of(path: str) -> datetime.date | None:
    """The day an order folder lies in."""
    return next(filter(None, map(_day, path.split("\\"))), None)


def _ls(disk: ctp.Disk, path: str) -> list[ctp.Entry]:
    try:
        return disk.list(path)
    except FileNotFoundError:                        # a year that has not begun, a folder moved this very moment
        return []


def _day_folders(root: str, days: set[datetime.date], disk: ctp.Disk) -> list[str]:
    """<root>\\<year>\\<month>\\<day> of these days, as they are spelled there."""
    found = []
    for year in sorted({d.year for d in days}):
        for month in _ls(disk, ctp.join(root, str(year))):
            if month.is_dir and any(ctp.month_of(month.name) == d.month for d in days if d.year == year):
                path = ctp.join(root, str(year), month.name)
                found += [ctp.join(path, item.name) for item in _ls(disk, path) if item.is_dir and _day(item.name) in days]
    return found


def _other_folders(order: Order, day_path: str, disk: ctp.Disk, depth: int = 2) -> list[str]:
    """The other folders of a day with this order's number (in its root, ГОТОВ, НА МАШИНАХ, НЕ ГОТОВ)."""
    found = []
    for item in _ls(disk, day_path):
        path = ctp.join(day_path, item.name)
        number = ctp.FOLDER_ID.search(item.name) if item.is_dir else None
        if number and number.group(1) == order.order_id and path.casefold() != order.path.casefold():
            found.append(path)
        elif item.is_dir and depth and ctp.GROUP.match(item.name):
            found += _other_folders(order, path, disk, depth - 1)
    return found


def folders_with_the_number(order: Order, days: set[datetime.date], disk: ctp.Disk) -> dict[str, list[str]]:
    """The other folders with this order's number on these days: «5.12.26\\ГОТОВ\\<name>» → its PDFs.  An operator
    copies an old folder for a new order of the client, and its number goes along.  Some 80 listings of folders:
    only when F9 is about to change something."""
    found: dict[str, list[str]] = {}
    try:
        for day_path in _day_folders(order.location.root, days, disk):
            for path in _other_folders(order, day_path, disk):
                inside = [i for i in _ls(disk, path) if i.is_dir and i.name.strip().casefold() == "pdf"]
                found[path[len(ctp.split(day_path)[0]) + 1:]] = [
                    f.name.casefold() for i in inside for f in _ls(disk, ctp.join(path, i.name))
                    if f.name.lower().endswith(".pdf")]
    except OSError as exc:
        raise Refusal(f"Не прочитать папки с номером id_{order.order_id}: {exc}") from None
    return found


def _much_older(order: Order, rows: list[CrmRow], entry) -> CrmRow | None:
    """A row this PC entered days before the folder's day, and for a folder of another day: an old folder was
    copied with its number (or carried over to this day)."""
    if entry is None or _day_of(entry.where) == order.location.day:
        return None
    since = order.location.day - datetime.timedelta(ORDER_DAYS_BEFORE)
    return next((r for r in rows if (_date(r.date) or since) < since), None)


def _one_each(rows: list[set[int]]) -> bool:
    """Every other folder has a row of its own (``rows``: the plates' rows with its files).  Only then the row left
    is this folder's for certain: with fewer rows than folders one of them is not entered yet, and which?"""
    return len(rows) < 5 and any(len(set(one)) == len(one) for one in itertools.product(*rows))


def check(order: Order, reader, settings, today: datetime.date, disk: ctp.Disk, entry=None) -> Check:
    """Read the CRM and compare.  Refusal: the folder has no number, or the CRM can't be read.  ``entry``: the
    journal's (ctp_enter.Entry), if this PC entered the folder: its rows are looked for by their numbers."""
    if not order.order_id:
        raise Refusal("У папки нет номера (id_NNNNN) — значит, её не вносили. Верните её в корень дня и нажмите F9.")
    mine = entry.crm_rows if entry else []
    there = [r for r in reader.order_rows(order.order_id, order.location.day, mine)
             if r.id not in mine or entry.made(r)]
    rows = sorted(there + entry.gone({r.id for r in there}), key=lambda r: r.id) if entry else there
    products = needed(order, settings, reader.products())
    may_enter = settings.past_days or order.location.day == today
    result = compare(order, rows, products, may_enter, mine)
    old = _much_older(order, result.own, entry)
    if not there or result.plain and order.location.done and not old:
        return result                                # nothing there, or nothing to do: whosever the rows are

    days = {d + datetime.timedelta(n) for d in map(_date, {r.date for r in there}) if d
            for n in range(-ENTERED_LATE, ORDER_DAYS_BEFORE + 1)}
    days |= {order.location.day, _day_of(entry.where) if entry else None} - {None}
    folders = folders_with_the_number(order, days, disk)
    theirs = {name: {r.id for r in there if _has(r, files)} for name, files in folders.items()}
    held = set().union(*theirs.values())
    if held:
        result = compare(order, rows, products, may_enter, mine, held)
    own, plates = {r.id for r in result.own}, {r.id for r in there if not r.burn}
    # a burning row with other names may be left from another folder, where the burning was cancelled
    loose = any(r.burn and r.id not in mine and not _has(r, _names(order)) for r in result.own)
    clients = _clients(p.name for p in order.pdfs)
    # another client's folder is no matter: its number is only the same
    near = [name for name, files in folders.items()
            if theirs[name] & own or not files or clients & _clients(files)]
    if not own:
        result.another = [name for name in folders if theirs[name] & {r.id for r in result.kin}]
    elif held & own or not result.plain and (near and loose or not _one_each([theirs[n] & plates for n in near])):
        result.another = near
        result.unsure = (f"{'Ни одно имя файла не совпало. ' if result.renamed else ''}С номером id_{order.order_id} "
                         f"есть {_folders(near)}. Строка в CRM может быть и не этой папки.")
    elif old:
        result.unsure = f"Строка №{old.id} внесена {old.date}, а папка от {order.location.day:%d.%m.%Y}."
    return result
