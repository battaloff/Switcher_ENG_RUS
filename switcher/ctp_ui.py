"""«Внести в CRM» on screen: F9 / Shift+F9 in Explorer or RustyFiles, the answer windows and the tip at the cursor.
«Подсчёт пластин» (F8 / Shift+F8, ctp_plates.py) comes the same way.

The keyboard hook (platform/windows.py) calls ``press`` on a thread of its own when the key is
pressed in one of their windows; the work (reading the folder, the share, the CRM) runs there, and
only showing the answer goes to the Tk thread (``Ui.call``).
"""

from __future__ import annotations

import datetime
import functools
import logging
import os
import sys
import threading
import tkinter as tk
from collections.abc import Callable

from . import ctp_enter, ctp_number, ctp_plates, ctp_run, rustyfiles
from .ctk import ctk
from .ctp import LocalDisk, Refusal, locate, long_path
from .ctp_crm import Crm
from .ctp_reader import Reader

log = logging.getLogger(__name__)

TITLE = "Внести в CRM"
PLATES = "Подсчёт пластин"
TIP_SECONDS = 4.5
ASK_MINUTES = 15            # «Чей это заказ?» left open longer: the press gives up (nothing changed yet)
WINDOW_LINES = 32           # a longer text of an answer window gets a scroll bar


class CrmKeys:
    def __init__(self, app, ui, platform=None):
        self.app, self.ui = app, ui
        self._busy = threading.Lock()
        self._counting = False          # the press under way is F8's, a matter of a moment: F9 right after it waits
        self.tip: tk.Toplevel | None = None
        self._tip_after = None
        self.windows: list = []
        self.reader: Reader | None = None
        self.crm: Crm | None = None
        self._checked: datetime.date | None = None
        self._journal: ctp_enter.Journal | None = None
        self.platform = platform        # tests: what Explorer and the share are (default: this PC's)

    def start(self) -> None:
        self.app.backend.explorer_press = self.press
        self.apply()

    def apply(self) -> None:
        """The keys of the current settings (called again when they change)."""
        settings = self.app.config.ctp_crm
        self.app.backend.explorer_keys = ctp_run.explorer_keys(settings)
        # a new reader with the new settings (its cache of the history goes with the old one)
        self.reader = Reader(settings) if settings.reader_host.strip() else None
        self.crm = Crm(settings)
        self._checked = None            # the login and the CRM's form are checked again before the next press

    def journal(self) -> ctp_enter.Journal:
        if self._journal is None:
            self._journal = ctp_enter.Journal.of(self.app.profile)
        return self._journal

    # -- a press (its own thread) -----------------------------------------------------------------

    def press(self, action: str, hwnd: int) -> None:
        self._one_at_a_time(lambda: self._press(action, hwnd), action in (ctp_run.COUNT, ctp_run.SHOW_COUNT))

    def again(self, path: str, p, answer: str) -> None:
        """The button of a «changed» window (the Tk thread): F9 on the same folder with the answer."""
        self.in_background(lambda: self._one_at_a_time(
            lambda: self._enter(path, self.app.config.ctp_crm, p, answer)))

    def _one_at_a_time(self, work: Callable[[], None], counting: bool = False) -> None:
        if not self._busy.acquire(timeout=5 if self._counting else 0):
            self.show_tip("Считаю пластины…  подождите" if self._counting else "Вношу…  подождите")
            return
        self._counting = counting
        try:
            work()
        except Exception as exc:
            title = PLATES if counting else TITLE
            log.exception("«%s» failed", title)
            self.show_window(f"Не получилось: {exc}", title=title, error=True)
        finally:
            self._counting = False
            self._busy.release()

    def _press(self, action: str, hwnd: int) -> None:
        p = self.platform or _ThisPc()
        settings = self.app.config.ctp_crm
        path = None
        title = TITLE
        try:
            if action in (ctp_run.COUNT, ctp_run.SHOW_COUNT):
                title = PLATES
                self._count(p.selected(hwnd), hwnd, p, show=action == ctp_run.SHOW_COUNT)
                return
            path = ctp_run.pick(p.selected(hwnd), p.is_folder, p.network_path)
            if action == "show":
                plan = ctp_run.preview(path, settings, p.disk(), today=p.today(), reader=self.reader)
        except rustyfiles.SwitchedOff as off:
            log.info("CRM %s: RustyFiles does not tell what is selected: its switch is off", action)
            program = off.program           # (the name «off» is gone once the block ends)
            self.show_window(str(off), title=title, error=True, actions=[
                ("Показать переключатель", lambda: p.show_the_switch(program))] if program else ())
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
        self._enter(path, settings, p)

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
                if p.renamed:
                    p.renamed(seen.path, renamed[-1])
                done.append(f"«{seen.new_name}»  {seen.found.sum()}".rstrip())
        problems += [seen.new_files() for seen in new] or [seen.question() for seen in unclear]
        if problems:
            log.info("plates: %s", " / ".join(problems).replace("\n", " "))
            if done:
                problems.append("Готово:\n" + "\n".join(done))
            asked = [seen.path for seen in new + unclear]        # (the unclear ones get their own question after this one)

            def answer(**answers) -> Callable[[], None]:
                return lambda: self.in_background(lambda: self._one_at_a_time(
                    lambda: self._count(asked, hwnd, p, **answers), counting=True))

            self.show_window("\n\n".join(problems), title=PLATES, error=True, actions=[
                ("Новые — посчитать", answer(new_files=True)), ("Не считать их", answer(new_files=False))] if new else [
                ("Всё равно подписать", answer(new_files=new_files, anyway=True))] if unclear else ())
        else:
            self.show_tip("\n".join(done))
        if len(chosen) == len(renamed) == 1:
            p.select_again(hwnd, renamed[0])

    def _enter(self, path: str, settings, p, answer: str = "") -> None:
        """F9: the whole press (ctp_enter.enter); its answer — the tip, or a window to close."""
        log.info("CRM enter: %s%s", path, f" (answer: {answer})" if answer else "")
        self.show_tip("Сверяю с CRM…" if _in_done(path, settings) else "Вношу…")
        try:
            if self.reader is None:
                raise Refusal("Не заполнено «Чтение CRM» в настройках Switcher: без проверки «уже внесено» F9 "
                              "не вносит.")
            today = p.today()
            if self._checked != today:      # once a day and after the settings change
                self.crm.check(self.reader)
                self._checked = today
            result = ctp_enter.enter(path, settings, p.disk(), p.files(), self.reader, self.crm, self.journal(),
                                     today=today, ask=self.ask, counter=p.counter(settings), renamed=p.renamed,
                                     changed=p.changed, make_dir=p.make_dir, answer=answer)
        except ctp_enter.Fuse as fuse:
            log.warning("CRM enter: the fuse switched F9 off: %s", fuse)
            self.app.backend.explorer_keys = ctp_run.explorer_keys(settings)    # F9 is an ordinary key again
            self.ui.call(self._fuse_off)
            self.show_window(str(fuse), error=True)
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
            self.show_window(str(refusal), error=True)
            return
        log.info("CRM enter: %s", result.summary().replace("\n", " / "))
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

    def ask(self, plan, companies: list[str]) -> ctp_enter.Choice | None:
        """«Чей это заказ?» on the Tk thread; the press waits for the answer (nothing is changed yet)."""
        from .ctp_dialogs import CompanyDialog

        answer: dict = {}
        answered = threading.Event()

        def reply(choice):
            answer["choice"] = choice
            answered.set()

        def show():
            answer["dialog"] = CompanyDialog(self.ui.root, plan, companies, reply, payment_of=self.reader.payment,
                                             call=self.ui.call,
                                             remember_payment=self.app.config.ctp_crm.remember_payment)

        self.ui.call(show)
        if not answered.wait(ASK_MINUTES * 60):
            self.ui.call(lambda: answer.get("dialog") and answer["dialog"].close())
            return None
        return answer.get("choice")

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
        self.ui.call(lambda: self._tip(text))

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

    def _tip(self, text: str) -> None:
        if self.tip is not None:
            try:
                self.tip.destroy()
            except tk.TclError:
                pass
        tip = tk.Toplevel(self.ui.root)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        tk.Label(tip, text=text, justify="left", background="#FFFFE1", foreground="#1B1B1B", borderwidth=1,
                 relief="solid", padx=8, pady=4, font=("Segoe UI", 10) if sys.platform == "win32" else None).pack()
        x, y = tip.winfo_pointerxy()
        tip.geometry(f"+{x + 16}+{y + 20}")
        self.tip = tip
        if self._tip_after is not None:
            try:
                self.ui.root.after_cancel(self._tip_after)
            except tk.TclError:
                pass
        self._tip_after = self.ui.root.after(int(TIP_SECONDS * 1000), lambda: tip.destroy() if tip.winfo_exists() else None)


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
        return keys
    except Exception:
        log.exception("could not start «Внести в CRM»")
        return None
