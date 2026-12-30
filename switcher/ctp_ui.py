"""«Внести в CRM» on screen: F9 / Shift+F9 in Explorer or RustyFiles, the answer windows and the tip at the cursor.
Ctrl+Shift+F9 opens the list of all the selected folders (ctp_batch.py, ctp_batch_ui.py).
«Подсчёт пластин» (F8 / Shift+F8, ctp_plates.py) comes the same way.

The keyboard hook (platform/windows.py) calls ``press`` on a thread of its own when the key is
pressed in one of their windows; the work (reading the folder, the share, the CRM) runs there, each press in its
turn (ctp_line.py), and only showing the answer goes to the Tk thread (``Ui.call``).

What the first press of a day would wait for — the login, the CRM's form, half a year of its rows, the numbers in the
folders of two months — is done before it (``keep_ready``, and after F8, which comes before F9).
"""

from __future__ import annotations

import datetime
import functools
import logging
import os
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable

from . import ctp_batch, ctp_enter, ctp_number, ctp_plates, ctp_run, rustyfiles
from .ctk import ctk
from .ctp import LocalDisk, Refusal, Trouble, locate, long_path, split
from .ctp_crm import Crm
from .ctp_line import Busy, Line, Turn
from .ctp_reader import Reader
from .ctp_spent import ANSWER, DATABASE, PAGES, PAUSE, SHARE, Spent

log = logging.getLogger(__name__)

TITLE = "Внести в CRM"
PLATES = "Подсчёт пластин"
TIP_SECONDS = 4.5
ASK_MINUTES = 15            # «Чей это заказ?» left open longer: the press gives up (nothing changed yet)
WINDOW_LINES = 32           # a longer text of an answer window gets a scroll bar
READY_SECONDS = 20          # how often it is looked whether there is something to get ready
NAMES_IN_TIP = 3            # folders that wait for their turn: so many are named
ROOM_SECONDS = 1.0          # this minute has had its rows (the fuse): how often it is looked whether there is room again
NO_READER = "Не заполнено «Чтение CRM» в настройках Switcher: без проверки «уже внесено» F9 не вносит."


class CrmKeys:
    def __init__(self, app, ui, platform=None):
        self.app, self.ui = app, ui
        self.line = Line()
        self.tip = Tip(ui)
        self._telling = threading.Lock()
        self._at_work = ("", "")        # what is being done, and with which folder: the tip says it
        self._asking = threading.Lock()
        self._question = ""             # the folder «Чей это заказ?» is asked about …
        self._dialog = None             # … and its window
        self._list = None               # the window of Ctrl+Shift+F9 (ctp_batch_ui.BatchWindow)
        self.reader: Reader | None = None
        self.crm: Crm | None = None
        self._access: tuple = ()        # the settings the two were made with
        self._checking = threading.Lock()
        self._checked: tuple | None = None      # the CRM whose login and form are known to be right, and the day …
        self._unready: tuple | None = None      # … or that get_ready got no answer from: only a press asks it again
        self._journal: ctp_enter.Journal | None = None
        self.platform = platform        # tests: what Explorer and the share are (default: this PC's)

    def start(self) -> None:
        self.app.backend.explorer_press = self.press
        self.apply()

    def apply(self) -> None:
        """The keys of the current settings (called again when they change)."""
        settings = self.app.config.ctp_crm
        self.app.backend.explorer_keys = ctp_run.explorer_keys(settings)
        access = (settings.reader_host, settings.reader_port, settings.reader_user, settings.reader_password,
                  settings.reader_database, settings.crm_url, settings.crm_login, settings.crm_password)
        if access != self._access or self.crm is None:
            self._access = access
            self.reader = Reader(settings) if settings.reader_host.strip() else None
            self.crm = Crm(settings)
        else:                           # what they have read is still right
            self.crm.settings = settings
            if self.reader:
                self.reader.settings = settings

    def journal(self) -> ctp_enter.Journal:
        if self._journal is None:
            self._journal = ctp_enter.Journal.of(self.app.profile)
        return self._journal

    # -- what a press would wait for, before it ---------------------------------------------------

    def keep_ready(self) -> None:
        """A thread of its own, for as long as the program runs: get_ready once after the start, after the settings
        change and every new day, and the connection to the database is kept."""
        p, seen, done = self.platform or _ThisPc(), None, None
        while True:
            time.sleep(READY_SECONDS)
            if not self.app.config.ctp_crm.enabled or self.reader is None:
                continue
            now = (self.crm, p.today())
            if now == done:
                self.reader.keep()
            elif now == seen:           # the second look: after a start or a sleep the network needs a moment
                done, spent = now, Spent()
                if self.get_ready(p.today()):
                    log.info("CRM: ready for F9, it took %s", spent.text())
            seen = now

    def get_ready(self, today: datetime.date, location=None, disk=None) -> bool:
        """``location``: an order folder F9 may come to next.  Whatever fails here, the press will do and say."""
        reader, crm = self.reader, self.crm
        if reader is None or self._unready == (crm, today):
            return False
        try:
            self._check(reader, crm, today)
            reader.get_ready(today)
            if location:
                ctp_number.highest_id(location, disk, today)
        except Refusal as refusal:
            log.info("CRM: not ready for F9: %s", refusal)
            self._unready = crm, today
            return False
        return True

    def _check(self, reader, crm, today: datetime.date) -> None:
        """The login and the CRM's form are right: once a day."""
        with self._checking:
            if self._checked != (self.crm, today):
                crm.check(reader)
                self._checked = self.crm, today

    # -- a press (its own thread) -----------------------------------------------------------------

    def press(self, action: str, hwnd: int) -> None:
        turn = self.line.join(signs=action == ctp_run.COUNT)
        title = PLATES if action in (ctp_run.COUNT, ctp_run.SHOW_COUNT) else TITLE
        self._in_turn(turn, lambda: self._press(turn, action, hwnd, title), title)

    def again(self, path: str, p, answer: str) -> None:
        """The button of a «changed» window (the Tk thread): F9 on the same folder with the answer."""
        turn = self.line.join()
        self.in_background(lambda: self._in_turn(turn, lambda: self._enter_in_turn(turn, path, p, answer=answer)))

    def _in_turn(self, turn: Turn, work: Callable[[], None], title: str = TITLE) -> None:
        try:
            work()
        except Busy:
            self.show_tip("Считаю пластины…  подождите")
        except Exception as exc:
            log.exception("«%s» failed", title)
            self.show_window(f"Не получилось: {exc}", title=title, error=True)
        finally:
            if turn.begun:
                self._at_work = "", ""
            self.line.leave(turn)
            self._show_line()

    def _press(self, turn: Turn, action: str, hwnd: int, title: str) -> None:
        p = self.platform or _ThisPc()
        settings, spent = self.app.config.ctp_crm, Spent()
        path = None
        try:
            chosen = self.line.selected(turn, lambda: p.selected(hwnd))
            if title == PLATES:
                if action == ctp_run.COUNT:
                    self.line.wait(turn)
                self._count(chosen, hwnd, p, show=action == ctp_run.SHOW_COUNT)
                return
            if action == ctp_run.ENTER_MANY:
                self._many(chosen, p)
                return
            path = ctp_run.pick(chosen, p.is_folder, p.network_path)
            if action == "show":
                plan = ctp_run.preview(path, settings, p.disk(), today=p.today(), reader=self.reader)
        except rustyfiles.SwitchedOff as off:
            log.info("CRM %s: RustyFiles does not tell what is selected: its switch is off", action)
            program = off.program           # (the name «off» is gone once the block ends)
            self.show_window(str(off), title=title, error=True, actions=[
                ("Показать переключатель", lambda: p.show_the_switch(program))] if program else ())
            return
        except ctp_run.Several as several:
            log.info("CRM %s: %d folders are selected", action, len(chosen))
            if not settings.enabled:
                self.show_window(str(several), title=title, error=True)
                return
            self.show_window(f"{several}\n\nЧтобы внести сразу все, нажмите Ctrl+Shift+{ctp_run.key_name(settings)} или "
                             "кнопку «Открыть список»: Switcher покажет, что и на какое предприятие внесёт. Пока в "
                             "списке не нажато «Внести», ничего не вносится.", title=title,
                             actions=[("Открыть список", lambda: self.in_background(lambda: self._many(chosen, p)))])
            return
        except Refusal as refusal:
            log.info("CRM %s: refused: %s (folder: %s)", action, refusal, path or "-")
            self.show_window(str(refusal), title=title, error=True)
            return
        if action == "show":
            log.info("CRM show: %s", plan.order.path)
            text = ctp_run.describe(plan)
            if not settings.enabled:
                text = ctp_run.key_off_note(settings) + "\n\n" + text
            self.show_window(text, title=f"{TITLE} — что сделает F9")
            return
        self._enter_in_turn(turn, path, p, spent)

    def _enter_in_turn(self, turn: Turn, path: str, p, spent: Spent | None = None, answer: str = "") -> None:
        if not self.line.take(turn, path):
            self.show_tip(f"«{_short(path)}» уже вносится.")
            return
        if not self.line.first(turn):
            spent = None                        # its time is counted from its turn on
            self._show_line()
            self.ui.call(self._question_to_the_front)
            self.line.wait(turn)
            if turn.dropped:
                return
        self._enter(turn, p, answer, spent)

    def _renamed(self, p) -> Callable[[str, str], None]:
        """Tells the file manager, and those who wait, the new name of a folder."""
        def renamed(old: str, new: str) -> None:
            self.line.renamed(p.network_path(old), p.network_path(new))
            if self._list:
                self._list.batch.renamed(p.network_path(old), p.network_path(new))
            if p.renamed:
                p.renamed(old, new)

        return renamed

    def _count(self, chosen: list[str] | None, hwnd: int, p, show: bool = False, new_files: bool | None = None,
               anyway: bool = False) -> None:
        """F8: the selected folders are signed with their plates.  ``show``: only how they are counted.  The answers of
        its window: ``new_files`` — whether a PDF without the order's number counts, ``anyway`` — sign it though the
        plates of some PDF are not understood."""
        if chosen is None:
            raise Refusal("Не вижу, что выделено в этом окне. Выделите папку заказа и нажмите ещё раз.")
        if not chosen:
            raise Refusal("Выделите папку заказа и нажмите F8 (Shift+F8 — только показать подсчёт). Можно выделить сразу "
                          "несколько.")
        roots, disk = self.app.config.ctp_crm.roots, p.disk()
        looks = [ctp_plates.look(path, roots, disk, p.is_folder, p.network_path, bool(new_files)) for path in chosen]
        if show:
            self.show_window("\n\n".join(seen.explain() for seen in looks), title=f"{PLATES} — как посчитано")
            return
        problems, new, unclear, done, renamed = [], [], [], [], []
        for seen in looks:
            if seen.problem:
                problems.append(seen.problem)
            elif seen.found.fresh and new_files is None:
                new.append(seen)
            elif seen.signed:
                done.append(f"«{seen.name}» — уже подписана.")
            elif seen.found.unknown and not anyway:
                unclear.append(seen)
            else:
                try:
                    renamed.append(ctp_plates.sign(seen, p.files()))
                except Refusal as refusal:
                    problems.append(str(refusal))
                    continue
                log.info("plates: %s → %s", seen.path, seen.new_name)
                self._renamed(p)(seen.path, renamed[-1])
                done.append(f"«{seen.new_name}»  {seen.found.sum()}".rstrip())
        problems += [seen.new_files() for seen in new] or [seen.question() for seen in unclear]
        if problems:
            log.info("plates: %s", " / ".join(problems).replace("\n", " "))
            if done:
                problems.append("Готово:\n" + "\n".join(done))
            asked = [seen.path for seen in new + unclear]        # (the unclear ones get their own question after this one)

            def answer(**answers) -> Callable[[], None]:
                def work(turn: Turn) -> None:
                    self.line.wait(turn)
                    self._count(asked, hwnd, p, **answers)

                def pressed() -> None:
                    turn = self.line.join(signs=True)
                    self.in_background(lambda: self._in_turn(turn, lambda: work(turn), PLATES))

                return pressed

            self.show_window("\n\n".join(problems), title=PLATES, error=True, actions=[
                ("Новые — посчитать", answer(new_files=True)), ("Не считать их", answer(new_files=False))] if new else [
                ("Всё равно подписать", answer(new_files=new_files, anyway=True))] if unclear else ())
        else:
            self.show_tip("\n".join(done))
        if len(chosen) == len(renamed) == 1:
            p.select_again(hwnd, renamed[0])
        if renamed and self.app.config.ctp_crm.enabled:              # F9 comes next
            self.in_background(lambda: self._ready_for(renamed[0], p))

    def _ready_for(self, path: str, p) -> None:
        try:
            where = locate(p.network_path(path), self.app.config.ctp_crm.roots)
        except Refusal:
            return
        self.get_ready(p.today(), where, p.disk())

    def enter(self, path: str, settings, p, ask, answer: str = "", spent: Spent | None = None, shown=None,
              wait: Callable[[str], None] | None = None) -> ctp_enter.Result:
        """The whole press on one folder (ctp_enter.enter), with its time in the journal."""
        spent, today = spent or Spent(), p.today()
        if self.reader is None:
            raise Trouble(NO_READER)
        reader, crm = spent.watch(DATABASE, self.reader), spent.watch(PAGES, self.crm)

        def asked(plan, companies):
            with spent.on(ANSWER):
                return ask(plan, companies)

        def paused(why: str) -> None:
            with spent.on(PAUSE):
                wait(why)

        self._check(reader, crm, today)
        result = ctp_enter.enter(path, settings, spent.watch(SHARE, p.disk()), spent.watch(SHARE, p.files()), reader, crm,
                                 self.journal(), today=today, ask=asked if ask else None, counter=p.counter(settings),
                                 renamed=self._renamed(p), changed=p.changed, make_dir=p.make_dir, answer=answer,
                                 shown=shown, wait=paused if wait else None)
        self._unready = None
        self.journal().update(result.entry, spent=spent.text())
        log.info("CRM enter: %s; it took %s", result.summary().replace("\n", " / "), result.entry.spent)
        return result

    def _enter(self, turn: Turn, p, answer: str = "", spent: Spent | None = None) -> None:
        """F9 on one folder; the answer — the tip, or a window to close."""
        path, settings = turn.folder, self.app.config.ctp_crm        # (F8 may have signed it while it waited)
        log.info("CRM enter: %s%s", path, f" (answer: {answer})" if answer else "")
        what = "Сверяю с CRM" if _in_done(path, settings) else "Вношу"
        self._working(turn, what)

        def wait(why: str) -> None:
            self._working(turn, f"Жду ({why})" if why else what)
            if why:
                time.sleep(ROOM_SECONDS)
                self.line.give_way(turn)

        try:
            result = self.enter(path, settings, p, self.ask, answer, spent, wait=wait)
        except ctp_enter.Fuse as fuse:
            log.warning("CRM enter: the fuse switched F9 off: %s", fuse)
            self.fused(settings)
            self.show_window(str(fuse) + self._not_tried(fuse), error=True)
            return
        except ctp_enter.NotMoved as not_moved:
            entry = not_moved.entry         # (the name «not_moved» is gone once the block ends)
            log.info("CRM enter: entered before, not moved: %s", entry.folder)
            self.show_window(str(not_moved), error=True, actions=[("Перенести в ГОТОВ",
                                                                   lambda: self.finish(entry, p))])
            return
        except ctp_enter.Same as same:
            log.info("CRM enter: nothing to do: %s", same)
            self.show_tip(str(same))
            return
        except ctp_enter.Changed as changed:
            log.info("CRM enter: entered before: %s", str(changed).replace("\n", " / "))
            entry = changed.entry           # (the name «changed» is gone once the block ends)
            actions = [(label, functools.partial(self.again, path, p, answer)) for label, answer in changed.buttons]
            if entry:
                actions.append(("Перенести в ГОТОВ", lambda: self.finish(entry, p)))
            self.show_window(str(changed), title=f"{TITLE} — сверка с CRM", actions=actions)
            return
        except Refusal as refusal:
            log.info("CRM enter: refused: %s", refusal)
            self.show_window(str(refusal) + self._not_tried(refusal), error=True)
            return
        if result.remembered:
            self.ui.call(self._save_settings)
        if settings.copy_names:
            text = ctp_number.clipboard_text(result.order)
            self.ui.call(lambda: self._copy(text))
        if result.left:
            self.show_window(result.summary(), error=True, actions=[("Перенести в ГОТОВ",
                                                                     lambda: self.finish(result.entry, p))])
        else:
            self.show_tip(result.summary())

    # -- many folders (Ctrl+Shift+F9) ---------------------------------------------------------------

    def _many(self, chosen: list[str] | None, p) -> None:
        """The list of the selected folders; nothing is entered before «Внести» in it."""
        try:
            if self.reader is None:
                raise Refusal(NO_READER)
            paths, left_out = ctp_batch.pick(chosen, p.is_folder, p.network_path)
        except Refusal as refusal:
            log.info("CRM list: refused: %s", refusal)
            self.show_window(str(refusal), error=True)
            return
        log.info("CRM list: %d folders", len(paths))
        self.ui.call(lambda: self._open_list(ctp_batch.Batch(paths, left_out), p))

    def _open_list(self, batch: ctp_batch.Batch, p) -> None:
        """(the Tk thread)"""
        if self._list and self._list.batch.busy:
            self._list.to_the_front()
            self.show_tip("Сначала закончится этот список.")
            return
        if self._list:
            self._list.close()

        @functools.cache
        def products() -> list:
            self._check(self.reader, self.crm, p.today())
            return self.crm.products()

        def read(path: str):
            return ctp_batch.read(path, self.app.config.ctp_crm, p.disk(), p.today(), products(), self.reader)

        def go() -> None:
            if batch.begin():
                self.in_background(lambda: batch.look(read) if batch.unread else self._enter_list(batch, p))

        self._list = self.list_window(batch, go)
        go()

    def list_window(self, batch: ctp_batch.Batch, go: Callable[[], None]):
        from .ctp_batch_ui import BatchWindow

        def closed() -> None:
            self._list = None

        return BatchWindow(self.ui, batch, go, closed, self._question_to_the_front)

    def _enter_list(self, batch: ctp_batch.Batch, p) -> None:
        """«Внести» in the list (a thread of its own)."""
        def save() -> None:
            if batch.learnt:
                batch.learnt = False
                self.ui.call(self._save_settings)

        def ask(plan) -> ctp_enter.Choice | None:
            choice = self.ask(plan, self.reader.companies(), "Дальше")
            if choice and not self.reader.company_exists(choice.company):
                raise Refusal(f"В CRM нет предприятия «{choice.company}».")
            return choice

        def enter(item: ctp_batch.Item) -> ctp_enter.Result:
            save()
            return self._enter_from_list(batch, item, p)

        wanted = len(batch.chosen)
        batch.enter(ask, enter, self.app.config.ctp_crm)
        save()
        if not batch.asked_for:                     # «Чей это заказ?» was cancelled
            return
        log.info("CRM list: %s%s", batch.summary(), f"; stopped: {batch.trouble}" if batch.trouble else "")
        if self._list and self._list.batch is batch:
            self.show_tip(batch.summary())
            if batch.trouble or batch.failed:
                self.ui.call(self._list_to_the_front)
        else:                                       # the operator has closed the window
            left = wanted and len(batch.chosen)
            self.show_tip(batch.summary() + (f"\nНе внесены: {left}" if left else "")
                          + (f"\n{batch.trouble}" if batch.trouble else ""))

    def _list_to_the_front(self) -> None:
        if self._list:
            self._list.to_the_front()

    def _enter_from_list(self, batch: ctp_batch.Batch, item: ctp_batch.Item, p) -> ctp_enter.Result:
        """One folder of the list, in a turn of its own: F8 and F9 on other folders come in between."""
        settings = self.app.config.ctp_crm
        if not settings.enabled:                    # switched off meanwhile, or by the fuse
            raise Trouble(ctp_run.key_off_note(settings))
        turn = self.line.join(told=False)

        def wait(why: str) -> None:
            batch.waits, item.note = why, "жду следующую минуту…" if why else "вношу…"
            batch.changed()
            if why:
                batch.pause(ROOM_SECONDS)
                self.line.give_way(turn)

        try:
            if not self.line.take(turn, item.path):
                raise Refusal("Её уже вносит отдельное нажатие F9.")
            self.line.wait(turn)
            batch.pause(0)
            log.info("CRM enter: %s (from the list)", turn.folder)
            return self.enter(turn.folder, settings, p, None, shown=item.plan, wait=wait)
        except ctp_enter.Fuse:
            self.fused(settings)
            raise
        except Refusal as refusal:
            log.info("CRM enter: refused: %s", refusal)
            raise
        finally:
            batch.waits = ""
            self.line.leave(turn)
            self._show_line()

    def _not_tried(self, refusal: Refusal) -> str:
        """The CRM can't be reached, the counter is wrong…: the folders that wait would only get the same answer."""
        rest = self.line.drop_the_rest() if refusal.everyone else []
        if not rest:
            return ""
        log.info("CRM enter: not tried after that: %s", rest)
        return "\n\nПоэтому не внесены и те, что ждали своей очереди:\n" + "\n".join(f"• {split(path)[1]}" for path in rest)

    def fused(self, settings) -> None:
        """The fuse switched F9 off: it is an ordinary key again."""
        self.app.backend.explorer_keys = ctp_run.explorer_keys(settings)
        self.ui.call(self._fuse_off)

    def ask(self, plan, companies: list[str], ok_text: str = "Внести") -> ctp_enter.Choice | None:
        """«Чей это заказ?» on the Tk thread; the press waits for the answer (nothing is changed yet)."""
        from .ctp_dialogs import CompanyDialog

        answer: dict = {}
        answered = threading.Event()

        def reply(choice):
            answer["choice"] = choice
            answered.set()

        def show():
            try:
                self._dialog = CompanyDialog(self.ui.root, plan, companies, reply, payment_of=self.reader.payment,
                                             call=self.ui.call,
                                             remember_payment=self.app.config.ctp_crm.remember_payment,
                                             ok_text=ok_text)
            except Exception:
                reply(None)             # nobody can answer it
                raise

        def close():
            if not answered.is_set():
                self._dialog.close()

        with self._asking:                  # one question at a time
            self._question = plan.order.path
            self._show_line()
            self.ui.call(show)
            if not answered.wait(ASK_MINUTES * 60):
                self.ui.call(close)
            self._question = ""
            self._show_line()
        return answer.get("choice")

    def _question_to_the_front(self) -> None:
        """Another folder waits for the answer about this one."""
        if self._question and self._dialog:
            self._dialog.to_the_front()

    def finish(self, entry, p) -> None:
        """«Перенести в ГОТОВ» from a window (the Tk thread): the move runs on its own thread."""
        def work():
            try:
                target = ctp_enter.finish_move(entry, p.disk(), p.files(), self.journal(), p.make_dir, p.renamed)
                log.info("CRM: moved to %s", target)
                self.show_tip("Перенесена в «ГОТОВ».")
            except Refusal as refusal:
                self.show_window(str(refusal), error=True)

        self.in_background(work)

    @staticmethod
    def in_background(work: Callable[[], None]) -> None:
        threading.Thread(target=work, daemon=True).start()

    def _save_settings(self) -> None:
        """The settings' table learnt a client (the operator's answer, «запомнить»)."""
        from .paths import config_path

        try:
            self.app.config.save(config_path())
        except OSError:
            log.exception("could not save the settings")

    def _fuse_off(self) -> None:
        """The fuse switched F9 off: saved, and an open settings window must not switch it back on."""
        self._save_settings()
        window = getattr(self.ui, "window", None)
        try:
            if window is not None and window.winfo_exists():
                window.crm_page.var_enabled.set(False)
                window.config_copy.ctp_crm.enabled = False
        except (tk.TclError, AttributeError):
            pass

    def _copy(self, text: str) -> None:
        self.ui.root.clipboard_clear()
        self.ui.root.clipboard_append(text)

    # -- on screen ---------------------------------------------------------------------------------

    def show_window(self, text: str, title: str = TITLE, error: bool = False,
                    actions: list[tuple[str, Callable[[], None]]] = ()) -> None:
        """A window the operator closes; ``actions``: buttons (label, what it does — then the window closes)."""
        self.ui.call(lambda: self._window(text, title, error, list(actions)))

    def show_tip(self, text: str) -> None:
        self.ui.call(lambda: self.tip.answer(text))

    def show_work(self, text: str) -> None:
        """The tip says what is being done ("": nothing any more)."""
        self.ui.call(lambda: self.tip.work(text))

    def _working(self, turn: Turn, what: str) -> None:
        with self._telling:
            turn.begun = True
            self._at_work = what, turn.folder
        self._show_line()

    def _show_line(self) -> None:
        """What is being done, and which folders wait for their turn."""
        with self._telling:
            (what, folder), waiting = self._at_work, self.line.waiting()
            names = ", ".join(f"«{_short(path)}»" for path in waiting[:NAMES_IN_TIP])
            if len(waiting) > NAMES_IN_TIP:
                names += f" и ещё {len(waiting) - NAMES_IN_TIP}"
            if self._question == folder != "":
                what = "Жду ответа, чей это заказ:" if waiting else ""      # (the window says it itself)
            if not waiting:
                self.show_work(f"{what}…" if what else "")
            elif what:
                self.show_work(f"{what} «{_short(folder)}»…\nСледом: {names}")
            else:
                self.show_work(f"Внесу следом: {names}")

    def _window(self, text: str, title: str, error: bool, actions=()) -> None:
        from .gui import CARD_BG, DANGER, TEXT, _set_icon

        dark = int(ctk.get_appearance_mode() == "Dark")
        win = ctk.CTkToplevel(self.ui.root)
        _set_icon(win)
        win.title(title)
        win.attributes("-topmost", True)
        lines = text.split("\n")
        width = min(110, max(48, max(len(line) for line in lines) + 2))
        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=12, pady=10)      # first: a text too long never hides the buttons
        box = tk.Text(win, wrap="word", width=width, height=max(4, len(lines) + 1), borderwidth=0, padx=12, pady=10,
                      font=("Segoe UI", 10) if sys.platform == "win32" else None)
        box.insert("1.0", text)
        box.configure(state="disabled", foreground=(DANGER if error else TEXT)[dark], background=CARD_BG[dark])
        box.pack(side="left", fill="both", expand=True, padx=8, pady=(8, 0))
        win.update_idletasks()                   # now it is known how the long lines wrap
        shown = box.count("1.0", "end", "displaylines")
        shown = (shown[0] if isinstance(shown, tuple) else shown) or len(lines)
        box.configure(height=min(WINDOW_LINES, max(4, shown + 1)))
        if shown > WINDOW_LINES:
            bar = ctk.CTkScrollbar(win, command=box.yview)
            bar.pack(side="right", fill="y", padx=(0, 4), pady=(8, 0), before=box)
            box.configure(yscrollcommand=bar.set)

        def copy():
            win.clipboard_clear()
            win.clipboard_append(text)

        def close(_event=None):
            win.destroy()

        ctk.CTkButton(row, text="Закрыть", width=110, command=close).pack(side="right")
        ctk.CTkButton(row, text="Копировать", width=110, fg_color="transparent", border_width=1,
                      text_color=TEXT, command=copy).pack(side="right", padx=8)
        for label, action in actions:
            def run(action=action):
                close()
                action()

            ctk.CTkButton(row, text=label, width=150, command=run).pack(side="left", padx=(0, 8))
        win.bind("<Escape>", close)
        win.bind("<Return>", close)
        win.after(50, lambda: (win.lift(), win.focus_force()))


class Tip:
    """The yellow tip at the cursor: the answers of the last presses, TIP_SECONDS each, and what is being done, until it is.
    Above the cursor: the folders under it are the next ones the operator clicks on."""

    def __init__(self, ui, clock: Callable[[], float] = time.monotonic):
        self.ui, self._clock = ui, clock
        self.window: tk.Toplevel | None = None
        self._label: tk.Label | None = None
        self._answers: list[tuple[float, str]] = []              # until when each is shown
        self._work = ""
        self._after = None

    def answer(self, text: str) -> None:
        if not self._work:                                       # nothing is waited for: this answer takes the place
            self._answers.clear()                                # of the ones before it
            self._close()
        self._answers.append((self._clock() + TIP_SECONDS, text))
        self._show()

    def work(self, text: str) -> None:
        if text and not self._work:                              # a press: at the cursor, and without the old answers
            self._answers.clear()
            self._close()
        if text != self._work:
            self._work = text
            self._show()

    @property
    def text(self) -> str:
        return "\n".join([text for _, text in self._answers] + ([self._work] if self._work else []))

    def _show(self) -> None:
        root = self.ui.root
        if self._after is not None:
            root.after_cancel(self._after)
            self._after = None
        self._answers = [(until, text) for until, text in self._answers if until > self._clock()]
        if not self.text:
            self._close()
            return
        if self.window is None or not self.window.winfo_exists():
            self._open()
        self._label.configure(text=self.text)
        self._place()
        if self._answers:
            self._after = root.after(max(20, int(1000 * (self._answers[0][0] - self._clock())) + 20), self._show)

    def _open(self) -> None:
        tip = self.window = tk.Toplevel(self.ui.root)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        self._label = tk.Label(tip, justify="left", background="#FFFFE1", foreground="#1B1B1B", borderwidth=1,
                               relief="solid", padx=8, pady=4,
                               font=("Segoe UI", 10) if sys.platform == "win32" else None)
        self._label.pack()
        self._label.bind("<Button>", lambda _e: self._close())   # it is in the way
        self._at = tip.winfo_pointerxy()

    def _place(self) -> None:
        x, y = self._at
        above = y - self._label.winfo_reqheight() - 14
        self.window.geometry(f"+{x + 16}+{above if above >= self.window.winfo_vrooty() else y + 20}")

    def _close(self) -> None:
        if self.window is not None:
            self.window.destroy()
            self.window = None


def _short(path: str, most: int = 50) -> str:
    """A folder's name for the tip: a long one without its middle (the plates are at its end)."""
    name = " ".join(split(path)[1].split())
    return name if len(name) <= most else f"{name[:most - 15]}…{name[-14:]}"


def _in_done(path: str, settings) -> bool:
    """The folder is in ГОТОВ / НА МАШИНАХ: F9 compares it with the CRM first."""
    try:
        return locate(path, settings.roots).done
    except Refusal:                 # the press itself says why
        return False


class _ThisPc:
    """The file managers and the share of this computer (Windows)."""

    def __init__(self):
        from .platform import win_explorer, win_rustyfiles

        self.explorer, self.rustyfiles = win_explorer, win_rustyfiles
        self.is_folder, self.network_path = win_explorer.is_folder, win_explorer.network_path
        self.renamed, self.changed = win_explorer.renamed, win_explorer.changed
        self.show_the_switch = win_rustyfiles.show_the_switch

    def selected(self, hwnd: int) -> list[str] | None:
        """What is selected in the window the key was pressed in."""
        return (self.rustyfiles if self.rustyfiles.is_rustyfiles(hwnd) else self.explorer).selected(hwnd)

    def select_again(self, hwnd: int, path: str) -> None:
        """The window is on the folder under its new name: F9 pressed next gets that one."""
        manager = self.rustyfiles if self.rustyfiles.is_rustyfiles(hwnd) else self.explorer
        if not manager.select_again(hwnd, path):
            log.info("plates: %s is not selected again", path)

    @staticmethod
    def disk():
        return LocalDisk()

    @staticmethod
    def files():
        return ctp_number.LocalFiles()

    @staticmethod
    def make_dir(path: str) -> None:
        os.makedirs(long_path(path), exist_ok=True)

    @staticmethod
    def counter(settings):
        return None                 # ctp_enter opens the settings' counter file

    @staticmethod
    def today() -> datetime.date:
        return datetime.date.today()


def start_crm_keys(ui, app) -> CrmKeys | None:
    """F9 / Shift+F9 and F8 / Shift+F8 in Explorer and RustyFiles (Windows only)."""
    if sys.platform != "win32":
        return None
    try:
        keys = CrmKeys(app, ui)
        keys.start()
        threading.Thread(target=keys.keep_ready, name="switcher-crm-ready", daemon=True).start()
        return keys
    except Exception:
        log.exception("could not start «Внести в CRM»")
        return None
