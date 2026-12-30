"""«Внести в CRM»: one press of F9 / Shift+F9 on an order folder, from the selection to the answer.

The rules of the folder are in ctp.py; this is the order of the steps (the prompt's «Порядок одного
нажатия»): every check first, then the whole CRM row, and only then anything that changes the share
or the CRM.  Shift+F9 stops before the changes and tells what F9 would do.  Everything outside
(the disk, the CRM, the clock) comes in from the caller, so that tests run it on made-up folders.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import dataclass, field

from . import ctp, ctp_again
from .config import CtpCrm
from .ctp import Order, Product, Refusal
from .ctp_reader import CrmRow, ReadFailed
from .ctp_reader import Reader as CrmReader

NO_NUMBER = "NNNNN"           # in names shown before the counter gives the number


COUNT, SHOW_COUNT = "count", "show-count"       # F8 and Shift+F8 (ctp_plates.py)
ENTER_MANY = "enter-many"                       # Ctrl+Shift+F9 (ctp_batch.py)


class InCrm(Refusal):
    """The CRM has everything of the folder already."""


class Several(Refusal):
    """F9 is for one folder; the list of ctp_batch is for more."""


def explorer_keys(settings) -> dict:
    """(modifiers, key code) → "show" / "enter" / ENTER_MANY / COUNT / SHOW_COUNT; nothing until a main CtP folder is
    set."""
    if not settings.roots:
        return {}
    keys = {}
    from .savebar import hotkey_vk

    show = hotkey_vk(settings.show_hotkey)
    if show:
        keys[show] = "show"
    enter = hotkey_vk(settings.hotkey) if settings.enabled else None
    if enter and enter not in keys:
        keys[enter] = "enter"
        keys.setdefault((enter[0] | {"ctrl", "shift"}, enter[1]), ENTER_MANY)
    if settings.count_plates:
        for spec, action in ((settings.count_hotkey, COUNT), (settings.show_count_hotkey, SHOW_COUNT)):
            key = hotkey_vk(spec)
            if key and key not in keys:
                keys[key] = action
    return keys


def pick(paths: list[str] | None, is_folder: Callable[[str], bool], network_path: Callable[[str], str]) -> str:
    """The one folder selected in the file manager (as a network path); Refusal otherwise."""
    if paths is None:
        raise Refusal("Не вижу, что выделено в этом окне. Выделите папку заказа и нажмите ещё раз.")
    if not paths:
        raise Refusal("Ничего не выделено. Выделите одну папку заказа.")
    if len(paths) > 1:
        raise Several(f"Выделите одну папку заказа (сейчас выделено {len(paths)}).")
    path = paths[0]
    if not path or not is_folder(path):
        raise Refusal("Выделенное — не папка, или её здесь уже нет: тогда обновите список (F5). Выделите папку заказа.")
    return network_path(path)


@dataclass
class Row:
    """One CRM row the folder makes (plates, or burning)."""
    what: str                      # «пластины» / «обжиг»
    product: Product | None
    product_text: str              # the product as shown (its CRM name, or what it will be looked up by)
    quantity: int
    entered: CrmRow | None = None  # the CRM already has it (entered by hand, or by an earlier press)


@dataclass
class Plan:
    order: Order
    order_id: str                  # the number the folder has or gets (NO_NUMBER: not known yet)
    new_number: bool               # the counter gives it (F9 renames the folder and the PDFs)
    folder_name: str               # with the number
    rows: list[Row]
    company: str | None
    company_from: str              # «таблица настроек», «история CRM: …»
    payment: str | None = None     # «Н» / «П»
    reason: str = ""
    waits: list[str] = field(default_factory=list)   # what F9 still needs to find out (not a refusal)
    company_note: str = ""         # why the company is not known (F9 asks «Чей это заказ?»)
    payment_note: str = ""         # why Н/П is not known (asked in the same window)
    crm_read: bool = False         # the CRM's database was read for this plan
    company_seen: list[str] = field(default_factory=list)   # the history's companies of this client
    payment_from: str = ""         # LAST_ROW or KEPT


LAST_ROW = "как в последней строке-пластине предприятия"
KEPT = "запомнено в настройках"


def kept_payment(client: str, settings: CtpCrm) -> str | None:
    """The client's Н/П from the settings — only while «Запоминать Н/П» is on (off by default: the owner
    wants Н/П as the company's last plate row every time, and Н/П kept earlier is then not used)."""
    if not settings.remember_payment:
        return None
    return ctp.company_from_table(client, settings.payments)     # the same lookup as «заказчик → предприятие»


def plan(order: Order, settings: CtpCrm, products: list[Product] | None = None, next_id: str | None = None) -> Plan:
    """The CRM rows of the order, as far as they can be told without changing anything.

    ``products``: the CRM's current list (None: not read — the product is shown by format).
    ``next_id``: the number the counter would give (None: not read)."""
    waits: list[str] = []
    if order.order_id:
        order_id, new = order.order_id, False
    else:
        order_id, new = next_id or NO_NUMBER, True
        if not next_id:
            waits.append("номер — следующий по счётчику номеров")
    ctp.number_pdfs(order, order_id)
    folder_name = order.name if not new else ctp.folder_with_id(order.name, order_id)
    head = ctp.file_head(order.pdfs[0].name)

    if products is not None:
        product = ctp.plate_product(order.format, head, settings.products, products)
        text = product.name
    else:
        product = None
        mapped = ctp.table_get(settings.products, head, order.format.sizes,
                                f"{order.format.height}-{order.format.width}")
        text = (mapped or str(order.format)) + " (продукция — из списка CRM)"
        waits.append("продукция — по списку продукции CRM")
    rows = [Row("пластины", product, text, order.plates)]
    if order.burn:
        cls = ctp.burn_class(order.format, head, settings.burn_classes)
        if products is not None:
            burn = ctp.burn_product(cls, products)
            rows.append(Row("обжиг", burn, burn.name, order.plates))
        else:
            rows.append(Row("обжиг", None, f"обжиг офсет. форм {cls}", order.plates))

    company = ctp.company_from_table(order.client, settings.clients)
    company_from = "таблица настроек" if company else ""
    payment = kept_payment(order.client, settings)
    return Plan(order, order_id, new, folder_name, rows, company, company_from, payment, ctp.reason(order), waits,
                payment_from=KEPT if payment else "")


def consult(p: Plan, reader: CrmReader, today: datetime.date, check: ctp_again.Check | None = None) -> None:
    """What the CRM's database adds to the plan: rows it already has, whose the client is, Н/П.  ``check``: what
    comparing a folder with a number has found — its rows may have other names than its files.

    Refusal: everything is entered already, the settings name a company the CRM doesn't have, or the
    database can't be read (F9 never enters without the «уже внесено» check)."""
    order = p.order
    if order.order_id:
        # a folder without a number was never entered (only numbered folders are); with one, a PDF
        # name of the folder in a «Причина» means it was — numbers repeat, so not the number alone
        names = [pdf.new_name for pdf in order.pdfs]
        own = check.own if check else []
        for row in own + reader.entered(names, p.order_id, today):
            for mine in p.rows:
                if mine.entered is None and (mine.what == "обжиг") == row.burn:
                    mine.entered = row
                    break
        done = [r for r in p.rows if r.entered]
        there = "\n".join(f"  {r.what}: {r.entered.short()}" for r in done)
        if done and len(done) == len(p.rows):
            raise InCrm(f"Уже в CRM — второй раз не вношу:\n{there}\n{ctp_again.a_copy(order)}")
        if check and {r.entered.id for r in done} - {r.id for r in own}:
            # from before this folder's day (the comparison doesn't look so far back): the plates of a repeat order
            # were taken for entered, and only its burning went into the CRM
            rest = ", ".join(f"{r.what} {r.quantity} шт" for r in p.rows if not r.entered)
            raise Refusal(f"С этим номером и этими файлами в CRM уже есть строка, внесённая раньше:\n{there}\nНичего не "
                          f"внесено. {ctp_again.a_copy(order)}\nЕсли заказ тот же, внесите остальное ({rest}) в CRM "
                          "руками.")
    if check and check.own and check.base.company:       # the rest of an order goes where its first row went
        old = check.base
        p.company, p.company_from = old.company, f"как в строке CRM №{old.id}"
        if old.payment:
            p.payment, p.payment_from = old.payment, f"как в строке CRM №{old.id}"
    if p.company:
        if not reader.company_exists(p.company):
            raise Refusal(f"В настройках Switcher заказчик «{order.client}» → «{p.company}», а в CRM такого "
                          "предприятия нет. Поправьте таблицу «заказчик → предприятие».")
    elif order.client:
        guess = reader.whose(order.client, today)
        if guess.company:
            p.company, p.company_from = guess.company, guess.why()
        else:
            p.company_note = guess.why()
            p.company_seen = [name for name, _ in guess.seen]
    else:
        p.company_note = "в именах PDF нет заказчика"
    if p.company and not p.payment:
        p.payment = reader.payment(p.company)
        if p.payment:
            p.payment_from = LAST_ROW
        else:
            p.payment_note = f"у «{p.company}» ещё нет строк-пластин в CRM"
    p.crm_read = True


def key_name(settings: CtpCrm) -> str:
    return settings.hotkey.strip().strip("<>").upper() or "F9"


def key_off_note(settings: CtpCrm) -> str:
    """Shift+F9 while entering is off says so first: an operator pressed F9 after it and nothing happened."""
    return (f"{key_name(settings)} сейчас выключена и ничего не внесёт. Чтобы вносила, включите «Вносить по клавише» "
            "в настройках Switcher (страница «Внести в CRM») и сохраните.")


def describe(p: Plan | ctp_again.Check) -> str:
    """What Shift+F9 shows: what F9 would do with the folder."""
    if isinstance(p, ctp_again.Check):
        return p.text()
    o = p.order
    lines = [f"Папка: «{o.name}»"]
    if p.new_number:
        number = "следующий по счётчику" if p.order_id == NO_NUMBER else f"id_{p.order_id}"
        lines.append(f"Номер: {number} → «{p.folder_name}»")
    else:
        lines.append(f"Номер: уже есть, id_{p.order_id}")
    lines.append("")
    lines.append(f"PDF ({len(o.pdfs)}), пластин {o.plates}:")
    for pdf in o.pdfs:
        renamed = "" if pdf.new_name == pdf.name else "   (получит номер)"
        lines.append(f"  {pdf.plates:>4}   {pdf.new_name}{renamed}")
    lines.append("")
    lines.append("В CRM:")
    for row in p.rows:
        line = f"  • {row.what}: {row.product_text} · {row.quantity} шт"
        if row.entered:
            line += f"   — уже в CRM ({row.entered.short()}), F9 её не внесёт"
        lines.append(line)
    company = p.company or "не определено"
    lines.append(f"  предприятие: {company}" + (f" ({p.company_from})" if p.company_from else ""))
    if p.payment:
        lines.append(f"  Н/П: {p.payment} ({p.payment_from or LAST_ROW})")
    lines.append(f"  заказчик в имени PDF: «{o.client or '?'}»")
    for note in o.notes:
        lines.append(f"  {note}")
    lines.append("")
    lines.append("«Причина»:")
    lines.extend("  " + line for line in p.reason.split("\n"))
    waits = list(p.waits)
    if not p.crm_read:
        if not p.company:
            waits.append(f"предприятие для заказчика «{o.client or '?'}» — по истории CRM или вопрос «Чей это заказ?»")
        checks = [] if p.payment else [f"Н/П — {LAST_ROW}"]
        if o.order_id is not None:
            checks.append("нет ли этой папки в CRM")
        if checks:
            waits.append("; и ".join(checks))
    else:
        if not p.company:
            waits.append(f"предприятие: {p.company_note} → F9 спросит «Чей это заказ?»")
        elif not p.payment:
            waits.append(f"Н/П: {p.payment_note} → F9 спросит в окне «Чей это заказ?»")
    if waits:
        lines.append("")
        lines.append("F9 ещё определит:")
        lines.extend(f"  • {w}" for w in waits)
    return "\n".join(lines)


def preview(path: str, settings: CtpCrm, disk: ctp.Disk, today: datetime.date | None = None,
            products: list[Product] | None = None, next_id: str | None = None,
            reader: CrmReader | None = None) -> Plan | ctp_again.Check:
    """Shift+F9: read the folder and make the plan; changes nothing.  Raises Refusal.  A folder in ГОТОВ is
    compared with the CRM instead, and so is one that has changed since it was entered.

    ``reader``: the CRM's database (None: not set up — the plan says what is left to find out).  If it
    can't be read, Shift+F9 still shows the folder and says why."""
    today = today or datetime.date.today()
    order = ctp.read_order(path, settings.roots, disk, today=today, copies=settings.copies,
                           past_days=settings.past_days)
    if order.location.done:
        if reader is None:
            raise Refusal("Папка в «ГОТОВ» — внесена раньше. Чтобы сверить её с CRM, заполните «Чтение CRM» в "
                          "настройках Switcher.")
        return ctp_again.check(order, reader, settings, today, disk)
    check = None
    if order.order_id and reader is not None:
        try:
            check = ctp_again.check(order, reader, settings, today, disk)
        except ReadFailed:
            pass                       # the plan says it below
        else:
            if check.in_the_way:
                return check
    p = plan(order, settings, products, next_id)
    if reader is not None:
        try:
            consult(p, reader, today, check)
        except ReadFailed as failed:
            p.waits.append(f"чтение CRM не удалось: {failed}")
    return p
