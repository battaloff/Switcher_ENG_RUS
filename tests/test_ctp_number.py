"""«Внести в CRM»: the order number, as F7 gives it (switcher/ctp_number.py).  Every name is made up."""

import contextlib
import datetime
import os
import threading
import time

import pytest
from test_ctp import DAY, DAY_PATH, ROOT, FakeDisk

from switcher import ctp, ctp_number
from switcher.ctp import Refusal
from switcher.ctp_number import give_number, month_of, open_counter


@pytest.fixture(autouse=True)
def _no_days_read():
    ctp_number._days_read.clear()


class FakeFiles:
    """Renames in a FakeDisk's tree; ``fail`` — names Windows refuses to rename (an open file)."""

    def __init__(self, disk: FakeDisk, fail=()):
        self.disk, self.fail, self.done = disk, set(fail), []

    def _parent(self, path):
        parent, name = ctp.split(path)
        return self.disk._node(parent), name

    def rename(self, old, new):
        node, name = self._parent(old)
        if name in self.fail:
            raise PermissionError(32, "busy")
        new_node, new_name = self._parent(new)
        new_node[new_name] = node.pop(name)
        self.done.append((name, new_name))

    def exists(self, path):
        try:
            node, name = self._parent(path)
        except (KeyError, NotADirectoryError):
            return False
        return name in node

    def is_dir(self, path):
        try:
            node, name = self._parent(path)
        except (KeyError, NotADirectoryError):
            return False
        return isinstance(node.get(name), dict)


class FakeCounter:
    def __init__(self, value):
        self.value, self.written = value, []

    @contextlib.contextmanager
    def __call__(self):
        yield self

    def read(self):
        return self.value

    def write(self, number):
        self.written.append(number)
        self.value = number


def share(day_orders: dict, november: dict | None = None) -> FakeDisk:
    months = {"ДЕКАБРЬ": {"5.12.26": day_orders}}
    if november is not None:
        months["НОЯБРЬ"] = november
    return FakeDisk({"2026": months})


def order_on(disk, folder):
    return ctp.read_order(f"{DAY_PATH}\\{folder}", [ROOT], disk, today=DAY)


PDFS = {"745-605_4_acme_b.pdf": None, "745-605_4_acme_A.pdf": None}


def test_a_folder_gets_the_counters_number_then_its_pdfs():
    disk = share({"ACME     8 pl": {"PDF": dict(PDFS)}})
    files, counter, told = FakeFiles(disk), FakeCounter(63215), []
    order = order_on(disk, "ACME     8 pl")
    number = give_number(order, counter, disk, files, renamed=lambda a, b: told.append(("renamed", b)),
                         changed=lambda f: told.append(("changed", f)))
    assert number == "63215" and counter.written == [63216]
    folder = "ACME   (id_63215)     8 pl"
    assert sorted(disk.tree["2026"]["ДЕКАБРЬ"]["5.12.26"][folder]["PDF"]) == [
        "745-605_4_acme_A (id_63215_01).pdf", "745-605_4_acme_b (id_63215_02).pdf"]   # F7's order: by upper case
    assert files.done[0] == ("ACME     8 pl", folder)          # the folder first
    assert order.path == f"{DAY_PATH}\\{folder}" and order.order_id == "63215"
    assert ctp.reason(order).startswith("745-605_4_acme_A (id_63215_01).pdf\n +\n")
    assert told == [("renamed", f"{DAY_PATH}\\{folder}"), ("changed", f"{DAY_PATH}\\{folder}\\PDF")]
    assert ctp_number.clipboard_text(order) == ("745-605_4_acme_A (id_63215_01).pdf\r\n       +       "
                                                "745-605_4_acme_b (id_63215_02).pdf")


def test_a_counter_behind_the_folders_is_refused():
    november = {"30.11.26": {"ГОТОВ": {"НА МАШИНАХ": {"OLD   (id_63300)     4 pl": {}}}}}
    disk = share({"ACME     8 pl": {"PDF": dict(PDFS)}}, november)
    files, counter = FakeFiles(disk), FakeCounter(63215)
    with pytest.raises(Refusal, match=r"сбился: в счётчике 63215.*уже есть 63300 \(«OLD   \(id_63300\)     4 pl»\)"):
        give_number(order_on(disk, "ACME     8 pl"), counter, disk, files)
    assert files.done == [] and counter.written == []


def test_the_highest_number_is_looked_for_in_every_group_of_two_months():
    disk = share({"A   (id_00100)     1 pl": {}, "ГОТОВ": {"B   (id_00300)     1 pl": {},
                                                          "НА МАШИНАХ": {"C   (id_00400)     1 pl": {}}},
                  "НЕ ГОТОВ": {"D   (id_00250)     1 pl": {}}},
                 {"30.11.26": {"E   (id_00290)     1 pl": {}}})
    loc = ctp.locate(f"{DAY_PATH}\\X     1 pl", [ROOT])
    assert ctp_number.highest_id(loc, disk, DAY) == (400, "C   (id_00400)     1 pl")   # ГОТОВ\НА МАШИНАХ
    disk.tree["2026"]["CЕНТЯБРЬ"] = {"1.9.26": {"F   (id_99000)     1 pl": {}}}   # not the month before
    assert ctp_number.highest_id(loc, disk, DAY)[0] == 400


class Slow(FakeDisk):
    """Every list takes a moment, as on a share; ``seen`` — the lists that were asked for."""

    def __init__(self, tree):
        super().__init__(tree)
        self.seen, self.now, self.most, self.lock = [], 0, 0, threading.Lock()

    def list(self, path):
        with self.lock:
            self.seen.append(path)
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(.002)
        try:
            return super().list(path)
        finally:
            with self.lock:
                self.now -= 1


def test_only_the_last_days_are_read_at_every_press():
    # up to 0.9.14 every press read all the days of the month again: on the 30th a hundred lists, one by one
    december = {f"{n}.12.26": {f"A   (id_{n:05d})     1 pl": {}, "ГОТОВ": {}} for n in range(1, 31)}
    disk = Slow({"2026": {"ДЕКАБРЬ": december, "НОЯБРЬ": {f"{n}.11.26": {} for n in range(1, 31)}}})
    today, now = datetime.date(2026, 12, 30), [0.0]
    loc = ctp.locate(f"{ROOT}\\2026\\ДЕКАБРЬ\\30.12.26\\X     1 pl", [ROOT])

    def highest():
        disk.seen.clear()
        return ctp_number.highest_id(loc, disk, today, clock=lambda: now[0])[0]

    assert highest() == 30 and len(disk.seen) > 80 and 1 < disk.most <= ctp_number.LISTS_AT_ONCE
    december["29.12.26"]["ГОТОВ"]["B   (id_00077)     1 pl"] = {}                    # yesterday's, and today's: fresh
    december["2.12.26"]["ГОТОВ"]["B   (id_00088)     1 pl"] = {}                     # a day gone by: in a while
    assert highest() == 77 and len(disk.seen) == 7                                    # 3 for the months, 2 days × 2
    now[0] = ctp_number.DAY_KEPT_SECONDS + 1
    assert highest() == 88
    old = ctp.locate(f"{ROOT}\\2026\\ДЕКАБРЬ\\2.12.26\\X     1 pl", [ROOT])      # the order's own day is always read
    december["2.12.26"]["ГОТОВ"]["B   (id_00099)     1 pl"] = {}
    assert ctp_number.highest_id(old, disk, today, clock=lambda: now[0])[0] == 99


def test_a_day_that_cannot_be_read_stops_everybody():
    disk = share({"ACME     8 pl": {"PDF": dict(PDFS)}}, {"30.11.26": {}, "29.11.26": {}})
    loc, real = ctp.locate(f"{DAY_PATH}\\X     1 pl", [ROOT]), disk.list

    def unreadable(path):
        if path.endswith("29.11.26"):
            raise PermissionError(13, "no access")
        return real(path)

    disk.list = unreadable
    with pytest.raises(Refusal, match="Не прочитать папки месяца") as refused:
        ctp_number.highest_id(loc, disk, DAY)
    assert refused.value.everyone


def test_a_folder_windows_wont_rename_spends_no_number():
    disk = share({"ACME     8 pl": {"PDF": dict(PDFS)}})
    files, counter = FakeFiles(disk, fail={"ACME     8 pl"}), FakeCounter(63215)
    with pytest.raises(Refusal, match="Номер не потрачен"):
        give_number(order_on(disk, "ACME     8 pl"), counter, disk, files, sleep=lambda seconds: None)
    assert counter.written == [] and "ACME     8 pl" in disk.tree["2026"]["ДЕКАБРЬ"]["5.12.26"]


def test_a_name_busy_for_a_moment_is_waited_for():
    # an antivirus or a preview has the file open: «закройте файлы и нажмите ещё раз» was the answer up to 0.9.14
    disk = share({"ACME     8 pl": {"PDF": dict(PDFS)}})
    files, counter, waited = FakeFiles(disk, fail={"ACME     8 pl", "745-605_4_acme_b.pdf"}), FakeCounter(63215), []

    def sleep(seconds):
        waited.append(seconds)
        if waited in ([.1, .2], [.1, .2, .1]):                     # the folder is let go of, then the PDF
            files.fail.discard("ACME     8 pl" if len(waited) == 2 else "745-605_4_acme_b.pdf")

    assert give_number(order_on(disk, "ACME     8 pl"), counter, disk, files, sleep=sleep) == "63215"
    assert waited == [.1, .2, .1] and counter.written == [63216]
    names = disk.tree["2026"]["ДЕКАБРЬ"]["5.12.26"]["ACME   (id_63215)     8 pl"]["PDF"]
    assert sorted(names) == ["745-605_4_acme_A (id_63215_01).pdf", "745-605_4_acme_b (id_63215_02).pdf"]


def test_a_pdf_left_without_a_number_gets_it_on_the_next_press():
    pdfs = {"745-605_4_acme_a.pdf": None, "745-605_4_acme_b.pdf": None, "745-605_4_acme_c.pdf": None}
    disk = share({"ACME     12 pl": {"PDF": pdfs}})
    files, counter = FakeFiles(disk, fail={"745-605_4_acme_b.pdf"}), FakeCounter(63215)
    with pytest.raises(Refusal, match="id_63215 присвоен, но не все PDF помечены: «745-605_4_acme_b.pdf»"):
        give_number(order_on(disk, "ACME     12 pl"), counter, disk, files, sleep=lambda seconds: None)
    assert counter.written == [63216]                              # the number is spent
    folder = "ACME   (id_63215)     12 pl"
    names = disk.tree["2026"]["ДЕКАБРЬ"]["5.12.26"][folder]["PDF"]
    assert sorted(names) == ["745-605_4_acme_a (id_63215_01).pdf", "745-605_4_acme_b.pdf",
                             "745-605_4_acme_c (id_63215_02).pdf"]  # no gap, as F7 does it
    files.fail.clear()
    order = order_on(disk, folder)
    assert give_number(order, lambda: pytest.fail("the counter is not needed"), disk, files) == "63215"
    assert "745-605_4_acme_b (id_63215_03).pdf" in names
    assert [p.name for p in order.pdfs][-1] == "745-605_4_acme_b (id_63215_03).pdf"


def test_a_name_too_long_for_windows_is_refused_before_anything():
    long_pdf = "745-605_4_acme_" + "x" * 235 + ".pdf"
    disk = share({"ACME     4 pl": {"PDF": {long_pdf: None}}})
    files, counter = FakeFiles(disk), FakeCounter(63215)
    with pytest.raises(Refusal, match="длиннее 255"):
        give_number(order_on(disk, "ACME     4 pl"), counter, disk, files)
    assert files.done == [] and counter.written == []


@pytest.mark.parametrize("name, month", [("ДЕКАБРЬ", 12), ("CЕНТЯБРЬ", 9), ("май", 5), ("12 Ноябрь", 11),
                                         ("2026", None), ("ГОТОВ", None)])
def test_months(name, month):
    assert month_of(name) == month


# --- the counter file (real files) ------------------------------------------------------------------------

def test_the_counter_is_read_and_written_in_place(tmp_path):
    path = tmp_path / "counter.txt"
    path.write_bytes(b"\xef\xbb\xbf 63215\r\n")
    with open_counter(str(path)) as c:
        assert c.read() == 63215
        c.write(63216)
    assert path.read_bytes() == b"63216"                           # as F7 writes it: the bare number


@pytest.mark.parametrize("content, says", [(b"", "пустой"), (b"abc", "не номер"), (b"0", "не номер"),
                                           (b"100000", "номера кончаются")])
def test_a_counter_is_never_made_up(tmp_path, content, says):
    path = tmp_path / "counter.txt"
    path.write_bytes(content)
    with pytest.raises(Refusal, match=says), open_counter(str(path)) as c:
        c.read()


def test_a_missing_counter_is_not_created(tmp_path):
    path = tmp_path / "counter.txt"
    with pytest.raises(Refusal, match="файла .* нет"), open_counter(str(path)):
        pass
    assert not path.exists()
    with pytest.raises(Refusal, match="Не задан файл счётчика"), open_counter("  "):
        pass


def test_a_counter_another_pc_holds_is_waited_for_then_refused(tmp_path):
    path = tmp_path / "counter.txt"
    path.write_bytes(b"7")
    pauses = []
    with open_counter(str(path)) as first:
        with pytest.raises(Refusal, match="занят"), open_counter(str(path), sleep=pauses.append):
            pass
        first.write(8)
    assert pauses == [ctp_number.RETRY_PAUSE] * (ctp_number.RETRIES - 1)
    with open_counter(str(path)) as again:
        assert again.read() == 8
    assert os.path.getsize(path) == 1
