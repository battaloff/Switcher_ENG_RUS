"""F9: one order folder into the CRM, from the checks to «ГОТОВ» (the prompt's «Порядок одного нажатия»).

1. every check (the folder, the day, «уже внесено» in Switcher's journal and in the CRM);
2. the whole CRM row: the product from the CRM's current list, the company and Н/П (asked once, in
   «Чей это заказ?», only if Switcher can't tell), the CRM's discount — a refusal up to here changes
   nothing and spends no number;
3. the number (ctp_number: the folder, the counter, the PDFs);
4. «уже внесено» once more with the numbered names, then the rows (plates, then burning) — a POST
   without an answer is looked for in the CRM's database, never sent again;
5. the folder into <day>\\ГОТОВ.
The journal (Switcher's profile) keeps every step, so that a press after a failure only finishes it.

A folder in ГОТОВ / НА МАШИНАХ is compared with the CRM instead (ctp_again): the same → nothing to do; changed →
its rows there get the folder's number and file names (_put_right), nothing is added; a director deleted them →
they are entered again, for the same company and Н/П.  A folder with a number in the root of the day is compared
first too: only one the CRM doesn't have goes on.  The CRM is asked, not the journal: rows are changed there.
"""

from __future__ import annotations

import datetime
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import ctp, ctp_again, ctp_number, ctp_run
from .ctp import DONE, DONE_NAME, GROUP, Refusal, Trouble, join, split
from .ctp_crm import NoAnswer
from .ctp_reader import CrmRow, ReadFailed
from .ctp_run import Plan

# The folder is busy: tried again after each of these.  An antivirus or a preview reads the PDFs that have just got their
# numbers and lets go of them in a moment; up to 0.9.14 the first pause was 2 s
MOVE_PAUSES = (0.1, 0.2, 0.4, 0.8, 1.0, 1.5)


# --- the journal ------------------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_entries (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,                 -- when (local time, ISO)
    order_id TEXT NOT NULL,
    folder_before TEXT NOT NULL,      -- the folder as it was selected
    folder TEXT NOT NULL,             -- with the number
    folder_done TEXT NOT NULL DEFAULT '',   -- in ГОТОВ ('' — not moved)
    number_given INTEGER NOT NULL,    -- 1: Switcher gave the number
    pdfs_before TEXT NOT NULL,        -- JSON
    pdfs TEXT NOT NULL,               -- JSON, with numbers
    company TEXT NOT NULL,
    company_from TEXT NOT NULL,       -- таблица / история CRM / выбор оператора
    payment TEXT NOT NULL,
    discount TEXT NOT NULL,
    rows TEXT NOT NULL,               -- JSON: [{what, product, quantity, crm_row, summ, done, was, was_product,
                                      --         fixed, deleted}]
    login TEXT NOT NULL,              -- the CRM login it was entered as
    moved TEXT NOT NULL DEFAULT '',   -- how moving to ГОТОВ ended
    spent TEXT NOT NULL DEFAULT ''    -- how long it took, and where the time went (ctp_spent; since 0.9.15)
);
CREATE INDEX IF NOT EXISTS crm_entries_order ON crm_entries(order_id);
CREATE TABLE IF NOT EXISTS crm_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,                 -- when (local time, ISO)
    kind TEXT NOT NULL,               -- 'send': one add_service request; 'fuse': F9 switched itself off
    entry_id INTEGER,                 -- the crm_entries row it was for
    text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS crm_log_kind_at ON crm_log(kind, at);
"""

# The fuse (the owner: «not a million rows at one go, the database must not go down»).  A press sends at
# most ROWS_A_PRESS rows (plates and burning); this PC at most ``sends_a_minute`` a minute and
# ``sends_a_day`` a day (the settings; 20 and 400 by default), counted by the journal.  When a minute is full, the
# folder waits for the next one (since 0.9.15: folders wait in a line and are entered many at a time, and they are
# faster than that); over a day's limit F9 switches itself off until it is switched on in the settings.  The settings
# can't go past the hard bounds below, so a mistake in a loop still can't flood the database.  For scale: in November
# the busiest operator entered 252 rows in a day.
ROWS_A_PRESS = 2
# never below ROWS_A_PRESS: with 1, a press with burning (2 rows) would trip the fuse every time
MINUTE_LIMITS = (ROWS_A_PRESS, 100)
DAY_LIMITS = (ROWS_A_PRESS, 5000)
OVER_LIMIT_NOTE = "долг больше лимита — внесено"


@dataclass
class Entry:
    id: int
    at: str
    order_id: str
    folder_before: str
    folder: str
    folder_done: str
    number_given: bool
    pdfs_before: list[str]
    pdfs: list[str]
    company: str
    company_from: str
    payment: str
    discount: str
    rows: list[dict]
    login: str
    moved: str
    spent: str = ""

    @property
    def entered(self) -> bool:
        return bool(self.rows) and all(r.get("done") for r in self.rows)

    @property
    def crm_rows(self) -> list[int]:
        """The numbers of its rows in the CRM."""
        return [r["crm_row"] for r in self.rows if r.get("crm_row")]

    def made(self, row: CrmRow) -> bool:
        """The CRM's row with a number of ours is really ours (the journal may be from a test copy of the CRM)."""
        return row.company == self.company or any(n.casefold() in row.reason.casefold() for n in self.pdfs)

    def gone(self, there: set[int]) -> list[CrmRow]:
        """Our rows the CRM doesn't have any more (a director deleted them), as they were entered."""
        reason = "\r\n +\r\n".join(self.pdfs)
        date = f"{self.at[8:10]}.{self.at[5:7]}.{self.at[:4]}"
        return [CrmRow(r["crm_row"], date, self.company, r["product"], str(r["quantity"]), reason, self.payment,
                       summ=str(r.get("summ") or ""), deleted=True)
                for r in self.rows if r.get("crm_row") and r["crm_row"] not in there]

    @property
    def numbers(self) -> str:
        return "строка CRM №" + ", ".join(map(str, self.crm_rows)) if self.crm_rows else "номер строки не известен"

    @property
    def when(self) -> str:
        """«05.12 14:31»."""
        return f"{self.at[8:10]}.{self.at[5:7]} {self.at[11:16]}"

    @property
    def deleted(self) -> bool:
        """Its rows are not in the CRM any more (seen when F9 compared the folder with it)."""
        done = [r for r in self.rows if r.get("done")]
        return bool(done) and all(r.get("deleted") for r in done)

    @property
    def where(self) -> str:
        return self.folder_done or self.folder


class Journal:
    """Switcher's own record of what F9 entered (a table of the profile's database)."""

    COLUMNS = ("id", "at", "order_id", "folder_before", "folder", "folder_done", "number_given", "pdfs_before",
               "pdfs", "company", "company_from", "payment", "discount", "rows", "login", "moved", "spent")

    def __init__(self, db, lock=None):
        self.db = db
        self.lock = lock or threading.RLock()
        with self.lock:
            self.db.executescript(_SCHEMA)
            if "spent" not in [column[1] for column in self.db.execute("PRAGMA table_info(crm_entries)")]:
                self.db.execute("ALTER TABLE crm_entries ADD COLUMN spent TEXT NOT NULL DEFAULT ''")
            self.db.commit()

    @classmethod
    def of(cls, profile) -> Journal:
        return cls(profile._db, profile._lock)

    def _entry(self, row) -> Entry:
        d = dict(zip(self.COLUMNS, row))
        for k in ("pdfs_before", "pdfs", "rows"):
            d[k] = json.loads(d[k])
        d["number_given"] = bool(d["number_given"])
        return Entry(**d)

    def add(self, **values) -> Entry:
        values.setdefault("at", datetime.datetime.now().isoformat(timespec="seconds"))
        for k in ("pdfs_before", "pdfs", "rows"):
            values[k] = json.dumps(values[k], ensure_ascii=False)
        names = [c for c in self.COLUMNS if c != "id" and c in values]
        with self.lock:
            cur = self.db.execute(f"INSERT INTO crm_entries ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                                  [values[n] for n in names])
            self.db.commit()
            return self.get(cur.lastrowid)

    def update(self, entry: Entry, **values) -> Entry:
        for k, v in values.items():
            setattr(entry, k, v)
            if k in ("pdfs_before", "pdfs", "rows"):
                v = json.dumps(v, ensure_ascii=False)
            with self.lock:
                self.db.execute(f"UPDATE crm_entries SET {k} = ? WHERE id = ?", (v, entry.id))
        with self.lock:
            self.db.commit()
        return entry

    def get(self, entry_id: int) -> Entry:
        with self.lock:
            row = self.db.execute(f"SELECT {', '.join(self.COLUMNS)} FROM crm_entries WHERE id = ?", (entry_id,)).fetchone()
        return self._entry(row)

    def find(self, order_id: str, pdf_names: list[str]) -> Entry | None:
        """The entry of this folder: the same number and one of its PDFs (numbers repeat)."""
        wanted = {n.casefold() for n in pdf_names}
        with self.lock:
            rows = self.db.execute(f"SELECT {', '.join(self.COLUMNS)} FROM crm_entries WHERE order_id = ?"
                                   " ORDER BY id DESC", (order_id,)).fetchall()
        for row in rows:
            entry = self._entry(row)
            if wanted & {n.casefold() for n in entry.pdfs}:
                return entry
        return None

    def seen_in_crm(self, order_id: str, rows: list[CrmRow]) -> None:
        """The CRM's rows of an order as they are now: «Внесено» says which of its rows were deleted there."""
        deleted = {r.id: r.deleted for r in rows}
        with self.lock:
            entries = self.db.execute(f"SELECT {', '.join(self.COLUMNS)} FROM crm_entries WHERE order_id = ?",
                                      (order_id,)).fetchall()
        for entry in map(self._entry, entries):
            other = [r for r in entry.rows if r.get("crm_row") in deleted
                     and bool(r.get("deleted")) != deleted[r["crm_row"]]]
            for r in other:
                r["deleted"] = deleted[r["crm_row"]]
            if other:
                self.update(entry, rows=entry.rows)

    def log(self, kind: str, at: datetime.datetime, entry_id: int | None = None, text: str = "") -> None:
        with self.lock:
            self.db.execute("INSERT INTO crm_log (at, kind, entry_id, text) VALUES (?, ?, ?, ?)",
                            (at.isoformat(timespec="seconds"), kind, entry_id, text))
            self.db.commit()

    def sends_since(self, at: datetime.datetime) -> int:
        """add_service requests sent from this PC since ``at``."""
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM crm_log WHERE kind = 'send' AND at >= ?",
                                   (at.isoformat(timespec="seconds"),)).fetchone()[0]

    def fuses(self, limit: int = 5) -> list[tuple[str, str]]:
        """When the fuse switched F9 off, and why (the last first)."""
        with self.lock:
            return self.db.execute("SELECT at, text FROM crm_log WHERE kind = 'fuse' ORDER BY id DESC LIMIT ?",
                                   (limit,)).fetchall()

    def recent(self, limit: int = 200, search: str = "") -> list[Entry]:
        """The last entries; ``search`` — a number or a part of a folder / company name."""
        query = f"SELECT {', '.join(self.COLUMNS)} FROM crm_entries"
        args: tuple = ()
        if search.strip():
            like = f"%{search.strip()}%"
            query += " WHERE order_id LIKE ? OR folder LIKE ? OR company LIKE ? OR pdfs LIKE ?"
            args = (like, like, like, like)
        with self.lock:
            rows = self.db.execute(query + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
        return [self._entry(r) for r in rows]


# --- moving into ГОТОВ --------------------------------------------------------------------------------------

def done_folder(day_path: str, disk: ctp.Disk) -> tuple[str, bool]:
    """The day's ГОТОВ as it is spelled there (and whether it is there yet)."""
    for entry in disk.list(day_path):
        if entry.is_dir and DONE.match(entry.name):
            return join(day_path, entry.name), True
    return join(day_path, DONE_NAME), False


def move_to_done(folder: str, day_path: str, disk: ctp.Disk, files, make_dir: Callable[[str], None],
                 sleep: Callable[[float], None] = time.sleep) -> str:
    """Move an entered folder from the root of its day into <day>\\ГОТОВ (a rename on the same share).
    Returns the new path; Refusal says why it stayed."""
    done, exists = done_folder(day_path, disk)
    _, name = split(folder)
    target = join(done, name)
    if exists and files.exists(target):
        raise Refusal("Внесена, но не перенесена: в «ГОТОВ» уже есть такая папка.")
    if not exists:
        make_dir(done)
    for pause in (*MOVE_PAUSES, None):
        try:
            files.rename(folder, target)
            return target
        except OSError:
            if pause is not None:
                sleep(pause)
    raise Refusal("Внесена, но не перенесена: папка занята. Закройте файлы из неё и нажмите F9 ещё раз — "
                  "второй раз не внесётся, только перенесётся.")


def move_back(entry: Entry, disk: ctp.Disk, files) -> str:
    """«Вернуть в корень дня»: the folder from ГОТОВ back where it was, if the place is free."""
    folder = entry.folder_done
    if not folder:
        raise Refusal("Эта папка не переносилась в «ГОТОВ».")
    day_path, name = split(folder)
    if not GROUP.match(split(day_path)[1]):
        raise Refusal("Папка уже не в «ГОТОВ».")
    while GROUP.match(split(day_path)[1]):         # <day>\\ГОТОВ, <day>\\ГОТОВ\\НА МАШИНАХ
        day_path = split(day_path)[0]
    target = join(day_path, name)
    if files.exists(target):
        raise Refusal("В корне дня уже есть папка с таким именем.")
    try:
        files.rename(folder, target)
    except OSError as exc:
        raise Refusal(f"Не перенести: {exc}. Закройте файлы из папки и попробуйте ещё раз.") from None
    return target


# --- one press ------------------------------------------------------------------------------------------------

class NotMoved(Refusal):
    """Entered before (by Switcher) but still in the root of the day: only moving is left."""

    def __init__(self, entry: Entry):
        super().__init__(f"Уже внесена {entry.when} ({entry.numbers}), но не перенесена в «ГОТОВ».")
        self.entry = entry


class Same(Refusal):
    """A folder entered before, and the CRM has just what it holds: nothing to enter (a tip, not a window)."""


class Changed(Refusal):
    """A folder entered before that the CRM doesn't have as it is now: what differs and what to do.

    ``answer``: what the window's button gives (FIX, SURE; "" — there is none): F9 on the same folder once more, with
    it.  ``entry``: it is entered and still in the root of the day, so moving it is offered too.  ``elsewhere``: the
    text for a window that has not this button (the list of Ctrl+Shift+F9)."""

    def __init__(self, check: ctp_again.Check, answer: str = "", entry: Entry | None = None):
        super().__init__(check.text(check.button if answer else ""))
        self.buttons = [(check.button, answer)] if answer else []
        self.entry, self.elsewhere = entry, check.text()


FIX, SURE = "fix", "sure"            # the answers: put the rows in the CRM right; yes, enter it
CHOSEN = "выбор оператора"           # where a company comes from (Plan.company_from)


class Fuse(Trouble):
    """Too many rows from this PC: F9 switched itself off (``settings.enabled``; the caller saves it)."""


def _within(value, bounds: tuple[int, int]) -> int:
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = bounds[0]
    return min(max(value, bounds[0]), bounds[1])


def fuse_limits(settings) -> tuple[int, int]:
    """Rows a minute and a day from the settings, never past the hard bounds (config.json edited by hand)."""
    return _within(settings.sends_a_minute, MINUTE_LIMITS), _within(settings.sends_a_day, DAY_LIMITS)


def _over(settings, journal: Journal, rows: int, now: datetime.datetime) -> tuple[str, str]:
    """Why ``rows`` more rows would be too many: for this minute, and for this day ("" — they are not)."""
    a_minute, a_day = fuse_limits(settings)
    minute = journal.sends_since(now - datetime.timedelta(minutes=1))
    day = journal.sends_since(datetime.datetime.combine(now.date(), datetime.time()))
    return (f"за последнюю минуту с этого компьютера уже {minute} строк в CRM (можно {a_minute} в минуту)"
            if minute + rows > a_minute else "",
            f"сегодня с этого компьютера уже {day} строк в CRM (можно {a_day} в день)" if day + rows > a_day else "")


LIMITS_ARE = ("Пределы меняются в настройках Switcher («Внести в CRM», «Предохранитель»): «Строк в минуту с этого "
              "компьютера» и «Строк в день с этого компьютера».")


def check_fuse(settings, journal: Journal, rows: int, now: datetime.datetime) -> None:
    """Before anything changes: may this press send ``rows`` more rows?  Fuse if not."""
    minute, day = _over(settings, journal, rows, now)
    why = minute or day
    if not why:
        return
    settings.enabled = False
    journal.log("fuse", now, text=why)
    raise Fuse(f"Предохранитель: {why}. Эта папка не внесена, номер не выдан.\n"
               "F9 выключена — включите её снова в настройках Switcher («Внести в CRM» → «Вносить по клавише»), "
               f"когда разберётесь, откуда столько строк. {LIMITS_ARE}")


def _may_send(settings, journal: Journal, rows: int, now: Callable[[], datetime.datetime],
              wait: Callable[[str], None] | None) -> None:
    """Before anything changes: ``rows`` more rows may go.  This minute has had its rows — ``wait`` is called, with the
    reason, until there is room, and with "" then; the day has — Fuse."""
    waited = False
    while wait:
        minute, day = _over(settings, journal, rows, now())
        if day or not minute:
            break
        waited = True
        wait(minute)
    if waited:
        wait("")
    check_fuse(settings, journal, rows, now())


@dataclass
class Choice:
    """The operator's answer in «Чей это заказ?»."""
    company: str
    payment: str
    remember: bool = True


def take_answer(plan: Plan, choice: Choice, settings) -> str:
    """«Чей это заказ?» is answered.  Returns the client the settings' tables have learnt ("" — none): the caller
    saves the settings."""
    client, learnt = plan.order.client, ""
    if not plan.company:
        plan.company, plan.company_from = choice.company, CHOSEN
        if choice.remember and client:
            settings.clients[client] = choice.company
            learnt = client
    if choice.remember and client and settings.remember_payment:       # off: Н/П is never kept
        settings.payments[client] = choice.payment
        learnt = client
    plan.payment, plan.payment_from = choice.payment, CHOSEN
    return learnt


@dataclass
class Result:
    order: ctp.Order
    entry: Entry
    plan: Plan | None = None           # None: rows of the CRM were put right
    moved: str = ""                    # where the folder went ('' — stayed)
    left: str = ""                     # why it stayed (entered, not moved)
    remembered: str = ""               # a client the settings' table learnt (the caller saves the settings)
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """The tip at the cursor, as the prompt has it: «id_63215 · внесено: ACME LLC (city) ·
        745 x 605 · 9 шт · П, скидка 10 % · 372 600 → ГОТОВ»."""
        text = " · ".join(_facts(self.entry))
        if self.moved:
            return text + " → ГОТОВ"
        if self.left:
            return f"{text}\n{self.left}"
        return text


def money(value) -> str:
    """372600 → «372 600» (a sum of the CRM; '' when there is none)."""
    try:
        number = float(str(value).replace(",", ".").replace(" ", ""))
    except ValueError:
        return ""
    whole = f"{number:,.2f}".replace(",", " ").removesuffix(".00")
    return whole.replace(".", ",")


def total(rows: list[dict]) -> float:
    """The CRM's sums of the rows of an entry."""
    found = 0.0
    for r in rows:
        try:
            found += float(str(r.get("summ") or 0).replace(",", "."))
        except ValueError:
            pass
    return found


def _facts(e: Entry) -> list[str]:
    plates = e.rows[0] if e.rows else {}
    size = str(plates.get("product") or "").split(" - ")[0].strip()
    did = ("исправлено в CRM" if any(r.get("fixed") for r in e.rows)
           else "внесено заново" if any("was" in r for r in e.rows) else "внесено")
    facts = [f"id_{e.order_id}", f"{did}: {e.company}"]
    if size:
        old = str(plates.get("was_product") or "").split(" - ")[0].strip()
        facts.append(f"{size} (было {old})" if old and old != size else size)
    was = f" (было {plates['was']})" if plates.get("was") not in (None, plates.get("quantity")) else ""
    facts.append(f"{plates.get('quantity', '?')} шт{was}" + (" + обжиг" if len(e.rows) > 1 else ""))
    facts.append(f"{e.payment}, скидка {e.discount} %" if e.discount not in ("", "0") else f"{e.payment}, без скидки")
    if total(e.rows):
        facts.append(money(total(e.rows)))
    if any(r.get("over_limit") for r in e.rows):
        facts.append(OVER_LIMIT_NOTE)
    return facts


def entry_line(e: Entry) -> str:
    """One line of the «Внесено» page."""
    if not e.entered:
        state = "внесена не вся: " + ", ".join(r["what"] for r in e.rows if not r.get("done"))
    elif e.deleted:
        state = "в CRM удалена"
    elif e.folder_done:
        state = "в «ГОТОВ»"
    else:
        state = "не перенесена"
    return f"{e.when} · " + " · ".join(_facts(e)) + f" — {state}"


def entry_details(e: Entry) -> str:
    """«Подробнее» on the «Внесено» page: everything the journal keeps."""
    lines = [f"id_{e.order_id} · {e.at.replace('T', ' ')} · вход CRM «{e.login}»",
             f"Предприятие: {e.company} ({e.company_from}), {e.payment}, скидка {e.discount} %"]
    if e.spent:
        lines.append(f"Время: {e.spent}")
    lines += ["", "Строки CRM:"]
    for r in e.rows:
        crm_row = f"№{r['crm_row']}" if r.get("crm_row") else "номер не известен"
        state = crm_row + (f", сумма {money(r['summ'])}" if r.get("summ") else "") if r.get("done") else "не внесена"
        if r.get("over_limit"):
            state += f" ({OVER_LIMIT_NOTE})"
        if r.get("fixed"):
            state += " (исправлена)"
        if r.get("deleted"):
            state += " — потом удалена в CRM"
        was = f" (было {r['was']})" if "was" in r else ""
        other = f" (была {r['was_product']})" if r.get("was_product") else ""
        lines.append(f"  • {r['what']}: {r['product']}{other} · {r['quantity']} шт{was} — {state}")
    lines += ["", "Папка:", f"  была: {e.folder_before}"]
    if e.folder != e.folder_before:
        lines.append(f"  с номером: {e.folder}" + ("" if e.number_given else " (номер был)"))
    if e.folder_done:
        lines.append(f"  в «ГОТОВ»: {e.folder_done}")
    if e.moved and e.moved != "перенесена":
        lines.append(f"  {e.moved}")
    lines += ["", "PDF:"] + [f"  {name}" for name in e.pdfs]
    return "\n".join(lines)


def _row_of(rows: list[CrmRow], reason: str, burn: bool) -> CrmRow | None:
    want = " ".join(reason.split()).casefold()
    for r in rows:
        if r.burn == burn and " ".join(r.reason.split()).casefold() == want:
            return r
    return None


def enter(path: str, settings, disk: ctp.Disk, files, reader, crm, journal: Journal,
          today: datetime.date | None = None, ask: Callable[[Plan, list[str]], Choice | None] | None = None,
          counter=None, renamed=None, changed=None, make_dir=None, sleep=time.sleep,
          now: Callable[[], datetime.datetime] = datetime.datetime.now, answer: str = "",
          shown: Plan | None = None, wait: Callable[[str], None] | None = None) -> Result:
    """F9 on ``path``.  Refusal at any step says why (and what was already done); Fuse: F9 is off now.
    ``answer``: the button of a Changed window was pressed (FIX, SURE).  ``shown``: the plan the operator has seen and
    agreed to (a batch): that is entered, or nothing.  ``wait``: called while this minute has had its rows."""
    today = today or datetime.date.today()
    order = ctp.read_order(path, settings.roots, disk, today=today, copies=settings.copies,
                           past_days=settings.past_days)
    before_folder, before_pdfs = order.path, [p.name for p in order.pdfs]
    entry = journal.find(order.order_id, before_pdfs) if order.order_id else None
    check, remembered = None, ""

    def into_done(result: Result) -> Result:
        return _into_done(result, settings, disk, files, journal, make_dir, renamed, sleep)

    if order.location.done:
        return _again(order, entry, settings, disk, files, reader, crm, journal, today, answer, changed, now, wait)
    if order.order_id:
        check, entry = _entered_before(order, entry, settings, disk, reader, journal, today, answer)
        if answer == FIX and check.fix:
            return into_done(_put_right(check, entry, settings, disk, files, reader, crm, journal, today, changed, now,
                                        wait))

    # 2. the whole row — nothing changes before it is known
    products = crm.products()
    plan = ctp_run.plan(order, settings, products, None)
    ctp_run.consult(plan, reader, today, check)
    if len(plan.rows) > ROWS_A_PRESS:      # the fuse: never more rows at one press than plates and burning
        raise Refusal(f"В плане {len(plan.rows)} строк CRM, а за одно нажатие можно {ROWS_A_PRESS} (пластины "
                      "и обжиг). Ничего не внесено.")
    if entry and not (check and check.own):      # a press that stopped before its first row: the same company as then
        plan.company, plan.company_from, plan.payment = entry.company, entry.company_from, entry.payment
    if shown and not (check and check.own):
        plan.company, plan.company_from = shown.company, shown.company_from
        plan.payment, plan.payment_from = shown.payment, shown.payment_from
    if not plan.company or not plan.payment:
        if ask is None:
            raise Refusal(f"Не знаю, чей это заказ: {plan.company_note or plan.payment_note}.")
        choice = ask(plan, reader.companies())
        if choice is None:
            raise Refusal("Отменено: ничего не внесено.")
        if not reader.company_exists(choice.company):
            raise Refusal(f"В CRM нет предприятия «{choice.company}».")
        remembered = take_answer(plan, choice, settings)
    if shown and _in_short(plan) != _in_short(shown):
        raise Refusal(f"Пока папка ждала своей очереди, она или CRM изменились: было «{_in_short(shown)}», стало "
                      f"«{_in_short(plan)}». Не внесена — посмотрите её отдельно: Shift+F9, потом F9.")
    discount = crm.discount(plan.company, plan.payment)
    _may_send(settings, journal, sum(1 for r in plan.rows if r.entered is None), now, wait)

    # 3. the number
    number_given = not order.order_id
    counter = counter or (lambda: ctp_number.open_counter(settings.counter))
    order_id = ctp_number.give_number(order, counter, disk, files, renamed, changed, today, sleep)
    plan.order_id = order_id
    reason = ctp.reason(order)
    names = [p.name for p in order.pdfs]

    # 4. the rows — «уже внесено» once more, just before sending
    already = reader.entered(names, order_id, today)
    rows = _rows(plan)
    prior = {r["what"]: r for r in entry.rows if r.get("done") and not r.get("deleted")} if entry else {}
    for mine, row in zip(rows, plan.rows):
        if mine["what"] in prior:      # entered by an earlier press
            mine.update(prior[mine["what"]])
            continue
        found = _row_of(already, reason, row.what == "обжиг") or row.entered
        if found:                      # in the CRM already (by hand, or a press whose answer was lost)
            mine.update(crm_row=found.id, summ=found.summ, done=True)
    if entry is None:
        entry = journal.add(order_id=order_id, folder_before=before_folder, folder=order.path,
                            number_given=number_given, pdfs_before=before_pdfs, pdfs=names, company=plan.company,
                            company_from=plan.company_from, payment=plan.payment, discount=discount, rows=rows,
                            login=settings.crm_login)
    else:
        entry = journal.update(entry, folder=order.path, pdfs=names, rows=rows)
    entry = _send(plan, rows, entry, reason, discount, reader, crm, journal, now)

    # 5. into ГОТОВ
    return into_done(Result(order, entry, plan, remembered=remembered))


def _in_short(plan: Plan) -> str:
    return " · ".join([f"{plan.company}, {plan.payment}"] + [f"{r.product_text} {r.quantity} шт" for r in plan.rows])


def _into_done(result: Result, settings, disk: ctp.Disk, files, journal: Journal, make_dir, renamed,
               sleep) -> Result:
    """An entered folder from the root of its day into ГОТОВ (the settings may say not to)."""
    order = result.order
    if settings.move_to_done:
        try:
            result.moved = move_to_done(order.path, order.location.day_path, disk, files,
                                        make_dir or (lambda p: None), sleep)
            journal.update(result.entry, folder_done=result.moved, moved="перенесена")
            if renamed:
                renamed(order.path, result.moved)
        except Refusal as why:
            result.left = str(why)
            journal.update(result.entry, moved=str(why))
    return result


def _rows(plan: Plan) -> list[dict]:
    """The plan's rows as the journal keeps them; none is entered yet."""
    return [{"what": r.what, "product": r.product.name if r.product else r.product_text, "quantity": r.quantity,
             "crm_row": None, "summ": "", "done": False} for r in plan.rows]


def _send(plan: Plan, rows: list[dict], entry: Entry, reason: str, discount: str, reader, crm, journal: Journal,
          now: Callable[[], datetime.datetime]) -> Entry:
    """The rows that are not in the CRM yet, one by one; the journal learns each at once."""
    sent = 0
    for mine, row in zip(rows, plan.rows):
        if mine["done"]:
            continue
        if sent >= ROWS_A_PRESS:           # can't happen (the plan was checked); the fuse holds anyway
            raise Refusal(f"За одно нажатие больше {ROWS_A_PRESS} строк CRM не вношу.")
        last = reader.last_id()
        lost, over = None, False
        journal.log("send", now(), entry.id, row.what)     # counted before it goes: a lost answer counts too
        sent += 1
        try:
            over = crm.add_service(plan.company, row.product, row.quantity, reason, discount, plan.payment)
        except NoAnswer as exc:
            lost = exc
        # the new row: its number and sum for the journal (and, without an answer, whether it landed)
        landed = _row_of(reader.rows_after(last, plan.company), reason, row.what == "обжиг")
        if lost is not None and landed is None:
            raise Trouble(f"CRM не ответила ({lost}), и строки «{row.what}» в CRM нет. Нажмите F9 ещё раз.")
        mine.update(crm_row=landed.id if landed else None, summ=landed.summ if landed else "", done=True)
        if over:
            mine["over_limit"] = True
        entry = journal.update(entry, rows=rows)
    return entry


def _entered_before(order: ctp.Order, entry: Entry | None, settings, disk: ctp.Disk, reader, journal: Journal,
                    today: datetime.date, answer: str) -> tuple[ctp_again.Check, Entry | None]:
    """A folder with a number in the root of its day: does the CRM have this order, and as it is now?

    Raises NotMoved (it does; only the move is left) or Changed; else the comparison and the journal's
    ``entry`` to go on with — None when its rows were deleted in the CRM: then it is entered like any other."""
    whole = entry if entry and entry.entered else None

    def here() -> Entry | None:
        """``whole``, wherever its folder is now (renamed since): «Перенести в ГОТОВ» moves it from there."""
        return journal.update(whole, folder=order.path) if whole and whole.folder != order.path else whole

    try:
        check = ctp_again.check(order, reader, settings, today, disk, entry)
    except ReadFailed:
        if whole:                      # the journal is enough to offer the move
            raise NotMoved(here()) from None
        raise
    journal.seen_in_crm(order.order_id, check.own + check.deleted)
    if answer == FIX and check.fix:
        return check, entry
    if check.unsure:                                 # the entry may be the other folder's too: no move either
        raise Changed(check)
    whole = here()
    if check.fix and check.in_the_way:
        raise Changed(check, FIX, whole)
    if check.stale or check.guessed:                 # for an operator to put right
        raise Changed(check, entry=whole)
    if check.in_the_way and answer != SURE:          # a row beside it that may be this order's
        raise Changed(check, SURE, whole)
    if whole and (not check.known or not check.missing):        # not known: the journal has no row numbers either
        raise NotMoved(whole)
    if entry:
        entry = journal.get(entry.id)                # with what the CRM has just told
    return check, None if entry and entry.deleted else entry


def _put_right(check: ctp_again.Check, entry: Entry | None, settings, disk: ctp.Disk, files, reader, crm,
               journal: Journal, today: datetime.date, changed, now, wait) -> Result:
    """The order's rows in the CRM get the folder's number, product and file names, the way an operator changes
    them on the CRM's page «Изменить услугу» (crm.change_service).  Nothing is added; the date stays, so a
    folder of another day is put right too."""
    order = check.order
    _may_send(settings, journal, len(check.fix), now, wait)
    pdfs_before = [p.name for p in order.pdfs]
    ctp_number.mark_pdfs(order, order.order_id, files, changed)       # a PDF saved again has no number yet
    reason, names = ctp.reason(order), [p.name for p in order.pdfs]
    fresh = ctp_again.check(order, reader, settings, today, disk, entry)      # once more, just before sending
    if [(r.id, r.quantity, r.product, *new) for r, *new in fresh.fix] != [(r.id, r.quantity, r.product, *new)
                                                                          for r, *new in check.fix]:
        raise Refusal("Пока Switcher готовил строку, этот заказ в CRM изменился. Ничего не исправлено, нажмите F9 "
                      "ещё раз.")
    after = {}
    # the plates last: stopped half way, the order is still «changed»
    for row, number, product in reversed(check.fix):
        journal.log("send", now(), entry.id if entry else None, f"исправить №{row.id}")
        lost = None
        try:
            crm.change_service(row, number, reason, product)
        except NoAnswer as exc:
            lost = exc
        there = reader.row(row.id)
        as_wanted = there is not None and ctp_again.count(there) == number and (
            product is None or ctp_again.same_product(there.product, product.name))
        if lost is not None and as_wanted and ctp_again.count(row) == number and not product:
            as_wanted = _row_of([there], reason, there.burn) is not None           # only the names were to change
        if not as_wanted:
            raise Refusal(f"CRM не ответила ({lost}), строка №{row.id} прежняя. Нажмите F9 ещё раз." if lost else
                          f"CRM ответила, что строка №{row.id} изменена, но количество или продукция в ней прежние. "
                          "Проверьте её в CRM.")
        after[row.id] = there
    rows = []
    for part in (check.plates, check.burn):
        for row in part.rows:
            now_there = after.get(row.id, row)
            rows.append({"what": part.what, "product": now_there.product, "quantity": ctp_again.count(now_there),
                         "crm_row": row.id, "summ": now_there.summ, "done": True})
            if row.id in after:
                rows[-1].update(was=ctp_again.count(row), fixed=True)
            if now_there.product != row.product:
                rows[-1]["was_product"] = row.product
    old, done = check.base, order.location.done
    entry = journal.add(order_id=order.order_id, folder_before=order.path, folder=order.path,
                        folder_done=order.path if done else "", number_given=False, pdfs_before=pdfs_before,
                        pdfs=names, company=old.company, company_from="строка была в CRM, исправлена",
                        payment=old.payment, discount=old.discount, rows=rows, login=settings.crm_login,
                        moved="исправлена, где лежала" if done else "")
    return Result(order, entry)


def _again(order: ctp.Order, entry: Entry | None, settings, disk: ctp.Disk, files, reader, crm, journal: Journal,
           today: datetime.date, answer: str, changed, now, wait) -> Result:
    """F9 on a folder in ГОТОВ or НА МАШИНАХ: compare it with the CRM, put its rows there right, or enter what
    a director deleted (or was left when an earlier press stopped half way).  The folder stays where it lies.
    ``entry``: the journal's, if this PC entered it.  Raises Same, Changed; a Result — done."""
    half = entry if entry and not entry.entered else None      # an earlier press stopped half way
    check = ctp_again.check(order, reader, settings, today, disk, entry)
    journal.seen_in_crm(order.order_id, check.own + check.deleted)
    if check.fix:
        if answer != FIX:
            raise Changed(check, FIX)
        return _put_right(check, entry, settings, disk, files, reader, crm, journal, today, changed, now, wait)
    if not check.known or not check.missing or check.stale or check.unsure or not check.may_enter:
        raise Same(check.tip()) if check.plain else Changed(check)              # nothing F9 may do
    if check.doubt(half is not None) and answer != SURE:
        raise Changed(check, SURE)

    # the rows, for the company and Н/П of the old ones: it is the same order
    plan = ctp_run.plan(order, settings, crm.products(), None)
    old = check.base
    plan.company, plan.company_from = old.company, f"как в прежней строке CRM №{old.id}"
    plan.payment = old.payment or (reader.payment(old.company) if old.company else None)
    if not old.company or not reader.company_exists(old.company) or not plan.payment:
        raise Refusal(f"Не знаю предприятие или Н/П: они берутся из прежней строки CRM №{old.id} ({old.short()}). "
                      "Внесите заново руками.")
    if len(check.missing) > ROWS_A_PRESS:
        raise Refusal(f"За одно нажатие больше {ROWS_A_PRESS} строк CRM не вношу.")
    discount = crm.discount(plan.company, plan.payment)
    _may_send(settings, journal, len(check.missing), now, wait)
    pdfs_before = [p.name for p in order.pdfs]
    ctp_number.mark_pdfs(order, order.order_id, files, changed)       # a PDF saved again has no number yet
    reason, names = ctp.reason(order), [p.name for p in order.pdfs]
    fresh = ctp_again.check(order, reader, settings, today, disk, entry)      # once more, just before sending
    if fresh.stale or [p.what for p in fresh.missing] != [p.what for p in check.missing]:
        raise Refusal("Пока Switcher готовил строку, этот заказ в CRM изменился. Ничего не внесено, нажмите F9 ещё "
                      "раз.")
    prior = {r["what"]: r for r in half.rows if r.get("done")} if half else {}
    rows = _rows(plan)
    for mine in rows:
        part = check.plates if mine["what"] == ctp_again.PLATES else check.burn
        if part.rows:                  # in the CRM, and right (or not Switcher's to touch)
            mine.update(quantity=part.have, crm_row=part.rows[-1].id, summ=part.rows[-1].summ, done=True)
            if "was" in prior.get(mine["what"], {}):
                mine["was"] = prior[mine["what"]]["was"]
        elif part.deleted:
            mine["was"] = ctp_again.count(part.deleted)
    where = {"folder": order.path, "folder_done": order.path, "moved": "внесена заново, где лежала"}
    if half:
        entry = journal.update(half, pdfs=names, rows=rows, **where)
    else:
        entry = journal.add(order_id=order.order_id, folder_before=order.path, number_given=False,
                            pdfs_before=pdfs_before, pdfs=names, company=plan.company,
                            company_from=plan.company_from, payment=plan.payment, discount=discount, rows=rows,
                            login=settings.crm_login, **where)
    return Result(order, _send(plan, rows, entry, reason, discount, reader, crm, journal, now), plan)


def finish_move(entry: Entry, disk: ctp.Disk, files, journal: Journal, make_dir, renamed=None,
                sleep=time.sleep) -> str:
    """«Перенести в ГОТОВ» for a folder entered before."""
    day_path, _ = split(entry.folder)
    target = move_to_done(entry.folder, day_path, disk, files, make_dir, sleep)
    journal.update(entry, folder_done=target, moved="перенесена")
    if renamed:
        renamed(entry.folder, target)
    return target


def take_back(entry: Entry, disk: ctp.Disk, files, journal: Journal, renamed=None) -> str:
    """«Вернуть в корень дня» (the CRM's row stays: it is deleted in the CRM, not here)."""
    done = entry.folder_done
    target = move_back(entry, disk, files)
    journal.update(entry, folder=target, folder_done="", moved="возвращена в корень дня")
    if renamed:
        renamed(done, target)
    return target
