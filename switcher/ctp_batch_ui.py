"""The window of Ctrl+Shift+F9: the list of the selected order folders (ctp_batch.Batch), before, while and after they
are entered into the CRM.  Everything here runs on the Tk thread; ``refresh`` may be asked for from any."""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from . import ctp_batch
from .ctk import ctk
from .ctp_batch import ALONE, ENTERED, FAILED, REFUSED, THERE, Batch, Item

TITLE = "Внести в CRM — несколько папок"
ON_TOP_MS = 600               # the window comes up over the file manager, and may be covered after that
MARKS = {True: "☑", False: "☐"}
# what a folder's line looks like (light, dark): entered; there is nothing to do; a question for F9; it can't be
COLORS = {ENTERED: ("#0E7A0D", "#6CCB5F"), THERE: ("#6B6B6B", "#A8A8A8"), ALONE: ("#9D5D00", "#F2C661"),
          REFUSED: ("#C42B1C", "#FF99A4"), FAILED: ("#C42B1C", "#FF99A4")}
COLUMNS = (("on", "", 34), ("folder", "Папка", 290), ("company", "Предприятие", 180), ("what", "Что вносится", 175),
           ("state", "Состояние", 290))


class BatchWindow:
    """``go``: enters the marked folders, or reads the unread ones once more; ``closed``: the window is gone."""

    def __init__(self, ui, batch: Batch, go: Callable[[], None], closed: Callable[[], None] = lambda: None,
                 question_to_the_front: Callable[[], None] = lambda: None):
        from .gui import ACCENT, CARD_BG, DANGER, MUTED, TEXT, _set_icon, style_tables

        self.ui, self.batch, self._go, self._closed = ui, batch, go, closed
        self._question_to_the_front = question_to_the_front
        self._asked = False                                    # a refresh is on its way
        self._stage = ""                                       # the last one shown
        self._shown = None                                     # what the box under the list has
        self.colors = {"muted": MUTED, "danger": DANGER}
        dark = int(ctk.get_appearance_mode() == "Dark")

        win = self.win = ctk.CTkToplevel(ui.root)
        _set_icon(win)
        win.title(TITLE)
        win.geometry("1040x620")
        win.minsize(760, 440)
        win.protocol("WM_DELETE_WINDOW", self.close)
        style_tables(win)
        scale = ctk.ScalingTracker.get_widget_scaling(win)

        self.title = ctk.CTkLabel(win, text="", anchor="w", font=ctk.CTkFont(size=18, weight="bold"))
        self.title.pack(fill="x", padx=16, pady=(14, 0))
        self.hint = ctk.CTkLabel(win, text="", anchor="w", justify="left", text_color=MUTED)
        self.hint.pack(fill="x", padx=16, pady=(2, 8))
        win.bind("<Configure>", self._wrap, add="+")
        self.bar = ctk.CTkProgressBar(win, height=4)
        self.bar.pack(fill="x", padx=16, pady=(0, 8))
        self.colors |= {"bar": ACCENT, "empty": self.bar.cget("fg_color")}

        buttons = ctk.CTkFrame(win, fg_color="transparent")    # first from below: a small window never hides them
        buttons.pack(side="bottom", fill="x", padx=16, pady=(8, 14))
        self.main = ctk.CTkButton(buttons, text="", width=170, command=self.go)
        plain = {"fg_color": "transparent", "border_width": 1, "text_color": TEXT}
        self.stop = ctk.CTkButton(buttons, text="Остановить", width=120, command=batch.stop, **plain)
        ctk.CTkButton(buttons, text="Закрыть", width=110, command=self.close, **plain).pack(side="right")
        ctk.CTkButton(buttons, text="Копировать", width=110, command=self.copy, **plain).pack(side="right", padx=8)

        font = ("Segoe UI", 10) if sys.platform == "win32" else None
        below = ctk.CTkFrame(win, border_width=1)
        below.pack(side="bottom", fill="x", padx=16, pady=(8, 0))
        self.box = tk.Text(below, wrap="word", height=9, borderwidth=0, highlightthickness=0, padx=8, pady=4, font=font,
                           state="disabled", foreground=TEXT[dark], background=CARD_BG[dark])
        more = ctk.CTkScrollbar(below, command=self.box.yview, height=60)
        more.pack(side="right", fill="y", padx=(0, 3), pady=6)
        self.box.configure(yscrollcommand=more.set)
        self.box.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)

        frame = ctk.CTkFrame(win, border_width=1)
        frame.pack(fill="both", expand=True, padx=16)
        tree = self.tree = ttk.Treeview(frame, columns=[name for name, _, _ in COLUMNS], show="headings",
                                        style="Switcher.Treeview", selectmode="browse")
        for name, title, width in COLUMNS:
            tree.heading(name, text=title, anchor="w")
            tree.column(name, width=int(width * scale), minwidth=int(30 * scale), anchor="w",
                        stretch=name in ("folder", "state"))
        for state, color in COLORS.items():
            tree.tag_configure(state, foreground=color[dark])
        scroll = ctk.CTkScrollbar(frame, command=tree.yview)
        scroll.pack(side="right", fill="y", padx=(0, 3), pady=6)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)
        for number in range(len(batch.items)):
            tree.insert("", "end", iid=str(number))
        self._select(0)
        tree.bind("<Button-1>", self._click)
        tree.bind("<space>", self._space)
        tree.bind("<<TreeviewSelect>>", lambda _event: self._details())
        win.bind("<Return>", self._enter_key)
        win.bind("<Escape>", lambda _event: self.close())

        batch.changed = self.refresh_later
        self.refresh()
        win.attributes("-topmost", True)
        win.after(60, self.to_the_front)
        win.after(ON_TOP_MS, lambda: win.attributes("-topmost", False))

    # -- what it shows -------------------------------------------------------------------------------------

    def refresh_later(self) -> None:
        if not self._asked:
            self._asked = True
            self.ui.call(self.refresh)

    def refresh(self) -> None:
        self._asked = False
        if not self.win.winfo_exists():
            return
        batch = self.batch
        for number, item in enumerate(batch.items):
            mark = "" if not (item.chosen or item.may_be_chosen and not batch.busy) else MARKS[item.chosen]
            values = (mark, item.name, item.company, item.what, item.note)
            if self.tree.item(str(number), "values") != values:
                self.tree.item(str(number), values=values, tags=(item.state,))
            if item.state == ctp_batch.WORK or batch.stage == ctp_batch.LOOKING and item.note and item.state == \
                    ctp_batch.WAITS:
                self.tree.see(str(number))
        self.title.configure(text=batch.title)
        bad = batch.stage == ctp_batch.LIST and bool(batch.trouble)
        self.hint.configure(text=batch.hint, text_color=self.colors["danger" if bad else "muted"])
        self.bar.set(batch.progress)
        self.bar.configure(progress_color=self.colors["bar" if batch.progress else "empty"])     # (0 is a dot there)
        self._show(self.main, bool(batch.button))
        self.main.configure(text=batch.button)
        self._show(self.stop, batch.stage == ctp_batch.ENTERING)
        self.stop.configure(state="disabled" if batch.stopping else "normal")
        if batch.stage != self._stage:
            if self._stage == ctp_batch.ENTERING and batch.failed + batch.chosen:       # why they are not in the CRM
                self._select(min(map(batch.items.index, batch.failed or batch.chosen)))
            self._stage = batch.stage
        self._details()

    @staticmethod
    def _show(button, wanted: bool) -> None:
        if wanted and not button.winfo_manager():
            button.pack(side="left", padx=(0, 8))
        elif not wanted:
            button.pack_forget()

    def _select(self, number: int) -> None:
        self.tree.selection_set(str(number))
        self.tree.focus(str(number))
        self.tree.see(str(number))

    def selected(self) -> Item | None:
        chosen = self.tree.selection()
        return self.batch.items[int(chosen[0])] if chosen else None

    def _details(self) -> None:
        item = self.selected()
        text = item.details or item.note if item else ""
        if text == self._shown:
            return
        self._shown = text
        self.box.configure(state="normal")
        self.box.delete("1.0", "end")
        self.box.insert("1.0", text)
        self.box.configure(state="disabled")

    def _wrap(self, event) -> None:
        if event.widget is self.win:
            scale = ctk.ScalingTracker.get_widget_scaling(self.win)
            self.hint.configure(wraplength=max(200, int(event.width / scale) - 40))

    # -- the operator --------------------------------------------------------------------------------------

    def _click(self, event) -> None:
        if self.tree.identify_column(event.x) == "#1" and (row := self.tree.identify_row(event.y)):
            self.batch.toggle(self.batch.items[int(row)])

    def _space(self, _event) -> str:
        if item := self.selected():
            self.batch.toggle(item)
        return "break"

    def _enter_key(self, _event) -> None:
        """Enter — the main button; with nothing left to do, the window goes."""
        if self.batch.button:
            self.go()
        elif self.batch.stage == ctp_batch.LIST:
            self.close()

    def go(self) -> None:
        if self.batch.button:
            self._go()

    def copy(self) -> None:
        self.win.clipboard_clear()
        self.win.clipboard_append(self.batch.as_text())

    def to_the_front(self) -> None:
        if self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()
            self.tree.focus_set()

    def close(self) -> None:
        """While folders are being entered: the one at work is finished, the others are left."""
        if self.batch.stage == ctp_batch.ASKING:
            self._question_to_the_front()                      # the folders wait for the answer
            return
        self.batch.stop()
        self.win.destroy()
        self._closed()
