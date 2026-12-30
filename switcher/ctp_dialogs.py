"""«Внести в CRM»: the window «Чей это заказ?» and the settings' list «Внесено».

Both run on the Tk thread.  What they need from the share or the CRM is done on a thread of its own and
handed back with ``call`` (``Ui.call``).
"""

from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox

from . import ctp_reader
from .ctk import ctk
from .ctp import Refusal, long_path
from .ctp_enter import (
    Choice,
    Entry,
    Journal,
    entry_details,
    entry_line,
    finish_move,
    take_back,
)

PAYMENTS = ("Н", "П")
LIST_LIMIT = 100


def _font():
    return ("Segoe UI", 10) if sys.platform == "win32" else None


def make_dir(path: str) -> None:
    os.makedirs(long_path(path), exist_ok=True)


class CompanyDialog:
    """«Чей это заказ?»: the company (the CRM's list, suggestions first, a search box) and Н/П.

    ``on_answer`` gets a Choice, or None when the operator cancels.  ``payment_of`` (a company → «Н»/«П»/None,
    read on a thread) fills Н/П in as the company's last plate row has it, until the operator picks it.
    ``remember_payment`` — the settings' «Запоминать Н/П»: «запомнить» keeps Н/П too (off: only the company)."""

    def __init__(self, root, plan, companies: list[str], on_answer: Callable[[Choice | None], None],
                 payment_of: Callable[[str], str | None] | None = None, call: Callable | None = None,
                 remember_payment: bool = False, ok_text: str = "Внести"):
        from .gui import ACCENT, CARD_BG, DANGER, MUTED, TEXT, _set_icon

        self.plan, self.companies, self.on_answer = plan, companies, on_answer
        self.payment_of, self.call = payment_of, call or (lambda fn: fn())
        self.answered = False
        self.fixed = plan.company                  # known already: only Н/П is asked
        self.company: str | None = plan.company
        self.payment_touched = bool(plan.payment)  # kept in the settings: the last plate row doesn't replace it
        order = plan.order
        dark = int(ctk.get_appearance_mode() == "Dark")
        self.colors = {"muted": MUTED[dark], "danger": DANGER[dark], "text": TEXT[dark], "bg": CARD_BG[dark],
                       "accent": ACCENT[dark]}

        win = self.win = ctk.CTkToplevel(root)
        _set_icon(win)
        win.title("Чей это заказ?")
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        win.bind("<Escape>", lambda _e: self.cancel())
        win.bind("<Return>", lambda _e: self.ok())

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(14, 6))
        ctk.CTkLabel(body, text=f"Папка «{order.name}»", anchor="w", justify="left", wraplength=520,
                     font=ctk.CTkFont(size=14, weight="bold")).pack(fill="x")
        ctk.CTkLabel(body, text=f"Заказчик в именах PDF: «{order.client or '?'}»", anchor="w").pack(fill="x")
        note = plan.company_note if not self.fixed else plan.payment_note
        if note:
            ctk.CTkLabel(body, text=note[:1].upper() + note[1:] + ".", anchor="w", justify="left", wraplength=520,
                         text_color=MUTED).pack(fill="x", pady=(2, 0))

        if self.fixed:
            ctk.CTkLabel(body, text=f"Предприятие: {self.fixed}", anchor="w",
                         font=ctk.CTkFont(size=13, weight="bold")).pack(fill="x", pady=(12, 0))
            self.suggested: list[str] = []
        else:
            self.suggested = ctp_reader.similar(order.client, companies, first=plan.company_seen)
            ctk.CTkLabel(body, text="Предприятие в CRM", anchor="w").pack(fill="x", pady=(12, 2))
            search = self.search = ctk.CTkEntry(body, height=32, placeholder_text="Поиск: часть названия, можно "
                                                                                  "латиницей")
            search.pack(fill="x")
            search.bind("<KeyRelease>", lambda e: e.keysym not in ("Down", "Up", "Return") and self.refresh())
            self.list_title = ctk.CTkLabel(body, text="", anchor="w", text_color=MUTED)
            self.list_title.pack(fill="x", pady=(6, 0))
            frame = tk.Frame(body, background=self.colors["bg"], highlightthickness=1,
                             highlightbackground=self.colors["muted"])
            frame.pack(fill="both", expand=True)
            self.listbox = tk.Listbox(frame, height=10, activestyle="none", exportselection=False, borderwidth=0,
                                      highlightthickness=0, font=_font(), background=self.colors["bg"],
                                      foreground=self.colors["text"], selectbackground=self.colors["accent"],
                                      selectforeground="#FFFFFF")
            bar = tk.Scrollbar(frame, command=self.listbox.yview)
            self.listbox.configure(yscrollcommand=bar.set)
            bar.pack(side="right", fill="y")
            self.listbox.pack(side="left", fill="both", expand=True)
            self.listbox.bind("<<ListboxSelect>>", lambda _e: self.picked())
            self.listbox.bind("<Double-Button-1>", lambda _e: self.ok())
            search.bind("<Down>", lambda _e: (self.listbox.focus_set(), self._select(0)))
            self.refresh()
            win.after(60, search.focus_force)

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=(12, 0))
        ctk.CTkLabel(row, text="Оплата", anchor="w").pack(side="left")
        self.var_payment = tk.StringVar(value=plan.payment or "")
        ctk.CTkSegmentedButton(row, values=list(PAYMENTS), variable=self.var_payment, width=120,
                               command=lambda _v: self._touch()).pack(side="left", padx=(12, 8))
        self.payment_note = ctk.CTkLabel(row, text=plan.payment_from if plan.payment else "", anchor="w",
                                         text_color=MUTED)
        self.payment_note.pack(side="left", fill="x", expand=True)

        if self.fixed:
            remember = "Н/П для" if remember_payment else ""
        else:
            remember = "предприятие и Н/П для" if remember_payment else "предприятие для"
        self.var_remember = tk.BooleanVar(value=bool(remember and order.client))
        if self.var_remember.get():
            ctk.CTkCheckBox(body, text=f"Запомнить {remember} «{order.client}» (в настройках)",
                            variable=self.var_remember).pack(anchor="w", pady=(12, 0))
        self.problem = ctk.CTkLabel(body, text="", anchor="w", text_color=DANGER)
        self.problem.pack(fill="x", pady=(6, 0))

        buttons = ctk.CTkFrame(win, fg_color="transparent")
        buttons.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(buttons, text="Отмена", width=110, fg_color="transparent", border_width=1, text_color=TEXT,
                      command=self.cancel).pack(side="right")
        ctk.CTkButton(buttons, text=ok_text, width=130, command=self.ok).pack(side="right", padx=(0, 8))
        win.after(50, lambda: (win.lift(), win.focus_force()))

    # -- the list ----------------------------------------------------------------------------------------

    def query(self) -> str:
        return self.search.get().strip()

    def shown(self) -> list[str]:
        if self.query():
            return ctp_reader.find(self.companies, self.query(), LIST_LIMIT)
        return self.suggested or self.companies[:LIST_LIMIT]

    def refresh(self) -> None:
        names = self.shown()
        if self.query():
            title = f"Найдено: {len(names)}" + (" (показаны первые)" if len(names) >= LIST_LIMIT else "")
        elif self.suggested:
            title = "Похожие — или найдите другое:"
        else:
            title = "Похожих нет — найдите предприятие:"
        self.list_title.configure(text=title if names else "Ничего не нашлось")
        self.listbox.delete(0, "end")
        for name in names:
            self.listbox.insert("end", name)
        if self.company in names:
            self._select(names.index(self.company))

    def _select(self, index: int) -> None:
        if self.listbox.size():
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(index)
            self.listbox.see(index)
            self.picked()

    def picked(self) -> None:
        chosen = self.listbox.curselection()
        if not chosen:
            return
        company = self.listbox.get(chosen[0])
        if company != self.company:
            self.company = company
            self.problem.configure(text="")
            if self.payment_of is not None and not self.payment_touched:
                self._look_up_payment(company)

    # -- Н/П ---------------------------------------------------------------------------------------------

    def _touch(self) -> None:
        self.payment_touched = True
        self.payment_note.configure(text="")
        self.problem.configure(text="")

    def _look_up_payment(self, company: str) -> None:
        self.payment_note.configure(text="смотрю в CRM…")

        def work():
            try:
                payment = self.payment_of(company)
            except Refusal:         # the database can't be read now: the operator picks it
                payment = None
            self.call(lambda: self._payment_known(company, payment))

        threading.Thread(target=work, daemon=True).start()

    def _payment_known(self, company: str, payment: str | None) -> None:
        if self.answered or company != self.company or self.payment_touched:
            return
        try:
            if payment:
                self.var_payment.set(payment)
                self.payment_note.configure(text="как в последней строке-пластине")
            else:
                self.var_payment.set("")
                self.payment_note.configure(text="у предприятия нет строк-пластин — выберите")
        except tk.TclError:         # the window is closed
            pass

    # -- the answer --------------------------------------------------------------------------------------

    def ok(self) -> None:
        if not self.company:
            self.problem.configure(text="Выберите предприятие в списке.")
            return
        if self.var_payment.get() not in PAYMENTS:
            self.problem.configure(text="Выберите Н или П.")
            return
        self._answer(Choice(self.company, self.var_payment.get(), remember=bool(self.var_remember.get())))

    def cancel(self) -> None:
        self._answer(None)

    def close(self) -> None:
        """Closed from outside (the press gave up waiting): the same as «Отмена»."""
        self.cancel()

    def to_the_front(self) -> None:
        if not self.answered:
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()

    def _answer(self, choice: Choice | None) -> None:
        if self.answered:
            return
        self.answered = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.on_answer(choice)


class DonePage:
    """«Внесено» on the settings page «Внести в CRM»: what F9 entered from this computer, newest first, with
    «Перенести в ГОТОВ» and «Вернуть в корень дня»."""

    def __init__(self, window, parent):
        from .gui import MUTED, _autohide_scrollbar

        self.w = window
        self.frame = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=0)
        fonts = window.fonts
        ctk.CTkLabel(self.frame, text="Что F9 внесла и исправила в CRM с этого компьютера. Строку из CRM Switcher "
                                      "не удаляет: это может только директор.", font=fonts["small"], text_color=MUTED,
                     anchor="w",
                     justify="left", wraplength=600).pack(fill="x", pady=(10, 6))
        top = ctk.CTkFrame(self.frame, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        self.search = ctk.CTkEntry(top, height=32, font=fonts["body"],
                                   placeholder_text="Поиск: номер, заказчик или предприятие")
        self.search.pack(side="left", fill="x", expand=True)
        self.search.bind("<KeyRelease>", lambda _e: self.refresh())
        window._button(top, "Обновить", self.refresh, width=100).pack(side="right", padx=(8, 0))
        self.list = ctk.CTkScrollableFrame(self.frame, fg_color="transparent", corner_radius=0)
        _autohide_scrollbar(self.list)
        self.list.pack(fill="both", expand=True)
        self.status = ctk.CTkLabel(self.frame, text="", font=fonts["small"], text_color=MUTED, anchor="w",
                                   justify="left", wraplength=600)
        self.status.pack(fill="x", pady=(6, 0))
        self.entries: list[Entry] = []
        self.fuse_note = ""

    def journal(self) -> Journal:
        return Journal.of(self.w.app.profile)

    def refresh(self) -> None:
        from .gui import DANGER, MUTED

        for child in self.list.winfo_children():
            child.destroy()
        search = self.search.get()
        journal = self.journal()
        self.fuse_note = ""
        fuses = journal.fuses(limit=1)
        if fuses and not search.strip():
            at, why = fuses[0]
            self.fuse_note = (f"Предохранитель выключал F9 {at[8:10]}.{at[5:7]} {at[11:16]}: {why}. Включают её "
                              "в «Настройках» — «Вносить по клавише».")
            ctk.CTkLabel(self.list, text=self.fuse_note, text_color=DANGER, anchor="w", justify="left",
                         wraplength=560).pack(fill="x", pady=(0, 8))
        self.entries = journal.recent(limit=LIST_LIMIT, search=search)
        if not self.entries:
            ctk.CTkLabel(self.list, text="Ничего не нашлось." if search.strip() else "Пока ничего не внесено.",
                         text_color=MUTED, anchor="w").pack(fill="x", pady=8)
            return
        newer: set[int] = set()         # the CRM rows of the entries above: this one's folder is theirs now
        for entry in self.entries:
            old = bool(entry.crm_rows) and newer.issuperset(entry.crm_rows)
            newer.update(entry.crm_rows)
            card = self.w._card(self.list)
            card.pack_configure(pady=(0, 6))
            ctk.CTkLabel(card, text=entry_line(entry), font=self.w.fonts["body"], anchor="w", justify="left",
                         wraplength=560).pack(fill="x", padx=12, pady=(8, 4))
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=12, pady=(0, 8))
            self.w._button(row, "Подробнее", lambda e=entry: self.details(e), width=110, height=28).pack(side="left")
            if old or entry.deleted:    # put right or entered again since (that entry has the buttons), or cancelled
                continue
            if entry.folder_done:
                self.w._button(row, "Вернуть в корень дня", lambda e=entry: self.back(e), width=170,
                               height=28).pack(side="left", padx=(8, 0))
            elif entry.entered:
                self.w._button(row, "Перенести в ГОТОВ", lambda e=entry: self.move(e), width=160,
                               height=28).pack(side="left", padx=(8, 0))

    def details(self, entry: Entry) -> None:
        keys = getattr(self.w.app, "crm_keys", None)
        text = entry_details(entry)
        if keys is not None:
            keys.show_window(text, title=f"Внесено — id_{entry.order_id}")
        else:
            messagebox.showinfo("Switcher", text, parent=self.w)

    def move(self, entry: Entry) -> None:
        self._run(lambda files, disk: finish_move(entry, disk, files, self.journal(), make_dir, _renamed()),
                  "Перенесена в «ГОТОВ»: {}")

    def back(self, entry: Entry) -> None:
        if not messagebox.askyesno("Switcher", "Вернуть папку из «ГОТОВ» в корень дня?\n\nСтрока в CRM останется: "
                                   "удалить её может только директор.", parent=self.w):
            return
        self._run(lambda files, disk: take_back(entry, disk, files, self.journal(), _renamed()),
                  "Возвращена в корень дня: {}")

    def _run(self, work: Callable, done: str) -> None:
        from .ctp import LocalDisk
        from .ctp_number import LocalFiles

        self.status.configure(text="Переношу…")

        def run():
            try:
                text = done.format(work(LocalFiles(), LocalDisk()))
            except Refusal as refusal:
                text = str(refusal)
            except OSError as exc:
                text = f"Не получилось: {exc}"
            self.w.ui.call(lambda: self._finished(text))

        threading.Thread(target=run, daemon=True).start()

    def _finished(self, text: str) -> None:
        try:
            self.status.configure(text=text)
            self.refresh()
        except tk.TclError:         # the settings window was closed meanwhile
            pass


def _renamed():
    """Tell Explorer about a move (Windows), so it shows it without F5."""
    if sys.platform != "win32":
        return None
    from .platform import win_explorer

    return win_explorer.renamed
