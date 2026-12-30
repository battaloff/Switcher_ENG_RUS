"""User settings (``config.json`` next to the profile). Unknown keys are ignored."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


@dataclass
class Hotkeys:
    # "double_shift" / "double_ctrl" = tap the key twice; otherwise pynput syntax, e.g.
    # "<ctrl>+<alt>+x" or "<pause>"; "" = off.  The settings window records them.
    convert_last: str = "double_shift"      # convert the last word / undo the last auto-switch
    convert_selection: str = "<shift>+<pause>"  # the selected text in the other layout, like Punto
    fix_selection: str = ""                 # fix the selected text word by word: layout, typos, Claude
    ai_fix: str = "<ctrl>+<alt>+<space>"    # let Claude fix the current phrase or the selection
    toggle: str = "<ctrl>+<alt>+s"          # pause / resume auto-switching


@dataclass
class Learning:
    enabled: bool = True
    min_vocab_count: int = 2           # uses before a new word counts as "yours"
    typo_rules: bool = True            # learn "wrong word → right word" from your retypes
    typo_min_repeats: int = 2          # same fix seen this many times → rule
    journal_size: int = 5000


@dataclass
class AI:
    enabled: bool = True
    api_key: str = ""                  # set from the settings window (encrypted); else ANTHROPIC_API_KEY
    model: str = "claude-opus-5-5"
    review_every: int = 20             # corrections between automatic profile reviews (0 = only manual)
    fix_typos: bool = False            # let the AI phrase fix also correct spelling
    timeout: float = 30.0


@dataclass
class Updates:
    check_automatically: bool = True   # look for a new version on GitHub twice a day


def _save_bar_buttons() -> list[dict]:
    from .savebar import default_buttons

    return default_buttons()


@dataclass
class SaveBar:
    """The «Сохранить как» panel: buttons in file-save dialogs that copy the folder's name."""
    enabled: bool = True
    # {"label", "prefix", "suffix", "hotkey", "enabled"}; the first one is the main (yellow) button
    buttons: list[dict] = field(default_factory=_save_bar_buttons)
    place: str = "inside"              # "inside": next to «Новая папка»; "above": over the dialog
    gap: int = 16                      # pixels (at 100 %) between «Новая папка» and the panel
    make_pdf_folder: bool = True       # a click also creates "PDF" in the folder and opens it
    tooltips: bool = False             # what a button copies, when the mouse is over it
    notifications: bool = False        # "Скопировано: …" after a click (errors are always shown)


@dataclass
class CorelDocker:
    """A CorelDRAW docker made by Docker Studio whose buttons are edited in the settings."""
    folder: str = ""                   # the docker's folder; "": found in CorelDRAW's Addons


@dataclass
class CtpCrm:
    """«Внести в CRM»: F9 on an order folder (Explorer, RustyFiles) gives it its number like the shop's F7, enters
    it into the shop's CRM and moves it into ГОТОВ (ctp.py, ctp_run.py).  Addresses, folders, logins and
    the tables are the user's own: empty here."""
    enabled: bool = False              # F9 enters orders; off: only Shift+F9 (show what F9 would do)
    hotkey: str = "<f9>"
    show_hotkey: str = "<shift>+<f9>"
    count_plates: bool = True          # F8 signs order folders with their plates (ctp_plates.py), Shift+F8 only shows
    count_hotkey: str = "<f8>"
    show_count_hotkey: str = "<shift>+<f8>"
    roots: list[str] = field(default_factory=list)   # the main CtP folders; nothing works without one
    counter: str = ""                  # the file with the next order number (F7's counter.txt)
    copy_names: bool = False           # also copy the PDF names to the clipboard, as F7 does
    crm_url: str = ""                  # …/programm/
    crm_login: str = ""
    crm_password: str = ""             # encrypted (secrets.protect)
    reader_host: str = ""              # the CRM's MySQL, a user that may only SELECT
    reader_port: int = 3306
    reader_user: str = "reader"
    reader_password: str = ""          # encrypted
    reader_database: str = "ptd"
    products: dict[str, str] = field(default_factory=dict)       # start of a PDF name → CRM product
    burn_classes: dict[str, str] = field(default_factory=dict)   # format → burning class (А1, А2, А3, В0)
    clients: dict[str, str] = field(default_factory=dict)        # client in PDF names → CRM company
    special_companies: list[str] = field(default_factory=list)   # only from the table or the operator
    copies: str = "count"              # «… — копия.pdf»: "count" as one more set, "refuse"
    past_days: bool = False            # enter folders of other days too (the CRM dates the row today)
    move_to_done: bool = True          # move the folder into <day>\ГОТОВ once the CRM has it
    # Н/П is the company's last plate row every time (the owner's decision); on: «запомнить» in «Чей это
    # заказ?» also keeps the client's Н/П and a kept one comes first.  Off: kept ones are not used.
    remember_payment: bool = False
    payments: dict[str, str] = field(default_factory=dict)       # client in PDF names → «Н» / «П»
    # the fuse: rows this PC may send a minute / a day (ctp_enter.MINUTE_LIMITS, DAY_LIMITS: the hard bounds)
    sends_a_minute: int = 20
    sends_a_day: int = 400


@dataclass
class Config:
    enabled: bool = True
    auto_switch: bool = True
    threshold: float = 2.0
    look_back: bool = True             # also fix the previous short word ("e vtyz" → "у меня")
    convert_on_enter: bool = False     # Enter may already have sent the message in chats
    fix_caps_lock: bool = True         # "пРИВЕТ" → "Привет"
    fix_two_capitals: bool = True      # "ЗДравствуйте" → "Здравствуйте"
    writes_uzbek: bool = False         # leave Uzbek words alone: "олдин" is not a typo of "один"
    english_in_save_dialogs: bool = True  # "Save As": the file name is typed on the English layout
    # what the user starts typing → what Switcher completes it to: {"015": "015-510-400_4_"}
    snippets: dict[str, str] = field(default_factory=dict)
    snippets_enabled: bool = True      # off: the snippets stay in the list, nothing is completed
    # only in "Save As" / "Export" file dialogs: "745" typed as a size in CorelDRAW stays "745"
    snippets_only_in_save_dialogs: bool = True
    # AutoHotkey scripts in the manager: path → start it together with Switcher
    ahk_scripts: dict[str, bool] = field(default_factory=dict)
    early_switch: bool = True          # like Punto: switch after the first 3-4 letters, not at the end
    autocorrect: bool = True           # fix typos at the end of a word: "превет" → "привет"
    ru_variant: str = "auto"           # "pc" | "mac" | "auto"
    typing_delay_ms: float = 2.0
    excluded_apps: list[str] = field(default_factory=lambda: [
        "keepass", "keepassxc", "1password", "bitwarden", "lastpass", "enpass", "dashlane",
    ])
    # Code-heavy apps: switching needs a larger margin there by default.
    careful_apps: list[str] = field(default_factory=lambda: [
        "code", "idea", "pycharm", "webstorm", "clion", "goland", "rider", "sublime_text", "vim", "nvim",
        "terminal", "iterm2", "windowsterminal", "cmd", "powershell", "wezterm", "alacritty", "kitty",
        "gnome-terminal", "konsole", "xterm",
    ])
    careful_extra: float = 1.0
    hotkeys: Hotkeys = field(default_factory=Hotkeys)
    learning: Learning = field(default_factory=Learning)
    ai: AI = field(default_factory=AI)
    updates: Updates = field(default_factory=Updates)
    save_bar: SaveBar = field(default_factory=SaveBar)
    corel_docker: CorelDocker = field(default_factory=CorelDocker)
    ctp_crm: CtpCrm = field(default_factory=CtpCrm)
    config_version: int = 1           # bumped when an update has to adjust saved settings

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def _merge(cls, data: dict[str, Any]):
    kwargs = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        value = data[f.name]
        default = f.default_factory() if callable(f.default_factory) else f.default  # type: ignore[misc]
        if is_dataclass(default) and isinstance(value, dict):
            value = _merge(type(default), value)
        kwargs[f.name] = value
    return cls(**kwargs)


def load_config(path: Path | None = None) -> Config:
    from .paths import config_path

    path = path or config_path()
    if not path.exists():
        config = Config()
        try:
            config.save(path)
        except OSError:
            pass
        return config
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    config = _merge(Config, data)
    if _migrate(config, data):
        try:
            config.save(path)
        except OSError:
            pass
    return config


OLD_SELECTION_HOTKEY = "<ctrl>+<alt>+c"


def _migrate(config: Config, data: dict[str, Any]) -> bool:
    """Bring a config file from an older version up to date; True if something changed."""
    if data.get("config_version", 0) >= 1:
        return False
    # 0.3.1: fixing the selection moved to Punto's Shift+Pause, unless the user chose their own key
    hotkeys = vars(config.hotkeys)
    if hotkeys["convert_selection"] == OLD_SELECTION_HOTKEY and "<shift>+<pause>" not in hotkeys.values():
        config.hotkeys.convert_selection = "<shift>+<pause>"
    config.config_version = 1
    return True
