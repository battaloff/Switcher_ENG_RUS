"""Ctrl+Shift+F9: several order folders into the CRM (the user: «Можно ли пакетно вносить в CRM через ctrl+shift+F9?»).

It is money, so the folders are only read first, each compared with the CRM, and the operator sees the list: what would
be entered, for whom, and which folders would not be and why.  «Внести» then enters the marked ones one after another
the way F9 does (ctp_enter.enter): with every check once more, a number and an entry in the journal of its own — and
only what the list has shown.  Whatever F9 has a question about (the CRM has the order, but not as it is now; a copy of
a folder) is left to F9 on that folder; only «Чей это заказ?» is asked here, for all of them before the first is entered.

A folder that can't be entered doesn't stop the others; what every next one would meet too (no network, the CRM or the
counter does not answer) stops the list, and the rest can be entered from it later.

Pure: ctp_ui.CrmKeys gives what reads a folder, asks and enters; the window is ctp_batch_ui.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import ctp_again, ctp_enter, ctp_run
from .ctp import GROUP, Refusal, Trouble, client_key, split, unnumbered
from .ctp_enter import Choice, Result
from .ctp_run import Plan

log = logging.getLogger(__name__)

MOST = 100                    # folders at a time: a day has fewer
NAMED = 3                     # so many of the things that are no order folders are named

# a folder: not looked at yet; may be entered; nothing to enter; F9 on it alone has a question; may not be entered …
WAITS, READY, THERE, ALONE, REFUSED = "waits", "ready", "there", "alone", "refused"
# … at work; entered; it did not go in
WORK, ENTERED, FAILED = "work", "entered", "failed"

# the list: the folders are being read; the operator looks at it; «Чей это заказ?» is open; they are being entered
LOOKING, LIST, ASKING, ENTERING = "looking", "list", "asking", "entering"


class Stopped(Refusal):
    """«Остановить» was pressed while the folder waited."""


def plural(number: int, one: str, few: str, many: str) -> str:
    """«1 папка», «3 папки», «12 папок»."""
    last, two = number % 10, number % 100
    word = one if last == 1 and two != 11 else few if 2 <= last <= 4 and not 12 <= two <= 14 else many
    return f"{number} {word}"


def _folders(number: int) -> str:
    return plural(number, "папка", "папки", "папок")


def pick(paths: list[str] | None, is_folder: Callable[[str], bool],
         network_path: Callable[[str], str]) -> tuple[list[str], list[str]]:
    """The order folders among what is selected in the file manager (as network paths), and the names of the rest: files,
    the day's ГОТОВ …  Refusal when there is nothing to look at."""
    if paths is None:
        raise Refusal("Не вижу, что выделено в этом окне. Выделите папки заказов и нажмите ещё раз.")
    if not paths:
        raise Refusal("Ничего не выделено. Выделите папки заказов, которые надо внести.")
    if len(paths) > MOST:
        raise Refusal(f"Выделено {len(paths)}, а за один раз можно {_folders(MOST)}. Выделите меньше.")
    folders, rest = [], []
    for path in paths:
        name = split(path)[1]
        if GROUP.match(name) or not path or not is_folder(path):
            rest.append(name)
        else:
            folders.append(network_path(path))
    if not folders:
        raise Refusal("Среди выделенного нет папок заказов.")
    return folders, rest


def read(path: str, settings, disk, today, products, reader) -> Plan | ctp_again.Check:
    """What F9 would do with the folder; Refusal — nothing, and why."""
    seen = ctp_run.preview(path, settings, disk, today, products, reader=reader)
    if isinstance(seen, Plan) and not seen.crm_read:
        raise Trouble(seen.waits[-1][:1].upper() + seen.waits[-1][1:])
    return seen


@dataclass(eq=False)
class Item:
    """One folder of the list."""
    path: str
    state: str = WAITS
    note: str = ""                             # the state in a few words
    text: str = ""                             # … and all there is to say
    chosen: bool = False                       # it is to be entered
    asked_for: bool = False                    # … and «Внести» was pressed then
    plan: Plan | None = None
    result: Result | None = None

    def put(self, state: str, note: str = "", text: str = "") -> None:
        self.state, self.note, self.text = state, note, text or note

    @property
    def name(self) -> str:
        return " ".join(split(self.path)[1].split())

    @property
    def may_be_chosen(self) -> bool:
        return self.plan is not None and self.state in (READY, FAILED)

    @property
    def company(self) -> str:
        if self.result:
            return f"{self.result.entry.company} · {self.result.entry.payment}"
        if not self.plan:
            return ""
        return f"{self.plan.company} · {self.plan.payment or '?'}" if self.plan.company else "?"

    @property
    def what(self) -> str:
        """«1030 x 790 · 8 шт + обжиг»; of an order that is there in part, only the rest: «обжиг · 8 шт»."""
        if not self.plan:
            return ""
        rows = [row for row in self.plan.rows if row.entered is None or self.result]
        size = [row.product_text.split(" - ")[0].strip() for row in rows if row.what != ctp_again.BURN]
        burn = [ctp_again.BURN for row in rows if row.what == ctp_again.BURN]
        if not size:
            return " · ".join([*burn, f"{self.plan.order.plates} шт"])
        return " + ".join([f"{size[0]} · {self.plan.order.plates} шт", *burn])

    @property
    def details(self) -> str:
        """All about the folder: what F9 would do with it (as Shift+F9 has it), or what came of it."""
        if self.state == ENTERED:
            left = f"{self.result.left}\n\n" if self.result.left else ""
            return left + ctp_enter.entry_details(self.result.entry)
        if self.state in (READY, WORK) and self.plan:
            return ctp_run.describe(self.plan)
        return self.text


def _first_line(refusal: Refusal) -> str:
    return str(refusal).split("\n")[0]


class Batch:
    """The list.  ``look`` and ``enter`` run on a thread of their own; ``changed`` is called after every step."""

    def __init__(self, paths: list[str], left_out: list[str] = (), clock: Callable[[], float] = time.monotonic):
        self.items = [Item(path) for path in paths]
        self.left_out = list(left_out)
        self.stage = LIST
        self.trouble = ""                      # what has stopped it
        self.stopping = False                  # «Остановить» was pressed
        self.waits = ""                        # why nothing goes on: this minute has had its rows
        self.seconds = 0.0                     # how long the entering took
        self.learnt = False                    # an answer went into the settings' tables: they are to be saved
        self.changed: Callable[[], None] = lambda: None
        self._stop = threading.Event()
        self._clock = clock

    # -- the operator -------------------------------------------------------------------------------------

    def begin(self) -> bool:
        """The main button (or Enter): ``look`` or ``enter`` is to follow.  False: something is being done already."""
        if not self.button:
            return False
        self.stage = LOOKING if self.unread else ASKING
        self._stop.clear()
        self.stopping, self.trouble = False, ""
        return True

    def toggle(self, item: Item) -> None:
        """✓ of a folder on or off."""
        if self.stage == LIST and item.may_be_chosen:
            item.chosen = not item.chosen
            self.changed()

    def stop(self) -> None:
        """No more folders; the one at work is finished."""
        self.stopping = True
        self._stop.set()
        self.changed()

    def stopped(self) -> bool:
        return self._stop.is_set()

    def pause(self, seconds: float) -> None:
        """A folder waits; Stopped when «Остановить» is pressed meanwhile."""
        if self._stop.wait(seconds):
            raise Stopped("Остановлено.")

    def renamed(self, old: str, new: str) -> None:
        """Switcher has renamed or moved a folder (F8, F9 on it alone, or this list)."""
        for item in self.items:
            if item.path.casefold() == old.casefold():
                item.path = new

    # -- reading ------------------------------------------------------------------------------------------

    @property
    def unread(self) -> list[Item]:
        return [item for item in self.items if item.state == WAITS]

    def look(self, read: Callable[[str], Plan | ctp_again.Check]) -> None:
        """The folders are read and compared with the CRM; nothing changes."""
        for item in self.unread:
            if self.stopped():
                return
            item.note = "смотрю…"
            self.changed()
            try:
                self._look_at(item, read(item.path))
            except ctp_run.InCrm as there:
                item.put(THERE, "уже в CRM", str(there))
            except Refusal as refusal:
                if refusal.everyone:
                    item.note, self.trouble = "", str(refusal)
                    break
                item.put(REFUSED, _first_line(refusal), str(refusal))
            except Exception as exc:
                log.exception("could not look at %s", item.path)
                item.put(REFUSED, f"Не получилось: {exc}")
        self.stage = LIST
        self.changed()

    def _look_at(self, item: Item, seen: Plan | ctp_again.Check) -> None:
        if isinstance(seen, ctp_again.Check):
            if seen.plain:
                item.put(THERE, "в CRM то же самое", seen.text())
            else:
                item.put(ALONE, "отличается от CRM — нажмите F9 на ней", seen.text())
            return
        item.plan = seen
        files = {unnumbered(pdf.name) for pdf in seen.order.pdfs}
        twin = next((other for other in self.items if other.plan and other is not item
                     and {unnumbered(pdf.name) for pdf in other.plan.order.pdfs} == files), None)
        if twin:
            item.plan = None
            item.put(ALONE, "те же файлы, что в другой папке",
                     f"В папке те же файлы, что в «{twin.name}»: похоже на копию. Вместе они не вносятся. Если это "
                     "отдельный заказ, внесите папку отдельно: F9 на ней.")
            return
        item.put(READY)
        item.chosen = True
        self._say_whose(item)

    @staticmethod
    def _say_whose(item: Item) -> None:
        plan = item.plan
        item.note = ("спрошу, чей это заказ" if not plan.company else "спрошу, Н или П" if not plan.payment else
                     "будет внесена")

    # -- entering -----------------------------------------------------------------------------------------

    @property
    def chosen(self) -> list[Item]:
        return [item for item in self.items if item.chosen]

    @property
    def entered(self) -> list[Item]:
        return [item for item in self.items if item.state == ENTERED]

    @property
    def asked_for(self) -> list[Item]:
        return [item for item in self.items if item.asked_for]

    @property
    def failed(self) -> list[Item]:
        """Folders the operator wanted in the CRM and that did not get there."""
        return [item for item in self.asked_for if item.state != ENTERED and not item.chosen]

    @property
    def busy(self) -> bool:
        """The window can't be left now: it is asking or entering."""
        return self.stage in (ASKING, ENTERING)

    def enter(self, ask: Callable[[Plan], Choice | None], enter: Callable[[Item], Result], settings) -> None:
        """The marked folders go into the CRM; the questions come first, and nothing is entered if one is cancelled."""
        if self._ask_whose(ask, settings):
            self._enter_chosen(enter)
        self.stage, self.stopping = LIST, False
        self.changed()

    def _ask_whose(self, ask, settings) -> bool:
        for item in self.chosen:
            if item.plan.company and item.plan.payment:         # (an answer before this one may have been for it too)
                continue
            item.note = "жду ответа"
            self.changed()
            try:
                choice = ask(item.plan)
            except Refusal as refusal:
                item.put(FAILED, _first_line(refusal), str(refusal))
                choice = None
            else:
                item.put(READY)
                self._say_whose(item)
            if choice is None:
                item.chosen = False
                return False
            self._answered(item, choice, settings)
        return True

    def _answered(self, item: Item, choice: Choice, settings) -> None:
        """The answer is for the client's other folders too when it is to be remembered; Н/П — for the company's."""
        client, was = client_key(item.plan.order.client), item.plan.company
        self.learnt |= bool(ctp_enter.take_answer(item.plan, choice, settings))
        same = dataclasses.replace(choice, remember=False)
        for other in self.items:
            plan = other.plan
            if plan and (not plan.company and not was and choice.remember and client
                         and client_key(plan.order.client) == client
                         or plan.company == choice.company and not plan.payment):
                ctp_enter.take_answer(plan, same, settings)
            if plan and other.state == READY:
                self._say_whose(other)

    def _enter_chosen(self, enter) -> None:
        self.stage, start, before = ENTERING, self._clock(), self.seconds
        for item in self.items:
            item.asked_for = item.asked_for or item.chosen
        for item in self.chosen:
            if self.stopped():
                break
            state = item.state, item.note, item.text
            item.put(WORK, "вношу…")
            self.changed()
            try:
                item.result = enter(item)
            except Stopped:
                item.put(*state)
                break
            except (ctp_run.InCrm, ctp_enter.NotMoved, ctp_enter.Same) as there:
                item.put(THERE, "уже в CRM", str(there))
            except ctp_enter.Changed as changed:
                item.put(ALONE, "отличается от CRM — нажмите F9 на ней", changed.elsewhere)
            except Refusal as refusal:
                item.put(FAILED, _first_line(refusal), str(refusal))
                if refusal.everyone:                            # it stays marked: «Внести остальные» tries it again
                    self.trouble = str(refusal)
                    break
            except Exception as exc:
                log.exception("could not enter %s", item.path)
                item.put(FAILED, f"Не получилось: {exc}")
                self.trouble = f"Не получилось: {exc}"
                item.chosen = False
                break
            else:
                item.put(ENTERED, " · ".join(filter(None, [
                    "внесена", ctp_enter.money(ctp_enter.total(item.result.entry.rows) or "")]))
                    + (" → ГОТОВ" if item.result.moved else ", но не перенесена" if item.result.left else ""))
            item.chosen = False
            self.seconds = before + self._clock() - start
            self.changed()
        self.seconds = before + self._clock() - start

    # -- what the window says --------------------------------------------------------------------------------

    @property
    def progress(self) -> float:
        """0 … 1 of what is being done."""
        if self.stage == LOOKING:
            return 1 - len(self.unread) / len(self.items)
        wanted = self.asked_for
        return sum(1 for item in wanted if not item.chosen) / len(wanted) if wanted else 0

    @property
    def title(self) -> str:
        if self.stage == LOOKING:
            return f"Смотрю папки: {len(self.items) - len(self.unread)} из {len(self.items)}"
        if self.stage == ASKING:
            return "Чей это заказ?"
        if self.stage == ENTERING:
            wanted = self.asked_for
            return f"Вношу: {min(len(wanted), 1 + sum(1 for item in wanted if not item.chosen))} из {len(wanted)}"
        if self.asked_for:
            return self.summary()
        if not self.chosen:
            return "Вносить нечего" if not self.unread else "Не удалось прочитать папки"
        plates = sum(item.plan.order.plates for item in self.chosen)
        return f"К внесению: {_folders(len(self.chosen))}, {plural(plates, 'пластина', 'пластины', 'пластин')}"

    def summary(self) -> str:
        """«Внесено 8 из 10 · 96 пластин · на 4 560 000 · за 11 с»."""
        text = f"Внесено {len(self.entered)} из {len(self.asked_for)}"
        if self.entered:
            plates = sum(item.plan.order.plates for item in self.entered)
            money = ctp_enter.money(sum(ctp_enter.total(item.result.entry.rows) for item in self.entered) or "")
            text += f" · {plural(plates, 'пластина', 'пластины', 'пластин')}" + (f" · на {money}" if money else "")
            text += f" · за {max(1, round(self.seconds))} с"
        return text

    @property
    def hint(self) -> str:
        """The line under the title."""
        if self.stage == ASKING:
            return "Ответьте в окне «Чей это заказ?». Пока ничего не внесено."
        if self.stage == ENTERING:
            if self.stopping:
                return "Останавливаю: закончу с этой папкой…"
            if self.waits:
                return (f"Жду: {self.waits}. Предел меняется в настройках Switcher: «Внести в CRM», карточка "
                        "«Предохранитель».")
            return "Можно работать дальше: F8 и F9 на других папках тоже сработают."
        if self.stage == LIST and self.trouble:
            return self.trouble
        if self.asked_for and self.stage == LIST:
            if self.chosen:
                return f"Не внесены ещё {_folders(len(self.chosen))}."
            return "Не внесённые — в списке, с причиной." if self.failed else "Всё внесено."
        text = "Пока ничего не внесено."
        if self.stage == LIST and self.chosen:
            text += " Проверьте предприятия. Лишнюю папку уберите щелчком по её галочке."
        if self.left_out:
            named = [f"«{name}»" for name in self.left_out[:NAMED] if name]
            more = f" и ещё {len(self.left_out) - len(named)}" if len(self.left_out) > len(named) else ""
            text += f" Не папки заказов, пропущены: {', '.join(named)}{more}."
        return text

    @property
    def button(self) -> str:
        """What the main button does now ("" — nothing)."""
        if self.stage != LIST:
            return ""
        if self.unread:
            return "Прочитать ещё раз"
        if not self.chosen:
            return ""
        return f"Внести остальные ({len(self.chosen)})" if self.asked_for else f"Внести {len(self.chosen)}"

    def as_text(self) -> str:
        """The list for the clipboard."""
        lines = [self.title, ""]
        for item in self.items:
            facts = " · ".join(filter(None, [item.company, item.what]))
            lines.append(f"{item.name} — " + "; ".join(filter(None, [facts, item.note])))
        return "\n".join(lines)
