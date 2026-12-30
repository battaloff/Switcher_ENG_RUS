"""«Внести в CRM»: reading the CRM's database (switcher/ctp_reader.py) and what Shift+F9 makes of it.

The CRM's tables are rebuilt in SQLite with the columns the reader uses; the queries are the same.
Every name is made up.
"""

import datetime
import sqlite3

import pytest
from test_ctp import DAY, DAY_PATH, disk_with, settings

from switcher import ctp_reader, ctp_run
from switcher.ctp import Refusal
from switcher.ctp_reader import History, Reader, ReadFailed, client_words, reason_files

CRLF = "\r\n +\r\n"     # what the CRM keeps between two names (a browser sends a text box with CRLF)


class FakeCrm:
    """The CRM's tables in SQLite; ``connect`` hands out connections that take MySQL's ``%s``."""

    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE company (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE product (id INTEGER PRIMARY KEY, product_name TEXT, product_type TEXT DEFAULT '1',
                status INT DEFAULT 1);
            CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE service (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INT, company INT, product_type TEXT,
                product_name TEXT, product_capacity TEXT, discount TEXT, reason TEXT, payment_type INT,
                product_summ TEXT, date TEXT, active INT);
        """)
        self.db.executemany("INSERT INTO product (id, product_name) VALUES (?, ?)",
                            [(1, "1030 x 790 - 0.30-/10.08.2026"), (2, "обжиг офсет. форм А1")])
        self.db.executemany("INSERT INTO users VALUES (?, ?)", [(1, "Operator One")])
        self.queries = []
        self.fail = None
        self.connections = 0

    def company(self, name: str) -> int:
        row = self.db.execute("SELECT id FROM company WHERE name = ?", (name,)).fetchone()
        if row:
            return row[0]
        return self.db.execute("INSERT INTO company (name) VALUES (?)", (name,)).lastrowid

    def add(self, company, reason, date="2026.12.01", product=1, quantity=4, pay=2, active=1, kind="1"):
        """A row as the CRM stores it: names HTML-encoded, CRLF between the files."""
        self.db.execute("INSERT INTO service (user_id, company, product_type, product_name, product_capacity,"
                        " discount, reason, payment_type, product_summ, date, active) VALUES (1,?,?,?,?,?,?,?,?,?,?)",
                        (self.company(ctp_reader.encoded(company)), kind, str(product), str(quantity), "10",
                         ctp_reader.encoded(reason), pay, "100.000", date, active))

    def connect(self):
        if self.fail:
            raise self.fail
        self.connections += 1
        crm = self

        class Cursor:
            def execute(self, sql, args=()):
                if crm.fail:                       # (a connection that was open is as dead)
                    raise crm.fail
                crm.queries.append(sql)
                self.cur = crm.db.execute(sql.replace("%s", "?"), args)

            def fetchall(self):
                return self.cur.fetchall()

        class Connection:
            def cursor(self):
                return Cursor()

            def close(self):
                pass

        return Connection()


def reader_for(crm: FakeCrm, clock=None, **kw) -> Reader:
    s = settings(reader_host="crm.local", **kw)
    return Reader(s, connect=crm.connect, **({"clock": clock} if clock else {}))


# --- names ----------------------------------------------------------------------------------------------

def test_the_files_of_a_reason():
    assert reason_files("a (id_00001_01).pdf" + CRLF + "b (id_00001_02).PDF") == ["a (id_00001_01).pdf",
                                                                                   "b (id_00001_02).PDF"]
    assert reason_files("a.pdf\n +\nb.pdf") == ["a.pdf", "b.pdf"]
    assert reason_files("пластина 745") == []


def test_a_client_is_all_its_words_in_one_spelling():
    assert client_words("ACME print") == ("acme",)                 # print, group, ctp… are not the client
    assert client_words("Nova tara1") == ("nova", "tara")          # a digit stuck to a word
    assert client_words("Xalva Qand") == client_words("halva kand")   # x≈h, q≈k
    assert client_words("Acme PANCH + обжиг") == ("acme",)
    assert client_words("Acme Group") != client_words("Acme Nova")


def test_whose_order_suggests_and_finds_companies():
    companies = ["ACME LLC", "Akme Pack", "BETA ONE", "РАССВЕТ ПРИНТ", "Acme Nova ARXIV", "Zeta"]
    assert ctp_reader.similar("acme panch", companies, first=["BETA ONE"]) == ["BETA ONE", "ACME LLC"]
    assert ctp_reader.similar("rassvetprint", companies) == ["РАССВЕТ ПРИНТ"]      # one word begins the other
    assert ctp_reader.similar("", companies) == []
    assert ctp_reader.find(companies, "rassvet") == ["РАССВЕТ ПРИНТ"]             # as spelled in Latin
    assert ctp_reader.find(companies, "acme") == ["ACME LLC", "Acme Nova ARXIV"]
    assert ctp_reader.find(companies, "llc") == ["ACME LLC"]
    assert ctp_reader.find(companies, " ") == companies


def test_the_products_the_form_offers_now():
    crm = FakeCrm()
    crm.db.executemany("INSERT INTO product VALUES (?, ?, ?, ?)", [
        (3, "745 x 605 - 0.30-/10.08.2026", "1", 0), (4, "Film", "2", 1), (5, "O&#039;ZBEK  745 x 605", "1", 1)])
    assert [(p.id, p.name) for p in reader_for(crm).products()] == [
        ("1", "1030 x 790 - 0.30-/10.08.2026"), ("2", "обжиг офсет. форм А1"), ("5", "O'ZBEK 745 x 605")]


def test_the_type_of_a_crm_login():
    crm = FakeCrm()
    crm.db.executescript("ALTER TABLE users ADD COLUMN login TEXT; ALTER TABLE users ADD COLUMN type TEXT;")
    crm.db.execute("INSERT INTO users VALUES (2, 'Op Two', 'op2', 'menezher')")
    r = reader_for(crm)
    assert r.user_type("op2") == "menezher" and r.user_type("nobody") is None


# --- whose a client is ----------------------------------------------------------------------------------

def file(client, n=1, order="00001"):
    return f"745-605_4_{client}_job (id_{order}_{n:02d}).pdf"


def numbered(rows):
    return [(n, reason, company) for n, (reason, company) in enumerate(rows, start=1)]


def test_the_history_names_the_usual_company():
    rows = [(file("acme"), "ACME LLC")] * 9 + [(file("acme"), "OTHER")]
    rows += [(file("beta"), "BETA ONE")] * 3 + [(file("beta"), "BETA TWO")] * 2
    rows += [("745-605_4_gamma_job.pdf", "GAMMA")]                 # no number: not counted
    h = History(numbered(rows))
    acme = h.company("Acme")
    assert (acme.company, acme.count, acme.total) == ("ACME LLC", 9, 10)
    assert "9 из 10" in acme.why()
    beta = h.company("beta")
    assert beta.company is None and "разные предприятия (BETA ONE — 3, BETA TWO — 2)" in beta.why()
    assert h.company("gamma").company is None and "нет в истории" in h.company("gamma").why()
    assert h.company("acme nova").company is None                 # all the words, not the first one
    assert len(h) == 15 and h.last == 16 and h.rows_of("beta") == [11, 12, 13, 14, 15]


def test_special_redo_and_archived_companies_are_never_proposed():
    rows = numbered([(file("acme"), "REDO DESK")] * 5 + [(file("acme"), "ACME LLC")])
    assert History(rows).company("acme", special=["redo desk"]).company == "ACME LLC"
    rows = numbered([(file("acme"), "Perevivod desk")] * 5 + [(file("acme"), "brak otdel")] * 5)
    assert History(rows).company("acme").company is None
    rows = numbered([(file("acme"), "00 ARXIV ACME")] * 5 + [(file("acme"), "ACME NEW")] * 2)
    assert History(rows).company("acme").company == "ACME NEW"


def test_the_history_keeps_up_with_changed_and_deleted_rows():
    h = History(numbered([(file("acme"), "ACME LLC")] * 3 + [(file("beta"), "BETA ONE")]))
    # read again: the first now says another company, the second has another client's files, the third is no more
    h.put([(1, file("acme"), "ACME NEW"), (2, file("beta"), "ACME LLC"), (5, file("acme"), "ACME NEW")], again=[1, 2, 3])
    assert h.company("acme").seen == [("ACME NEW", 2)] and h.rows_of("acme") == [1, 5] and h.last == 5
    assert dict(h.company("beta").seen) == {"BETA ONE": 1, "ACME LLC": 1} and len(h) == 4


# --- the database -----------------------------------------------------------------------------------------

def test_already_entered_is_found_by_a_pdf_name_not_by_the_number():
    crm = FakeCrm()
    mine = "745-605_4_acme_o'zbek & co (id_00042_01).pdf"          # the CRM keeps &#039; and &amp;
    crm.add("ACME LLC", mine + CRLF + "745-605_4_acme_two (id_00042_02).pdf", date="2026.11.20")
    crm.add("OTHER", "510-400_4_beta_job (id_00042_01).pdf")      # the same number, another order
    crm.add("ACME LLC", mine, date="2026.09.01")                   # older than 60 days
    found = reader_for(crm).entered([mine], "00042", DAY)
    assert [(r.company, r.date, r.quantity, r.user, r.payment) for r in found] == [
        ("ACME LLC", "20.11.2026", "4", "Operator One", "П")]
    assert found[0].reason.startswith(mine) and not found[0].burn
    assert reader_for(crm).entered(["745-605_4_acme_three (id_00042_03).pdf"], "00042", DAY) == []


def test_a_row_entered_with_a_payment_is_entered():
    # the CRM sets active to 0 when «Отданная сумма» was typed (the payment waits for the director) and never
    # looks at it: such a row counts like any other.  It was taken for a deleted one, and F9 could enter the
    # order a second time
    crm = FakeCrm()
    crm.add("ACME LLC", file("acme", order="00042"), date="2026.12.05", pay=1, active=0)
    r = reader_for(crm)
    assert [row.id for row in r.entered([file("acme", order="00042")], "00042", DAY)] == [1]
    assert [row.id for row in r.order_rows("00042", DAY)] == [1] and not r.order_rows("00042", DAY)[0].deleted
    assert r.payment("ACME LLC") == "Н" and r.whose("acme", DAY).company == "ACME LLC"
    assert [row.id for row in r.rows_after(0, "ACME LLC")] == [1] and "строк-пластин 1" in r.check()


def test_every_row_of_a_number():
    crm = FakeCrm()
    crm.add("ACME LLC", file("acme", order="00042"), date="2026.12.01")            # before the folder's day − 3
    crm.add("ACME LLC", file("acme", order="00042"), date="2026.12.02")
    crm.add("BETA ONE", file("beta", order="00042"), date="2026.12.05", quantity=6)
    crm.add("ACME LLC", "ACME (id_00042) 4 pl", date="2026.12.07")                  # the folder's name, by hand
    crm.add("ACME LLC", file("acme", order="00043"), date="2026.12.05")
    crm.add("ACME LLC", file("acme", order="00042"), date="2026.12.05", kind="3")   # not plates
    rows = reader_for(crm).order_rows("00042", DAY)
    assert [(r.id, r.company, r.company_id) for r in rows] == [(2, "ACME LLC", 1), (3, "BETA ONE", 2),
                                                               (4, "ACME LLC", 1)]
    assert [r.id for r in reader_for(crm).order_rows("00042", DAY, [1, 3, 99])] == [1, 2, 3, 4]
    assert reader_for(crm).row(3).quantity == "6" and reader_for(crm).row(99) is None


def test_the_payment_is_as_in_the_last_plate_row():
    crm = FakeCrm()
    crm.add("O'ZBEK PRINT", file("x"), pay=2)
    crm.add("O'ZBEK PRINT", file("x"), pay=1)
    crm.add("O'ZBEK PRINT", file("x"), pay=2, kind="3")             # not plates
    r = reader_for(crm)
    assert r.payment("O'ZBEK PRINT") == "Н"
    assert r.payment("NOBODY") is None
    assert r.company_exists("O'ZBEK PRINT") and not r.company_exists("NOBODY")
    assert "O'ZBEK PRINT" in r.companies()


def test_the_history_is_read_once_a_day_and_yet_is_never_old():
    crm = FakeCrm()
    for _ in range(3):
        crm.add("ACME LLC", file("acme"))
    for _ in range(100):
        crm.add("BETA ONE", file("beta"))
    r = reader_for(crm)
    assert r.whose("acme", DAY).company == "ACME LLC"
    whole = [q for q in crm.queries if "c.name FROM service" in q and "s.id" not in q.split("WHERE")[1]]
    assert len(whole) == 1
    crm.add("OTHER", file("acme"))                                                  # entered meanwhile …
    crm.db.execute("UPDATE service SET company = ? WHERE id = 1", (crm.company("OTHER"),))      # … put right …
    crm.db.execute("DELETE FROM service WHERE id = 2")                                          # … deleted
    guess = r.whose("acme", DAY)
    assert dict(guess.seen) == {"OTHER": 2, "ACME LLC": 1} and guess.company is None
    crm.add("GAMMA", file("gamma"))
    assert r.whose("gamma", DAY).company == "GAMMA"
    assert len([q for q in crm.queries if "c.name FROM service" in q and "s.id" not in q.split("WHERE")[1]]) == 1
    r.whose("acme", DAY + datetime.timedelta(1))                                    # another day: the whole of it again
    assert len([q for q in crm.queries if "c.name FROM service" in q and "s.id" not in q.split("WHERE")[1]]) == 2


def test_the_settings_companies_are_left_out_of_the_history_at_once():
    crm = FakeCrm()
    crm.add("REDO DESK", file("acme"))
    r = reader_for(crm)
    assert r.whose("acme", DAY).company == "REDO DESK"
    r.settings.special_companies = ["REDO DESK"]
    assert r.whose("acme", DAY).company is None


def test_one_connection_serves_every_question():
    # each of the five to seven questions of a press opened its own up to 0.9.14
    crm, now = FakeCrm(), [0.0]
    crm.add("ACME LLC", file("acme", order="00042"))
    r = reader_for(crm, clock=lambda: now[0])
    r.get_ready(DAY)
    ready = crm.connections
    r.whose("acme", DAY), r.payment("ACME LLC"), r.last_id(), r.company_exists("ACME LLC"), r.companies()
    assert ready == 2 and crm.connections == 2                    # the long one was read on one of its own
    now[0] = ctp_reader.IDLE_SECONDS + 1                          # the PC slept: that one may be dead
    assert r.last_id() == 1 and crm.connections == 3


def test_the_connection_is_kept_between_the_presses_but_not_for_ever():
    crm, now = FakeCrm(), [1000.0]
    r = reader_for(crm, clock=lambda: now[0])
    r.keep()                                                      # nothing has been asked yet: it opens none
    assert crm.connections == 0
    r.last_id()

    def goes_by(seconds, step=20):                                # (ctp_ui.CrmKeys.keep_ready looks every 20 seconds)
        for _ in range(seconds // step):
            now[0] += step
            r.keep()

    goes_by(ctp_reader.KEEP_SECONDS - 60)
    pinged = crm.queries.count("SELECT 1")
    assert r.last_id() == 0 and crm.connections == 1 and 40 <= pinged <= 60       # one a minute
    goes_by(ctp_reader.KEEP_SECONDS + 200)
    assert r._open is None                                        # nobody has needed it for an hour
    asked = len(crm.queries)
    goes_by(3600)
    assert len(crm.queries) == asked and crm.connections == 1
    assert r.last_id() == 0 and crm.connections == 2
    crm.fail = OSError(2013, "Lost connection")
    goes_by(200)                                                  # it has died: noticed before the next press
    crm.fail = None
    assert r._open is None and r.last_id() == 0


def test_a_connection_that_was_dropped_is_opened_again():
    crm = FakeCrm()
    crm.add("ACME LLC", file("acme"))
    r = reader_for(crm)
    assert r.last_id() == 1

    def dead():
        raise ConnectionResetError("the server restarted")

    r._open.cursor = dead
    assert r.last_id() == 1 and crm.connections == 2              # a question may be asked twice: it changes nothing
    crm.fail = OSError(2003, "Can't connect")
    with pytest.raises(ReadFailed, match="Нет связи с базой CRM"):
        r.last_id()
    crm.fail = None
    assert r.last_id() == 1 and crm.connections == 3


def test_the_reader_only_reads():
    with pytest.raises(ValueError):
        reader_for(FakeCrm()).query("DELETE FROM service")


@pytest.mark.parametrize("error, says", [
    ((1045, "Access denied"), "неверный пароль"),
    ((1130, "Host is not allowed"), "доступ с этого адреса"),
    ((2003, "Can't connect"), r"Нет связи с базой CRM \(crm\.local:3306\)"),
])
def test_a_failure_says_what_to_do(error, says):
    crm = FakeCrm()
    crm.fail = OSError(*error)
    with pytest.raises(ReadFailed, match=says):
        reader_for(crm).check()


def test_without_an_address_nothing_is_read():
    with pytest.raises(ReadFailed, match="не настроено"):
        Reader(settings()).check()


# --- Shift+F9 with the CRM ------------------------------------------------------------------------------

FOLDER = "ACME   (id_00042)     8 pl"
PDFS = ["1030-790_4_acme panch_box one (id_00042_01).pdf", "1030-790_4_acme panch_box two (id_00042_02).pdf"]


def preview(crm, folder=FOLDER, pdfs=PDFS, **kw):
    disk = disk_with(folder, pdfs)
    return ctp_run.preview(f"{DAY_PATH}\\{folder}", reader_for(crm, **kw).settings, disk, today=DAY,
                           reader=reader_for(crm, **kw))


def test_a_folder_in_the_crm_is_refused():
    crm = FakeCrm()
    crm.add("ACME LLC", CRLF.join(PDFS), date="2026.12.05", quantity=8)
    with pytest.raises(Refusal, match=r"(?s)Уже в CRM.*05\.12\.2026, ACME LLC, 1030 x 790 - 0\.30-/10\.08\.2026, 8 шт, "
                                      r"внёс Operator One"):
        preview(crm)


def test_only_the_missing_row_is_left():
    crm = FakeCrm()
    crm.add("ACME LLC", CRLF.join(PDFS), date="2026.12.05", quantity=8)
    folder = "ACME + обжиг   (id_00042)     8 pl"
    plan = preview(crm, folder, burn_classes={"1030-790": "А1"})
    assert [(r.what, bool(r.entered)) for r in plan.rows] == [("пластины", True), ("обжиг", False)]
    assert "уже в CRM (05.12.2026, ACME LLC" in ctp_run.describe(plan)
    crm.add("ACME LLC", CRLF.join(PDFS), date="2026.12.05", quantity=8, product=2)
    with pytest.raises(Refusal, match="Уже в CRM"):
        preview(crm, folder, burn_classes={"1030-790": "А1"})


def test_the_company_and_payment_come_from_the_history():
    crm = FakeCrm()
    for _ in range(4):
        crm.add("ACME LLC", "1030-790_4_acme panch_old (id_00007_01).pdf", pay=1)
    plan = preview(crm)
    assert (plan.company, plan.payment) == ("ACME LLC", "Н")
    text = ctp_run.describe(plan)
    assert "предприятие: ACME LLC (история CRM: 4 из 4 строк за полгода)" in text
    assert "Н/П: Н" in text and "Чей это заказ" not in text


def test_a_new_client_is_asked_about():
    plan = preview(FakeCrm())
    assert plan.company is None
    assert "заказчика «acme panch» нет в истории CRM за полгода → F9 спросит «Чей это заказ?»" in ctp_run.describe(plan)


def test_a_company_from_the_table_must_be_in_the_crm():
    crm = FakeCrm()
    with pytest.raises(Refusal, match="в CRM такого предприятия нет"):
        preview(crm, clients={"acme panch": "ACME LLC"})
    crm.company("ACME LLC")
    plan = preview(crm, clients={"acme panch": "ACME LLC"})
    assert plan.company == "ACME LLC" and plan.payment is None
    assert "у «ACME LLC» ещё нет строк-пластин в CRM → F9 спросит" in ctp_run.describe(plan)


def test_shift_f9_still_shows_the_folder_without_the_crm():
    crm = FakeCrm()
    crm.fail = OSError(2003, "Can't connect")
    plan = preview(crm)
    assert "чтение CRM не удалось: Нет связи с базой CRM" in ctp_run.describe(plan)


def test_a_folder_without_a_number_is_not_looked_for():
    crm = FakeCrm()
    crm.add("ACME LLC", "1030-790_4_acme panch_box one (id_00042_01).pdf")
    plan = preview(crm, "ACME     4 pl", ["1030-790_4_acme panch_box one.pdf"])
    assert not any("LIKE" in q for q in crm.queries)
    assert plan.company == "ACME LLC"


def test_dates_in_the_crm():
    assert ctp_reader.crm_date("2026.12.05") == "05.12.2026"
    assert ctp_reader.since(datetime.date(2026, 12, 5), 60) == "2026.10.06"
