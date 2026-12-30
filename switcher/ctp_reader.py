"""Reading the CRM for «Внести в CRM»: what is already entered, whose a client is, Н or П.

Only SELECTs, as the MySQL user the owner made for reading (``reader``; the orders journal reads the
CRM the same way).  Nothing here writes: rows are entered through the CRM's own form (HTTP), so
that the CRM does its own checks, sums and balances.

What the CRM keeps (table ``service``, one row per product of an order):
- ``product_type`` "1" — plates, and their burning (a product of its own);
- a row that is there counts: only a director deletes one, and then it is gone (DELETE).  ``active`` says
  nothing about that: the CRM sets it once, to 0 when the row was entered with «Отданная сумма» (that
  payment waits for the director), and never reads it — a row taken for deleted by it was entered twice;
- ``date`` — the text «ГГГГ.ММ.ДД»; ``payment_type`` 1 Н, 2 П;
- ``reason`` — the PDF names, «\\r\\n +\\r\\n» between them (a browser sends a form's text box with
  CRLF), HTML-encoded by the CRM (``check_value``: ``&#039;``, ``&amp;``, ``&#92;``…);
- ``company`` → ``company.id`` (whose ``name`` is encoded the same way), ``product_name`` →
  ``product.id``, ``user_id`` → ``users.id``.
"""

from __future__ import annotations

import contextlib
import datetime
import functools
import html
import re
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from . import ctp
from .ctp import Trouble

ENTERED_DAYS = 60            # «уже в CRM»: a plate row of the last 60 days with a PDF of the folder
# The rows of a folder in ГОТОВ, by its number: from this many days before the folder's day (work for
# Monday is entered on Friday).  Not more: numbers repeat, and a repeat order made by copying an old
# folder has the old order's number and names
ORDER_DAYS_BEFORE = 3
# Whose a client is: the company that has at least HISTORY_SHARE of the client's plate rows of half a
# year.  November 2026 (4839 plate rows, each decided by the history before its day): the company of
# 4472 (92.4 %), 11 of them not the one the operator chose (0.25 %: mostly a client entered under
# another company that day); 367 asked («Чей это заказ?»), 366 of them new clients.  Two rows at
# least, or 90 %, asked more and still erred (9 and 6).
HISTORY_DAYS = 183
HISTORY_SHARE = 0.8
HISTORY_MIN_ROWS = 1
CACHE_SECONDS = 600
IDLE_SECONDS = 120           # a connection unused for longer may be dead (the server restarted, this PC slept)
KEEP_SECONDS = 3600          # … and an hour after the last question it is closed
JUST_ADDED = 50              # rows are read again from this many before the last one: one with a lower number may land later
PLATES = "1"                 # service.product_type
PAYMENT = {1: "Н", 2: "П"}   # service.payment_type
PAYMENT_CODE = {v: k for k, v in PAYMENT.items()}
# deliberate rows on other people's files (a redo, a reject): never «the client's company»
REDO_COMPANY = re.compile(r"^\s*brak|perevivod|перевывод", re.IGNORECASE)


# --- how names are spelled (the orders journal's rules, so that both read clients alike) --------------

STOP = {"print", "prints", "pack", "group", "ctp", "для", "panch", "chp", "ooo", "llc", "color",
        "colors", "new", "a1", "a2", "a3", "a4", "клапан", "обжиг", "стп", "stp", "mpanch", "kl",
        "goss", "zakaz", "заказ", "the"}
LAT = str.maketrans({"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "j",
                     "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
                     "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c",
                     "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e",
                     "ю": "yu", "я": "ya"})
# service words after the client in a file name: «… 1280 KL 11 + обжиг»
CLIENT_NOISE = {"стп", "см", "краски", "краска", "только", "загиб", "обжиг", "обжигом", "без", "макет",
                "форма", "копия", "kl", "kla", "klapan", "ctp", "cmyk", "cmk", "myk", "panch", "mpanch",
                "new", "final", "copy", "maket"}


@functools.lru_cache(maxsize=50_000)
def norm(word: str) -> str:
    """One word in a common spelling: Latin letters, x→h, q→k, y→i, no doubled letters."""
    w = word.lower().translate(LAT)
    w = w.replace("x", "h").replace("q", "k").replace("w", "v").replace("iy", "i").replace("y", "i")
    return re.sub(r"(.)\1+", r"\1", w)


NOISE = {norm(w) for w in CLIENT_NOISE}


def words(text: str) -> list[str]:
    return [norm(w) for w in re.findall(r"[a-zа-яё0-9]+", (text or "").lower())
            if w not in STOP and len(w) >= 2]


def client_words(client: str) -> tuple[str, ...]:
    """The significant words of a client from a file name, in the common spelling; a client is found
    in the history by all of them, exactly («ABC print» → ("abc",), «Nova tara1» → ("nova", "tara")).

    The orders journal finds a client by the first word with a typo allowed; that suits its warnings, but
    choosing the company by it was wrong 7 times as often in November (80 rows of the 4387 it chose,
    against 11 of 4472), mixing up clients that begin alike."""
    cut = (re.sub(r"\d+$", "", w) for w in words(client))
    return tuple(w for w in cut if len(w) >= 3 and w.isalpha() and w not in NOISE)


def _alike(a: str, b: str) -> bool:
    """Two words in the common spelling name the same thing (one begins the other: «rassvet» ~ «rassvetprint»)."""
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def similar(client: str, companies: Iterable[str], first: Iterable[str] = (), limit: int = 8) -> list[str]:
    """Companies for «Чей это заказ?» to suggest: ``first`` (those the history saw the client on), then the
    names sharing most words with the client in the common spelling (latin, x≈h, q≈k, y≈i, no doubled
    letters, print / group / ctp / panch not counted)."""
    mine = client_words(client)
    chosen = [c for c in first if c]
    if mine:
        scored = []
        for company in companies:
            if not_a_client_company(company):      # archived names, redo / reject rows: never suggested
                continue
            theirs = [w for w in words(company) if w.isalpha()]
            score = sum(any(_alike(w, t) for t in theirs) for w in mine)
            if score:
                scored.append((-score, len(company), company))
        chosen += [c for _, _, c in sorted(scored)]
    unique = list(dict.fromkeys(chosen))
    return unique[:limit]


def find(companies: Iterable[str], query: str, limit: int = 200) -> list[str]:
    """The companies a search box shows: those containing what is typed, as typed or in the common
    spelling (so «rassvet» finds «РАССВЕТ»), those beginning with it first."""
    query = query.strip()
    if not query:
        return list(companies)[:limit]
    plain = query.casefold()
    spelled = words(query)
    hits = []
    for company in companies:
        name = company.casefold()
        if plain in name:
            hits.append((0 if name.startswith(plain) else 1, company))
        elif spelled:
            theirs = words(company)
            if all(any(t.startswith(w) or w in t for t in theirs) for w in spelled):
                hits.append((2, company))
    return [c for _, c in sorted(hits, key=lambda h: (h[0], h[1].casefold()))][:limit]


# --- rows -------------------------------------------------------------------------------------------

def text(value) -> str:
    """A text the CRM stored (HTML-encoded) as it was typed."""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return html.unescape(str(value or ""))


SEPARATOR = re.compile(r"\s*\r?\n\s*\+?\s*")


def reason_files(reason: str) -> list[str]:
    """The file names in a «Причина» (one per line, « +» lines between them)."""
    return [line.strip() for line in SEPARATOR.split(reason or "") if line.strip().lower().endswith(".pdf")]


def crm_date(value: str) -> str:
    """«2026.12.05» → «05.12.2026»."""
    parts = str(value or "").split(".")
    return ".".join(reversed(parts)) if len(parts) == 3 else str(value or "")


def since(today: datetime.date, days: int) -> str:
    return (today - datetime.timedelta(days=days)).strftime("%Y.%m.%d")


@dataclass
class CrmRow:
    id: int
    date: str                  # «05.12.2026»
    company: str
    product: str
    quantity: str
    reason: str
    payment: str               # «Н» / «П» / ""
    user: str = ""
    summ: str = ""
    discount: str = ""
    company_id: int = 0        # for the address of its page «Изменить услугу»
    deleted: bool = False      # the CRM doesn't have it any more: made from the journal (ctp_enter.Entry.gone)

    @property
    def burn(self) -> bool:
        return bool(ctp.BURN_PRODUCT.search(self.product))

    def short(self) -> str:
        who = f", внёс {self.user}" if self.user else ""
        return f"{self.date}, {self.company}, {self.product}, {self.quantity} шт{who} (строка №{self.id})"


# --- whose a client is ------------------------------------------------------------------------------

@dataclass
class Guess:
    """What the history says about a client: the company, or why it can't tell."""
    client: str
    company: str | None
    count: int = 0
    total: int = 0
    seen: list[tuple[str, int]] = field(default_factory=list)   # the companies, most rows first

    def why(self) -> str:
        if self.company:
            return f"история CRM: {self.count} из {self.total} строк за полгода"
        if not self.total:
            return f"заказчика «{self.client}» нет в истории CRM за полгода"
        shown = ", ".join(f"{name} — {n}" for name, n in self.seen[:3])
        return f"заказчика «{self.client}» вносили на разные предприятия ({shown})"


def not_a_client_company(company: str, special: Iterable[str] = ()) -> bool:
    """Companies the history never proposes: the settings' special ones (only from the table or the
    operator), redo and reject rows, and archived companies («… ARXIV …»: renamed when the client
    moved to a new one — the history still shows its old rows under the new name)."""
    name = company.strip().casefold()
    return (not name or name in {s.strip().casefold() for s in special}
            or bool(REDO_COMPANY.search(company)) or bool(ARCHIVED.search(company)))


ARCHIVED = re.compile(r"arxiv|archive|архив", re.IGNORECASE)


class History:
    """The plate rows of half a year: on which company each client from the file names was entered."""

    def __init__(self, rows: Iterable[tuple[int, str, str]] = ()):
        """``rows``: (the row's number, reason, company), as typed (decoded)."""
        self.last = 0                                            # the highest number of a row
        self._company: dict[int, str] = {}                       # row → its company
        self._client: dict[int, tuple[str, ...]] = {}            # row → its client
        self._rows: dict[tuple[str, ...], set[int]] = defaultdict(set)       # client → its rows
        self.put(rows)

    def __len__(self) -> int:
        return len(self._client)

    def put(self, rows: Iterable[tuple[int, str, str]], again: Iterable[int] = ()) -> None:
        """Rows as they are in the CRM now: new ones, and those read ``again`` (not among ``rows``: deleted)."""
        for number in again:
            self._forget(number)
        for number, reason, company in rows:
            self._forget(number)
            self.last = max(self.last, number)
            files = [f for f in reason_files(reason) if ctp.ID_TAG.search(f)]
            client = client_words(ctp.client_of_file(files[0])) if files else ()
            if client:
                self._client[number], self._company[number] = client, company
                self._rows[client].add(number)

    def _forget(self, number: int) -> None:
        client = self._client.pop(number, None)
        if client:
            self._rows[client].discard(number)
            del self._company[number]

    def rows_of(self, client: str) -> list[int]:
        return sorted(self._rows.get(client_words(client), ()))

    def company(self, client: str, special: Iterable[str] = ()) -> Guess:
        """``special``: the settings' companies that are never proposed (not_a_client_company)."""
        seen = Counter(self._company[number] for number in self.rows_of(client))
        for company in [c for c in seen if not_a_client_company(c, special)]:
            del seen[company]
        total = sum(seen.values())
        guess = Guess(client, None, total=total, seen=seen.most_common())
        if total >= HISTORY_MIN_ROWS:
            company, count = seen.most_common(1)[0]
            if count >= HISTORY_SHARE * total:
                guess.company, guess.count = company, count
        return guess


# --- the database -----------------------------------------------------------------------------------

def _like(value: str) -> str:
    """A LIKE pattern matching ``value`` anywhere (``!`` escapes)."""
    return "%" + re.sub(r"([!%_])", r"!\1", value) + "%"


ROW_SQL = ("SELECT s.id, s.date, c.name, p.product_name, s.product_capacity, s.reason, s.payment_type, u.name,"
           " s.product_summ, s.discount, s.company"
           " FROM service s LEFT JOIN company c ON c.id = s.company"
           " LEFT JOIN product p ON p.id = s.product_name LEFT JOIN users u ON u.id = s.user_id")


# «+ 0»: by the dates.  By the index of the types, which MySQL chose, it went through half of the table (0.47 s instead
# of 0.15 on a copy with 500 000 rows)
HISTORY_SQL = ("SELECT s.id, s.reason, c.name FROM service s JOIN company c ON c.id = s.company"
               f" WHERE s.product_type + 0 = {PLATES} AND s.date >= %s")


def _row(r) -> CrmRow:
    pay = int(r[6]) if str(r[6]).strip().isdigit() else 0
    return CrmRow(int(r[0]), crm_date(text(r[1])), text(r[2]), text(r[3]), text(r[4]), text(r[5]),
                  PAYMENT.get(pay, ""), text(r[7]), text(r[8]), text(r[9]), int(r[10] or 0))


class ReadFailed(Trouble):
    """The CRM's database could not be read (not set up, no network, no access)."""


class Reader:
    """The CRM's database, read-only.  ``connect`` (tests) returns a DB-API connection.

    One connection serves all the questions of a press and of the next ones: up to 0.9.14 each question (five to seven
    a press) opened its own, and a MySQL server looks the PC's name up for every new connection, which takes seconds
    in a network without such names."""

    def __init__(self, settings, connect: Callable | None = None, clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self._connect = connect or self._mysql
        self._clock = clock
        self._lock = threading.RLock()                           # the history and the companies
        self._history: tuple[datetime.date, History] | None = None       # the day it was read
        self._companies: tuple[float, list[str]] | None = None
        self._talking = threading.Lock()                         # one question at a time on the connection
        self._open = None                                        # the connection …
        self._used = 0.0                                         # … when it last answered …
        self._asked = 0.0                                        # … and when it was needed

    @property
    def where(self) -> str:
        s = self.settings
        return f"{s.reader_host}:{s.reader_port}" if s.reader_port else s.reader_host

    def _mysql(self):
        import pymysql

        from . import secrets

        s = self.settings
        return pymysql.connect(host=s.reader_host, port=int(s.reader_port or 3306), user=s.reader_user,
                               password=secrets.reveal(s.reader_password), database=s.reader_database or "ptd",
                               charset="utf8mb4", connect_timeout=5, read_timeout=30, write_timeout=30,
                               autocommit=True)          # (every question sees the rows as they are now)

    def query(self, sql: str, args: tuple = (), apart: bool = False) -> list[tuple]:
        """The answer to a SELECT.  ``apart``: a long one, on a connection of its own, so that no other waits."""
        if not sql.lstrip().upper().startswith("SELECT"):
            raise ValueError("the CRM's database is only read")
        if not self.settings.reader_host.strip():
            raise ReadFailed("Чтение CRM не настроено: укажите в настройках Switcher адрес базы CRM и пароль reader.")
        self._asked = self._clock()
        try:
            if apart:
                with contextlib.closing(self._connect()) as conn:
                    return self._ask(conn, sql, args)
            with self._talking:
                if self._open is not None and self._clock() - self._used < IDLE_SECONDS:
                    with contextlib.suppress(Exception):         # it was dropped meanwhile: a SELECT may be asked again
                        return self._ask(self._open, sql, args)
                self._hang_up()
                self._open = self._connect()
                try:
                    return self._ask(self._open, sql, args)
                except Exception:
                    self._hang_up()
                    raise
        except Exception as exc:
            raise ReadFailed(self._failure(exc)) from exc

    def _ask(self, conn, sql: str, args: tuple) -> list[tuple]:
        cur = conn.cursor()
        cur.execute(sql, args)
        rows = list(cur.fetchall())
        if conn is self._open:
            self._used = self._clock()
        return rows

    def keep(self) -> None:
        """Now and then, while nothing is asked: the connection stays open for the next press (a new one may take
        seconds), and one that has died is noticed here."""
        with self._talking:
            idle = self._clock() - self._used
            if self._open is None or idle < IDLE_SECONDS / 2:
                return
            if idle < IDLE_SECONDS and self._clock() - self._asked < KEEP_SECONDS:
                with contextlib.suppress(Exception):
                    self._ask(self._open, "SELECT 1", ())
                    return
            self._hang_up()

    def _hang_up(self) -> None:
        conn, self._open = self._open, None
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()

    def _failure(self, exc: Exception) -> str:
        code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
        user = self.settings.reader_user
        if code == 1045:
            return f"База CRM ({self.where}) не пускает пользователя {user}: неверный пароль в настройках Switcher."
        if code == 1130:
            return (f"База CRM ({self.where}) не пускает этот компьютер: владелец должен дать пользователю "
                    f"{user} доступ с этого адреса (только чтение).")
        if code in (1044, 1142, 1143):
            return f"У пользователя {user} нет прав читать базу CRM ({self.where})."
        if code in (2003, 2005, 2013, 2006):
            return f"Нет связи с базой CRM ({self.where}). Проверьте сеть и нажмите ещё раз."
        return f"Не прочитать базу CRM ({self.where}): {exc}"

    # -- what the press needs -----------------------------------------------------------------------

    def check(self) -> str:
        """For the settings' «Проверить»: reads, and says what it read."""
        rows = self.query("SELECT COUNT(*), MAX(s.date) FROM service s WHERE s.product_type = %s", (PLATES,))
        count, last = rows[0] if rows else (0, "")
        return f"Связь есть: строк-пластин {count}, последняя — {crm_date(text(last))}."

    def entered(self, names: list[str], order_id: str, today: datetime.date) -> list[CrmRow]:
        """Plate (and burning) rows of the last ENTERED_DAYS whose «Причина» has one of these PDF names
        (with the number).  Numbers repeat, so the number alone decides nothing: it only narrows."""
        rows = self.query(ROW_SQL + " WHERE s.product_type = %s AND s.date >= %s"
                          " AND s.reason LIKE %s ESCAPE '!' ORDER BY s.id",
                          (PLATES, since(today, ENTERED_DAYS), _like(f"(id_{order_id}_")))
        wanted = [n.casefold() for n in names]
        found = []
        for r in rows:
            row = _row(r)
            reason = row.reason.casefold()
            if any(n in reason for n in wanted):
                found.append(row)
        return found

    def order_rows(self, order_id: str, day: datetime.date, ids: Iterable[int] = ()) -> list[CrmRow]:
        """Every plate (and burning) row with this number since the folder's ``day``: what a folder entered
        before is compared with (ctp_again decides which of them are its own).  Also a row entered by hand with
        the folder's name, «(id_00042)», instead of the PDFs'.  And the rows ``ids`` (those the journal knows),
        whatever became of their text."""
        rows = self.query(ROW_SQL + " WHERE s.product_type = %s AND s.date >= %s"
                          " AND s.reason LIKE %s ESCAPE '!' ORDER BY s.id",
                          (PLATES, since(day, ORDER_DAYS_BEFORE), _like(f"id_{order_id}")))
        more = tuple(set(ids) - {int(r[0]) for r in rows})
        if more:
            rows += self.query(ROW_SQL + f" WHERE s.id IN ({', '.join(['%s'] * len(more))})", more)
        return sorted(map(_row, rows), key=lambda row: row.id)

    def products(self) -> list[ctp.Product]:
        """The plates and burnings the CRM's form offers now (without their prices)."""
        rows = self.query("SELECT p.id, p.product_name FROM product p WHERE p.product_type = %s AND p.status = 1",
                          (PLATES,))
        return [ctp.Product(str(r[0]), " ".join(text(r[1]).split())) for r in rows]

    def row(self, row_id: int) -> CrmRow | None:
        rows = self.query(ROW_SQL + " WHERE s.id = %s", (row_id,))
        return _row(rows[0]) if rows else None

    def get_ready(self, today: datetime.date) -> None:
        """What a press would wait for, read before it: the connection, and the history once a day."""
        self.history(today)
        self.query("SELECT 1")

    def history(self, today: datetime.date) -> History:
        """The plate rows of HISTORY_DAYS (some 30 000), read once a day; ``whose`` keeps up with the changes."""
        with self._lock:
            if self._history is None or self._history[0] != today:
                rows = self.query(HISTORY_SQL, (since(today, HISTORY_DAYS),), apart=True)
                self._history = (today, History((int(n), text(reason), text(company)) for n, reason, company in rows))
            return self._history[1]

    def whose(self, client: str, today: datetime.date) -> Guess:
        """Whose the client is by the history as it is at this moment: the rows added since, and the client's own ones
        read again (an operator may have put the company right in them, a director may have deleted some)."""
        with self._lock:
            history = self.history(today)
            own = history.rows_of(client)
            these = f" OR s.id IN ({', '.join(['%s'] * len(own))})" if own else ""
            rows = self.query(f"{HISTORY_SQL} AND (s.id > %s{these})",
                              (since(today, HISTORY_DAYS), history.last - JUST_ADDED, *own))
            history.put([(int(n), text(reason), text(company)) for n, reason, company in rows], again=own)
            return history.company(client, self.settings.special_companies)

    def payment(self, company: str) -> str | None:
        """Н or П: as in the company's last plate row (None: it has none)."""
        rows = self.query("SELECT s.payment_type FROM service s JOIN company c ON c.id = s.company"
                          " WHERE c.name IN (%s, %s) AND s.product_type = %s"
                          " ORDER BY s.id DESC LIMIT 1", (encoded(company), company.strip(), PLATES))
        if not rows:
            return None
        code = int(rows[0][0]) if str(rows[0][0]).strip().isdigit() else 0
        return PAYMENT.get(code)

    def companies(self) -> list[str]:
        """Every company's name, as typed (for «Чей это заказ?»)."""
        with self._lock:
            cached = self._companies
            if cached and self._clock() - cached[0] < CACHE_SECONDS:
                return cached[1]
            names = sorted({text(r[0]).strip() for r in self.query("SELECT c.name FROM company c")} - {""},
                           key=str.casefold)
            self._companies = (self._clock(), names)
            return names

    def user_type(self, login: str) -> str | None:
        """The CRM's type of a login (``users.type``: director, accountant, menezher, operator…)."""
        rows = self.query("SELECT u.type FROM users u WHERE u.login IN (%s, %s)", (encoded(login), login.strip()))
        return text(rows[0][0]).strip() if rows else None

    def company_exists(self, company: str) -> bool:
        return bool(self.query("SELECT c.id FROM company c WHERE c.name IN (%s, %s)",
                               (encoded(company), company.strip())))

    def last_id(self) -> int:
        rows = self.query("SELECT MAX(s.id) FROM service s")
        return int(rows[0][0] or 0) if rows else 0

    def rows_after(self, row_id: int, company: str) -> list[CrmRow]:
        """Plate rows added after ``row_id`` for this company (did a POST that got no answer land?)."""
        return [_row(r) for r in self.query(ROW_SQL + " WHERE s.id > %s AND s.product_type = %s"
                                            " AND c.name IN (%s, %s) ORDER BY s.id",
                                            (row_id, PLATES, encoded(company), company.strip()))]


def encoded(value: str) -> str:
    """A name as the CRM stores it (its ``check_value``: trimmed, HTML special characters, «\\»)."""
    return html.escape(value.strip(), quote=True).replace("&#x27;", "&#039;").replace("\\", "&#92;")
