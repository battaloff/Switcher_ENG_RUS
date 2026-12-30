"""The settings page «Внести в CRM» (built into gui.SettingsWindow, with its building blocks)."""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from .config import CtpCrm
from .ctk import ctk

KEYS = [f"F{i}" for i in range(1, 13)]
PASSWORD_PLACEHOLDER = "••••••••"
COPIES = {"count": "комплектом", "refuse": "не вносить"}
VIEWS = ("Настройки", "Внесено")


def table_text(table: dict[str, str]) -> str:
    return "\n".join(f"{k} = {v}" for k, v in table.items())


def parse_table(text: str, what: str) -> dict[str, str]:
    """Lines «ключ = значение» → dict; empty lines are skipped.  ValueError tells which line is wrong."""
    table: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        key, sep, value = line.partition("=")
        if not sep or not key.strip() or not value.strip():
            raise ValueError(f"«{what}», строка {number}: нужно «что = чем», а здесь «{line}».")
        table[key.strip()] = value.strip()
    return table


PAYMENT_LETTERS = {"н": "Н", "h": "Н", "п": "П", "p": "П"}    # Latin H/P typed in the other layout too


def parse_payments(text: str, what: str) -> dict[str, str]:
    """«заказчик = Н» lines → dict; ValueError when the value is not Н or П."""
    table = parse_table(text, what)
    for key, value in table.items():
        letter = PAYMENT_LETTERS.get(value.casefold())
        if letter is None:
            raise ValueError(f"«{what}»: у «{key}» нужно Н или П, а здесь «{value}».")
        table[key] = letter
    return table


def parse_limit(text: str, what: str, bounds: tuple[int, int]) -> int:
    """A fuse limit typed in the settings; ValueError (not saved) when it is not a number within ``bounds``."""
    low, high = bounds
    text = text.strip()
    if not text.isdigit() or not low <= int(text) <= high:
        raise ValueError(f"«{what}»: можно от {low} до {high}, а здесь «{text}».")
    return int(text)


def parse_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def key_of(spec: str) -> str:
    """"<f9>" → "F9"."""
    return spec.strip("<>").upper() if spec else "F9"


class CrmPage:
    def __init__(self, window):
        self.w = window
        c: CtpCrm = window.config_copy.ctp_crm
        from .ctp_dialogs import DonePage
        from .gui import _autohide_scrollbar

        self.page = window._page("Внести в CRM", "F9 на папке заказа в Проводнике или RustyFiles: номер, как у F7, "
                                                 "строка в CRM и перенос в «ГОТОВ». На папке из «ГОТОВ» или «НА МАШИНАХ» "
                                                 "F9 сверяет её с CRM и исправляет строку. Shift+F9 — только показать, что будет, "
                                                 "ничего не меняя. Ctrl+Shift+F9 — внести списком все выделенные папки.",
                                 scroll=False)
        fonts = window.fonts
        self.var_view = tk.StringVar(value=VIEWS[0])
        ctk.CTkSegmentedButton(self.page, values=list(VIEWS), variable=self.var_view, font=fonts["body"],
                               command=self.switch).pack(anchor="w", pady=(10, 0))
        page = self.body = ctk.CTkScrollableFrame(self.page, fg_color="transparent", corner_radius=0)
        _autohide_scrollbar(page)
        page.pack(fill="both", expand=True)
        self.done = DonePage(window, self.page)

        card = window._card(page, "Клавиши")
        self.var_enabled = tk.BooleanVar(value=c.enabled)
        window._switch_row(card, self.var_enabled, "Вносить по клавише",
                           "Выключено — F9 ничего не вносит и остаётся обычной клавишей, а Shift+F9 показывает, что "
                           "будет. Клавиши работают только в окне Проводника или RustyFiles и когда задана основная "
                           "папка CtP")
        row = window._row(card, "Клавиша", "С Shift — показать, что будет. С Ctrl+Shift — внести сразу все выделенные "
                                           "папки: сначала покажет список, что и на какое предприятие")
        self.var_key = tk.StringVar(value=key_of(c.hotkey))
        ctk.CTkOptionMenu(row, values=KEYS, variable=self.var_key, width=110, font=fonts["body"]).pack(side="right")

        self.var_count = tk.BooleanVar(value=c.count_plates)
        window._switch_row(card, self.var_count, "F8 считает пластины",
                           "Пишет в имя папки заказа, сколько в ней пластин: «     9 pl». Работает в Проводнике и "
                           "RustyFiles, можно на нескольких папках сразу. Скрипт AutoHotkey «Подсчёт пластин» больше не "
                           "нужен. Shift+F8 — только показать подсчёт. CRM для этого не нужна, только основная папка CtP")

        card = window._card(page, "Папки")
        window._row(card, "Основные папки CtP", "По одной в строке: сетевая (\\\\сервер\\папка\\…) и, если "
                                                "есть, та же папка на диске компьютера. Вносятся только папки "
                                                "заказов в корне дня: <основная>\\<год>\\<месяц>\\<день>\\<заказ>. "
                                                "Указана папка года (месяца, дня) — Switcher берёт папку над годом")
        self.roots = window._textbox(card, height=70)
        self.roots.pack(fill="x", padx=16, pady=(0, 12))
        self.roots.insert("1.0", "\n".join(c.roots))
        row = window._row(card, "Счётчик номеров", "Тот же файл, что у F7 (counter.txt). Его нет или в нём не "
                                                   "номер — F9 не вносит")
        window._button(row, "Выбрать…", self.pick_counter, width=100).pack(side="right")
        self.var_counter = tk.StringVar(value=c.counter)
        ctk.CTkEntry(card, textvariable=self.var_counter, height=32,
                     font=fonts["body"]).pack(fill="x", padx=16, pady=(0, 12))
        self.var_copy_names = tk.BooleanVar(value=c.copy_names)
        window._switch_row(card, self.var_copy_names, "Копировать имена PDF в буфер, как F7",
                           "Для ручного ввода в CRM; F9 вносит сам, поэтому выключено")

        card = window._card(page, "Вход в CRM")
        ctk.CTkLabel(card, text="F9 вносит строку так же, как форма «Обслуживание клиентов», от имени этого входа. "
                                "Нужен вход оператора: менеджеру CRM вносить не даёт",
                     font=fonts["small"], text_color=window_muted(), anchor="w", justify="left",
                     wraplength=560).pack(fill="x", padx=16, pady=(10, 4))
        self.var_crm_url = tk.StringVar(value=c.crm_url)
        self.var_crm_login = tk.StringVar(value=c.crm_login)
        self.var_crm_password = tk.StringVar(value=PASSWORD_PLACEHOLDER if c.crm_password else "")
        window._row(card, "Адрес CRM", "Например, http://сервер/programm/")
        ctk.CTkEntry(card, textvariable=self.var_crm_url, height=32,
                     font=fonts["body"]).pack(fill="x", padx=16, pady=(0, 12))
        row = window._row(card, "Логин и пароль", "Пароль хранится зашифрованным (Windows DPAPI)")
        window._button(row, "Проверить вход", self.check_login, width=140).pack(side="right")
        line = ctk.CTkFrame(card, fg_color="transparent")
        line.pack(fill="x", padx=16, pady=(0, 6))
        ctk.CTkEntry(line, textvariable=self.var_crm_login, width=180, height=32,
                     font=fonts["body"]).pack(side="left")
        entry = ctk.CTkEntry(line, textvariable=self.var_crm_password, show="•", width=180, height=32,
                             font=fonts["body"])
        entry.pack(side="left", padx=(8, 0))
        entry.bind("<FocusIn>", lambda _e: self.var_crm_password.get() == PASSWORD_PLACEHOLDER
                   and self.var_crm_password.set(""))
        self.login_status = ctk.CTkLabel(card, text="", font=fonts["small"], text_color=window_muted(), anchor="w",
                                         justify="left", wraplength=560)
        self.login_status.pack(fill="x", padx=16, pady=(0, 10))

        card = window._card(page, "Чтение CRM")
        ctk.CTkLabel(card, text="База CRM — только чтение (пользователь с правом SELECT): уже внесено ли, чей "
                                "заказчик по истории, Н или П. Без неё F9 не вносит",
                     font=fonts["small"], text_color=window_muted(), anchor="w", justify="left",
                     wraplength=560).pack(fill="x", padx=16, pady=(10, 4))
        self.var_reader_host = tk.StringVar(value=c.reader_host)
        self.var_reader_port = tk.StringVar(value=str(c.reader_port or 3306))
        self.var_reader_user = tk.StringVar(value=c.reader_user)
        self.var_reader_db = tk.StringVar(value=c.reader_database)
        self.var_reader_password = tk.StringVar(value=PASSWORD_PLACEHOLDER if c.reader_password else "")
        row = window._row(card, "Адрес и порт", "Адрес сервера CRM в сети")
        ctk.CTkEntry(row, textvariable=self.var_reader_port, width=70, height=32,
                     font=fonts["body"]).pack(side="right")
        ctk.CTkEntry(row, textvariable=self.var_reader_host, width=200, height=32,
                     font=fonts["body"]).pack(side="right", padx=(0, 8))
        row = window._row(card, "Пользователь и база")
        ctk.CTkEntry(row, textvariable=self.var_reader_db, width=90, height=32, font=fonts["body"]).pack(side="right")
        ctk.CTkEntry(row, textvariable=self.var_reader_user, width=120, height=32,
                     font=fonts["body"]).pack(side="right", padx=(0, 8))
        row = window._row(card, "Пароль", "Хранится зашифрованным (Windows DPAPI)")
        window._button(row, "Проверить", self.check_reader, width=110).pack(side="right")
        entry = ctk.CTkEntry(row, textvariable=self.var_reader_password, show="•", width=200, height=32,
                             font=fonts["body"])
        entry.pack(side="right", padx=(0, 8))
        entry.bind("<FocusIn>", lambda _e: self.var_reader_password.get() == PASSWORD_PLACEHOLDER
                   and self.var_reader_password.set(""))
        self.reader_status = ctk.CTkLabel(card, text="", font=fonts["small"], text_color=window_muted(), anchor="w",
                                          justify="left", wraplength=560)
        self.reader_status.pack(fill="x", padx=16, pady=(0, 10))

        card = window._card(page, "Правила")
        row = window._row(card, "Файлы «— копия»", "«Комплектом» — как F8: ещё один комплект")
        self.var_copies = tk.StringVar(value=COPIES.get(c.copies, COPIES["count"]))
        ctk.CTkSegmentedButton(row, values=list(COPIES.values()), variable=self.var_copies,
                               font=fonts["small"]).pack(side="right")
        self.var_past = tk.BooleanVar(value=c.past_days)
        window._switch_row(card, self.var_past, "Вносить папки прошлых дней",
                           "Дата строки в CRM всё равно будет сегодняшняя. Исправить в CRM уже внесённую папку "
                           "прошлого дня F9 может и без этого")
        self.var_move = tk.BooleanVar(value=c.move_to_done)
        window._switch_row(card, self.var_move, "Переносить в «ГОТОВ» после внесения",
                           "В «НА МАШИНАХ» папку переносит оператор, как сейчас")
        self.var_remember_payment = tk.BooleanVar(value=c.remember_payment)
        window._switch_row(card, self.var_remember_payment, "Запоминать Н/П",
                           "Выключено — Н/П каждый раз как в последней строке-пластине предприятия в CRM, а "
                           "«запомнить» в окне «Чей это заказ?» запоминает только предприятие")

        from .ctp_enter import DAY_LIMITS, MINUTE_LIMITS, ROWS_A_PRESS
        from .gui import DANGER

        card = window._card(page, "Предохранитель")
        ctk.CTkLabel(card, text=f"На одну папку F9 вносит не больше {ROWS_A_PRESS} строк (пластины и обжиг) — всегда. "
                                "Когда с этого компьютера за минуту ушло столько строк, сколько здесь, остальные "
                                "папки ждут следующую минуту. А когда столько ушло за день, F9 ничего не внесёт и "
                                "выключится сама.",
                     font=fonts["small"], text_color=window_muted(), anchor="w", justify="left",
                     wraplength=560).pack(fill="x", padx=16, pady=(10, 4))
        self.limits = {}
        for name, title, bounds, value in (
                ("sends_a_minute", "Строк в минуту с этого компьютера", MINUTE_LIMITS, c.sends_a_minute),
                ("sends_a_day", "Строк в день с этого компьютера", DAY_LIMITS, c.sends_a_day)):
            var = tk.StringVar(value=str(value))
            row = window._row(card, title, f"От {bounds[0]} до {bounds[1]}")
            ctk.CTkEntry(row, textvariable=var, width=80, height=32, font=fonts["body"]).pack(side="right")
            note = ctk.CTkLabel(row, text="", font=fonts["small"], text_color=DANGER)
            note.pack(side="right", padx=(0, 8))
            self.limits[name] = (var, title, bounds, note)
            var.trace_add("write", lambda *_a, n=name: self.check_limit(n))

        self.tables = {}
        for name, title, hint, value in (
                ("products", "Начало имени → продукция",
                 ("Если формат не находится в списке продукции CRM сам: «1280-1160 = 1280 x 1060 - 0.30». "
                 "Формат ищется и в обратном порядке (340-588 → 588 x 340)"), c.products),
                ("burn_classes", "Формат → класс обжига", ("«1030-790 = А1», «745-605 = А2», «510-400 = А3», "
                 "«1280-1060 = В0»"), c.burn_classes),
                ("clients", "Заказчик → предприятие",
                 ("Заказчик — как в имени PDF (третья часть через «_»), предприятие — точно как в CRM. Главнее "
                 "истории CRM; пополняется, когда вы отвечаете на «Чей это заказ?»"), c.clients),
                ("payments", "Заказчик → Н/П",
                 ("Только когда включено «Запоминать Н/П» (в «Правилах»): тогда главнее последней строки-пластины "
                  "и пополняется из «Чей это заказ?». Выключено — эти Н/П не применяются"), c.payments)):
            card = window._card(page, title)
            ctk.CTkLabel(card, text=hint, font=fonts["small"], text_color=window_muted(), anchor="w",
                         justify="left", wraplength=560).pack(fill="x", padx=16, pady=(10, 4))
            box = window._textbox(card, height=160 if name == "clients" else 90)
            box.pack(fill="x", padx=16, pady=(0, 12))
            box.insert("1.0", table_text(value))
            self.tables[name] = (box, title)
        card = window._card(page, "Особые предприятия")
        ctk.CTkLabel(card, text="Перевывод, брак, свои, продажа пустых: сами не подставляются — только из "
                                "таблицы или по выбору оператора. По одному в строке.",
                     font=fonts["small"], text_color=window_muted(), anchor="w", justify="left",
                     wraplength=560).pack(fill="x", padx=16, pady=(10, 4))
        self.special = window._textbox(card, height=70)
        self.special.pack(fill="x", padx=16, pady=(0, 12))
        self.special.insert("1.0", "\n".join(c.special_companies))

        card = window._card(page, "Проверка")
        row = window._row(card, "Проверить папку заказа", "Покажет то же, что Shift+F9: номер, строку CRM и "
                                                          "«Причину». Ничего не меняет")
        window._button(row, "Выбрать папку…", self.try_folder, width=150).pack(side="right")

    def switch(self, view: str | None = None) -> None:
        """«Настройки» / «Внесено» at the top of the page."""
        view = view or self.var_view.get()
        self.var_view.set(view)
        if view == VIEWS[1]:
            self.body.pack_forget()
            self.done.frame.pack(fill="both", expand=True)
            self.done.refresh()
        else:
            self.done.frame.pack_forget()
            self.body.pack(fill="both", expand=True)

    def check_limit(self, name: str, saving: bool = False) -> int | None:
        """A fuse limit as typed: a note next to its field when it is out of bounds (and, when saving, the
        ValueError that keeps it from being saved)."""
        var, title, bounds, note = self.limits[name]
        try:
            value = parse_limit(var.get(), title, bounds)
        except ValueError:
            note.configure(text=f"можно от {bounds[0]} до {bounds[1]}")
            if saving:
                raise
            return None
        note.configure(text="")
        return value

    def collect(self, new) -> None:
        c = new.ctp_crm
        c.enabled = self.var_enabled.get()
        c.crm_url = self.var_crm_url.get().strip()
        c.crm_login = self.var_crm_login.get().strip()
        password = self.var_crm_password.get()
        if password and password != PASSWORD_PLACEHOLDER:
            from .secrets import protect

            c.crm_password = protect(password)
        key = self.var_key.get().lower()
        c.hotkey, c.show_hotkey = f"<{key}>", f"<shift>+<{key}>"
        c.count_plates = self.var_count.get()
        c.roots = parse_lines(self.roots.get("1.0", "end"))
        c.counter = self.var_counter.get().strip().replace("/", "\\")
        c.copy_names = self.var_copy_names.get()
        c.copies = next((k for k, v in COPIES.items() if v == self.var_copies.get()), "count")
        c.past_days = self.var_past.get()
        c.move_to_done = self.var_move.get()
        c.remember_payment = self.var_remember_payment.get()
        for name in self.limits:
            setattr(c, name, self.check_limit(name, saving=True))
        for name, (box, title) in self.tables.items():
            parse = parse_payments if name == "payments" else parse_table
            setattr(c, name, parse(box.get("1.0", "end"), title))
        c.special_companies = parse_lines(self.special.get("1.0", "end"))
        c.reader_host = self.var_reader_host.get().strip()
        port = self.var_reader_port.get().strip() or "3306"
        if not port.isdigit() or not 0 < int(port) < 65536:
            raise ValueError(f"«Чтение CRM»: порт — число, например 3306, а здесь «{port}».")
        c.reader_port = int(port)
        c.reader_user = self.var_reader_user.get().strip() or "reader"
        c.reader_database = self.var_reader_db.get().strip() or "ptd"
        password = self.var_reader_password.get()
        if password and password != PASSWORD_PLACEHOLDER:
            from .secrets import protect

            c.reader_password = protect(password)

    def pick_counter(self) -> None:
        path = filedialog.askopenfilename(parent=self.w, title="Счётчик номеров (counter.txt)",
                                          filetypes=[("Счётчик", "*.txt"), ("Все файлы", "*.*")])
        if path:
            self.var_counter.set(path.replace("/", "\\"))

    def check_login(self) -> None:
        from .ctp import Refusal
        from .ctp_crm import Crm
        from .ctp_reader import Reader

        try:
            new = self.w.collect()
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Switcher", str(exc), parent=self.w)
            return
        self.login_status.configure(text="Проверяю…")

        def work():
            try:
                if not new.ctp_crm.reader_host.strip():
                    raise Refusal("Сначала заполните «Чтение CRM»: по нему видно, может ли этот вход вносить.")
                text = Crm(new.ctp_crm).check(Reader(new.ctp_crm))
            except Refusal as refusal:
                text = str(refusal)
            self.w.ui.call(lambda: self.login_status.configure(text=text))

        threading.Thread(target=work, daemon=True).start()

    def check_reader(self) -> None:
        from .ctp import Refusal
        from .ctp_reader import Reader

        try:
            new = self.w.collect()
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Switcher", str(exc), parent=self.w)
            return
        self.reader_status.configure(text="Проверяю…")

        def work():
            try:
                text = Reader(new.ctp_crm).check()
            except Refusal as refusal:
                text = str(refusal)
            self.w.ui.call(lambda: self.reader_status.configure(text=text))

        threading.Thread(target=work, daemon=True).start()

    def try_folder(self) -> None:
        from . import ctp_run
        from .ctp import LocalDisk, Refusal
        from .ctp_reader import Reader

        path = filedialog.askdirectory(parent=self.w, title="Папка заказа")
        if not path:
            return
        try:
            new = self.w.collect()
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Switcher", str(exc), parent=self.w)
            return
        path = path.replace("/", "\\")

        def work():
            folder = path
            if sys.platform == "win32":
                from .platform.win_explorer import network_path

                folder = network_path(path)
            reader = Reader(new.ctp_crm) if new.ctp_crm.reader_host.strip() else None
            try:
                text, error = ctp_run.describe(ctp_run.preview(folder, new.ctp_crm, LocalDisk(), reader=reader)), False
            except Refusal as refusal:
                text, error = str(refusal), True
            keys = getattr(self.w.app, "crm_keys", None)
            if keys is not None:
                keys.show_window(text, error=error)
            else:
                self.w.ui.call(lambda: messagebox.showinfo("Switcher", text, parent=self.w))

        threading.Thread(target=work, daemon=True).start()


def window_muted():
    from .gui import MUTED

    return MUTED
