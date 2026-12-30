"""«Подсчёт пластин» (F8): what is counted, which folders are signed, and the press (switcher/ctp_plates.py, ctp_ui.py).

The rules are those of the shop's AutoHotkey script; the port was run beside it on 3000 random folders and answered the
same (but where it goes another way on purpose, see ctp_plates.py).  Every name here is made up.
"""

import threading
import types

import pytest
from test_ctp import DAY_PATH, ROOT, FakeDisk, disk_with

from switcher import rustyfiles
from switcher.ctp import Refusal, read_order
from switcher.ctp_plates import look, sign, signed

PDFS = ["745-605_4+k_acme_box.pdf", "745-605_4_acme_lid.pdf"]


def seen(folder, pdfs=PDFS, group=None, **kw):
    path = "\\".join([DAY_PATH, *(group or ()), folder])
    return look(path, [ROOT], disk_with(folder, pdfs, group=group, **kw), lambda path: True)


@pytest.mark.parametrize("name, new", [
    ("ACME", "ACME     9 pl"), ("ACME     4 pl", "ACME     9 pl"), ("ACME 4pl", "ACME     9 pl"),
    ("ACME   13 PL", "ACME     9 pl"), ("ACME     4 зд", "ACME     9 pl"), ("ACME     4 ЗД", "ACME     9 pl"),
    # after the order's number any short word at the end is a signature with a slip; the notes before it stay
    ("ACME   (id_63215)", "ACME   (id_63215)     9 pl"), ("ACME   (id_63215)     4 pol", "ACME   (id_63215)     9 pl"),
    ("ACME   (id_63215)     4 p[l", "ACME   (id_63215)     9 pl"), ("ACME   (id_63215) 4 p l", "ACME   (id_63215)     9 pl"),
    ("ACME   (id_63215) 3 стр К  4 pl", "ACME   (id_63215) 3 стр К     9 pl"),
    # without one, only «pl» and «зд»: a number may belong to the name
    ("ACME KL 25", "ACME KL 25     9 pl"), ("ACME 2 шт", "ACME 2 шт     9 pl"), ("Box для 0,15", "Box для 0,15     9 pl"),
])
def test_the_signature(name, new):
    assert signed(name, 9) == new and signed(new, 9) == new


def test_an_order_is_counted_and_f9_agrees():
    s = seen("ACME")
    assert (s.found.plates, s.found.sum(), s.new_name, s.problem) == (9, "(5 + 4)", "ACME     9 pl", "")
    order = read_order(f"{DAY_PATH}\\{s.new_name}", [ROOT], disk_with(s.new_name, PDFS), past_days=True)
    assert order.plates == order.signed == 9
    assert seen(s.new_name).signed and seen("ACME     9 PL").signed and not seen("ACME     8 pl").signed


def counted(pdfs, **kw):
    found = seen("ACME", pdfs, **kw).found
    return found.counted, found.unknown


def test_what_counts_and_what_does_not():
    # the PDFs of the order folder itself count too; the client's originals, without a plate's size, do not
    assert counted(PDFS, root_files=["745-605_2_acme_old.pdf", "макет.pdf", "box.cdr"])[0] == [5, 4, 2]
    # parts of one PDF are one, a copy is one more set, the same file in the folder and in «PDF» is one
    assert counted(["745-605_4_a_b_Часть1.pdf", "745-605_4_a_b_часть 2.pdf"])[0] == [4]
    assert counted(["745-605_4_a_b.pdf", "745-605_4_a_b — копия.pdf"])[0] == [4, 4]
    assert counted(PDFS, root_files=[PDFS[0]])[0] == [5, 4]
    # some have F7's number: one without it is the same file before it was numbered
    assert counted(["745-605_4_a_b (id_63215_01).pdf", "745-605_4_a_b.pdf"])[0] == [4]
    # here the script counted twice: the parts have been numbered too
    assert counted(["745-605_4_a_b_Часть1 (id_63215_01).pdf", "745-605_4_a_b_Часть2 (id_63215_02).pdf"])[0] == [4]
    assert counted(["745-605_4_a_b_Part1.pdf", "745-605_4_a_b_Part2.pdf"])[0] == [4]
    assert counted(["745-605_4_a_b.pdf", "745-605_?_a_c.pdf", "745-605_0_a_d.pdf", "745-605__a_e.pdf"]) \
        == ([4], ["745-605_?_a_c.pdf", "745-605_0_a_d.pdf", "745-605__a_e.pdf"])
    assert seen("ACME", [f"745-605_4_a_{n}.pdf" for n in range(7)]).found.sum() == "(7 PDF)"


def test_a_pdf_added_to_a_numbered_order_is_asked_about():
    """The script left it out, and F9 found more plates than were signed: «пересчитайте (F8)», again and again."""
    name, new = "ACME   (id_63215)     8 pl", "745-605_4+k_a_d.pdf"
    pdfs = ["745-605_4_a_b (id_63215_01).pdf", "745-605_4_a_c (id_63215_02).pdf", new]
    s = seen(name, pdfs)
    assert (s.found.counted, s.found.fresh) == ([4, 4], {new: 5}) and "?   745-605_4+k_a_d.pdf   (без id" in s.explain()
    assert "С ними будет 13 pl, без них — 8 pl." in s.new_files() and new in s.new_files()
    s = look(f"{DAY_PATH}\\{name}", [ROOT], disk_with(name, pdfs), lambda path: True, new_files=True)
    assert s.new_name == "ACME   (id_63215)     13 pl" and not s.found.fresh

    def f9(signature, pdfs=pdfs, **kw):
        folder = f"ACME{signature}"
        return read_order(f"{DAY_PATH}\\{folder}", [ROOT], disk_with(folder, pdfs, **kw), past_days=True)

    order = f9("   (id_63215)     13 pl")
    assert order.plates == 13 and [pdf.new_name for pdf in order.pdfs][-1] == "745-605_4+k_a_d (id_63215_03).pdf"
    with pytest.raises(Refusal, match="без номера, а у остальных он есть: если это старый файл, уберите"):
        f9("   (id_63215)     8 pl")
    with pytest.raises(Refusal, match="«745-605_4_a_c.pdf» здесь без номера"):       # a numbered one was called like it
        f9("   (id_63215)     13 pl", [*pdfs, "745-605_4_a_c.pdf"])
    # beside «PDF», not in it: F9 does not take it, and nothing is asked
    assert seen(name, pdfs[:2], root_files=[new]).found.fresh == {} and f9("   (id_63215)     8 pl", pdfs[:2], root_files=[new])
    # without numbers F8 counts it as the script did, and F9 tells why it does not agree
    assert seen("ACME", PDFS, root_files=[new]).new_name == "ACME     14 pl"
    with pytest.raises(Refusal, match="F8 считает и «745-605_4\\+k_a_d.pdf» рядом с папкой «PDF»"):
        f9("     14 pl", PDFS, root_files=[new])


def test_shift_f8_tells_how_it_is_counted():
    text = seen("ACME", ["745-605_4+k_a_b.pdf", "745-605_?_a_c.pdf"], root_files=["макет.pdf"]).explain()
    assert text.splitlines()[0] == "«ACME»" and text.splitlines()[-1] == "Итого 5 pl  →  «ACME     5 pl»"
    assert "     5   745-605_4+k_a_b.pdf" in text and "?   745-605_?_a_c.pdf   (не понял «?»)" in text
    assert "—   макет.pdf   (нет размеров в начале — не форма)" in text


@pytest.mark.parametrize("group", [["ГОТОВ"], ["готов", "на машинах"], ["НЕ ГОТОВ"]])
def test_an_order_is_signed_wherever_it_is(group):
    assert seen("ACME     4 pl", group=group).new_name == "ACME     9 pl"


def day(**folders):
    return FakeDisk({"2026": {"ДЕКАБРЬ": {"5.12.26": folders}}})


def problem(path, disk=None, is_folder=lambda path: True) -> str:
    return look(path, [ROOT], disk or disk_with("ACME", PDFS), is_folder).problem


def test_only_an_order_folder_is_signed():
    assert "это не папка" in problem(f"{DAY_PATH}\\a.pdf", is_folder=lambda path: False)
    assert "только внутри основной папки" in problem(r"C:\work\ACME")
    assert "только внутри основной папки" in problem(ROOT + r" old\2026\ДЕКАБРЬ\5.12.26\ACME")
    for path in (ROOT, rf"{ROOT}\2026", DAY_PATH):
        assert "папка года, месяца или дня" in problem(path)
    for name in ("ГОТОВ", "не готов", "НА МАШИНАХ", "на мащинах"):
        assert "это папка с заказами" in problem(f"{DAY_PATH}\\{name}")
    inside = dict.fromkeys(PDFS)
    order = {"PDF": inside, "src": {"box.tif": None}}
    disk = day(**{"ACME": {**order, "box.cdr": None}, "BETA   (id_63215)     9 pl": order, "stray.cdr": None})
    for path in (r"ACME\PDF", r"ACME\src", r"BETA   (id_63215)     9 pl\src", "TIFF"):
        assert "это подпапка заказа" in problem(f"{DAY_PATH}\\{path}", disk)
    assert problem(f"{DAY_PATH}\\ACME", disk) == ""       # a CorelDRAW file in the day's folder is no reason
    assert "нет PDF, где после размеров" in problem(f"{DAY_PATH}\\ACME", day(ACME={"макет.pdf": None}))
    assert "не понял число пластин" in problem(f"{DAY_PATH}\\ACME", day(ACME={"PDF": {"745-605_?_a_b.pdf": None}}))
    assert "не могу прочитать папку" in problem(f"{DAY_PATH}\\GONE", disk)
    assert "длиннее 255" in problem(f"{DAY_PATH}\\{'A' * 250}", day(**{"A" * 250: order}))


@pytest.mark.parametrize("name, orders", [
    ("ONE     4 pl", {"ONE     4 pl": {"PDF": dict.fromkeys(PDFS)}}), ("ONE (id_63215)", {"ONE (id_63215)": {}}),
    ("ONE", {"ONE": {"PDF": dict.fromkeys(PDFS)}}), ("ONE", {"ONE": {"box.cdr": None}}),
])
def test_a_folder_with_orders_in_it_is_not_signed(name, orders):
    assert f"внутри лежат другие заказы («{name}»)" in problem(f"{DAY_PATH}\\CLIENTS", day(CLIENTS=orders))


class Files:
    """Renaming on the made-up share; ``held``: how many tries another program keeps a folder for."""

    def __init__(self, day, held=0):
        self.day, self.held, self.renamed = day, held, []

    def exists(self, path):
        return path.rpartition("\\")[2] in self.day

    def rename(self, old, new):
        if self.held:
            self.held -= 1
            raise PermissionError(13, "Отказано в доступе")
        old, new = old.rpartition("\\")[2], new.rpartition("\\")[2]
        self.day[new] = self.day.pop(old)
        self.renamed.append((old, new))


def test_a_folder_held_for_a_moment_is_waited_for():
    waited = []
    assert sign(seen("ACME"), Files({"ACME": {}}, held=2), waited.append) == f"{DAY_PATH}\\ACME     9 pl"
    assert waited == [0.0, 0.7, 1.5]
    with pytest.raises(Refusal, match="закройте его и нажмите F8 ещё раз"):
        sign(seen("ACME"), Files({"ACME": {}}, held=9), waited.append)
    taken = {"ACME": {}, "ACME     9 pl": {}}
    with pytest.raises(Refusal, match="рядом уже есть папка «ACME     9 pl»"):
        sign(seen("ACME"), Files(taken), waited.append)
    assert list(taken) == ["ACME", "ACME     9 pl"]


# -- the press (ctp_ui.CrmKeys) -------------------------------------------------------------------------

class Screen:
    """A file manager with folders of a mapped drive selected in it, and what was shown."""

    def __init__(self, folders, selected=None):
        pytest.importorskip("customtkinter")
        from switcher.config import CtpCrm
        from switcher.ctp_ui import CrmKeys

        self.day = {name: {"PDF": dict.fromkeys(pdfs)} for name, pdfs in folders.items()}
        self._files, self.chosen = Files(self.day), [self.mine(name) for name in selected or folders]
        self.tips, self.windows, self.again, self.told = [], [], [], []
        app = types.SimpleNamespace(config=types.SimpleNamespace(ctp_crm=CtpCrm(roots=[ROOT])), profile=None,
                                    backend=types.SimpleNamespace(explorer_keys={}))
        self.keys = CrmKeys(app, types.SimpleNamespace(call=lambda fn: fn()), platform=self)
        self.keys.start()
        self.keys.in_background = lambda work: work()
        self.keys.show_tip = self.tips.append
        self.keys.show_window = lambda text, title="", error=False, actions=(): self.windows.append((title, text, error, actions))

    @staticmethod
    def mine(name):
        return DAY_PATH.replace(r"\\nas\share", "Z:") + "\\" + name

    def selected(self, hwnd):
        return self.chosen

    def is_folder(self, path):
        return not path.endswith(".pdf")

    def network_path(self, path):
        return path.replace("Z:", r"\\nas\share")

    def disk(self):
        disk = day(**self.day)
        return types.SimpleNamespace(list=lambda path: disk.list(self.network_path(path)))

    def files(self):
        return self._files

    def renamed(self, old, new):
        self.told.append((old, new))

    def select_again(self, hwnd, path):
        self.again.append((hwnd, path))


def test_f8_signs_the_folder_and_selects_it_again():
    s = Screen({"ACME": PDFS})
    s.keys.press("count", 7)
    assert s.windows == [] and s.tips == ["«ACME     9 pl»  (5 + 4)"] and list(s.day) == ["ACME     9 pl"]
    assert s.again == [(7, s.mine("ACME     9 pl"))]        # as the window has it: by the drive's letter
    assert s.told == [(s.mine("ACME"), s.mine("ACME     9 pl"))]
    s.chosen = [s.mine("ACME     9 pl")]
    s.keys.press("count", 7)
    assert s.tips[-1] == "«ACME     9 pl» — уже подписана." and len(s._files.renamed) == len(s.again) == 1


def test_several_folders_at_once():
    s = Screen({"ACME": PDFS, "BETA     2 pl": PDFS[1:], "GAMMA     4 pl": PDFS[1:]})
    s.keys.press("count", 7)
    assert sorted(s.day) == ["ACME     9 pl", "BETA     4 pl", "GAMMA     4 pl"] and s.windows == []
    assert s.tips == ["«ACME     9 pl»  (5 + 4)\n«BETA     4 pl»\n«GAMMA     4 pl» — уже подписана."] and s.again == []
    s = Screen({"ACME": PDFS, "EMPTY": ["макет.pdf"], "SRC": PDFS}, ["ACME", "EMPTY", "SRC\\PDF"])
    s.keys.press("count", 7)
    title, text, error, actions = s.windows[0]
    assert title == "Подсчёт пластин" and error and not actions and s.tips == []
    assert "«EMPTY» — нет PDF" in text and "«PDF» — это подпапка заказа" in text
    assert text.endswith("Готово:\n«ACME     9 pl»  (5 + 4)") and sorted(s.day) == ["ACME     9 pl", "EMPTY", "SRC"]


def test_shift_f8_changes_nothing():
    s = Screen({"ACME": PDFS, "EMPTY": []})
    s.keys.press("show-count", 7)
    title, text, error, _ = s.windows[0]
    assert title == "Подсчёт пластин — как посчитано" and not error and s._files.renamed == [] and s.tips == []
    assert "Итого 9 pl  →  «ACME     9 pl»" in text and "«EMPTY» — нет PDF" in text


def test_a_number_it_does_not_understand_is_asked_about():
    s = Screen({"ACME": [*PDFS, "745-605_?_acme_x.pdf"], "BETA": PDFS})
    s.keys.press("count", 7)
    _, text, error, actions = s.windows[0]
    assert error and "«ACME»: 9 pl по 2 PDF. Не понял число пластин здесь" in text and "• 745-605_?_acme_x.pdf" in text
    assert "Всё равно подписать папку?" in text and sorted(s.day) == ["ACME", "BETA     9 pl"]
    assert [label for label, _ in actions] == ["Всё равно подписать"]
    assert s.again == []
    actions[0][1]()
    assert sorted(s.day) == ["ACME     9 pl", "BETA     9 pl"] and s.tips == ["«ACME     9 pl»  (5 + 4)"]
    s = Screen({"ACME": [*PDFS, "745-605_?_acme_x.pdf"]})
    s.keys.press("count", 7)
    s.day["ACME"]["PDF"] = dict.fromkeys([*PDFS, "745-605_2_acme_x.pdf"])      # put right before the button is pressed
    s.windows[0][3][0][1]()
    assert list(s.day) == ["ACME     11 pl"] and len(s.windows) == 1 and s.again == [(7, s.mine("ACME     11 pl"))]


def test_new_files_are_counted_when_the_operator_says_so():
    old, new = "745-605_4_acme_lid (id_63215_01).pdf", "745-605_4+k_acme_new.pdf"
    for answer, name in ((0, "ACME   (id_63215)     9 pl"), (1, "ACME   (id_63215)     4 pl")):
        s = Screen({"ACME   (id_63215)     8 pl": [old, new], "BETA": PDFS, "GAMMA": [*PDFS, "745-605_?_acme_x.pdf"]})
        s.keys.press("count", 7)
        _, text, _, actions = s.windows[0]
        assert "Это новые файлы?" in text and [label for label, _ in actions] == ["Новые — посчитать", "Не считать их"]
        assert "GAMMA" not in text and text.endswith("Готово:\n«BETA     9 pl»  (5 + 4)")
        actions[answer][1]()
        assert sorted(s.day) == [name, "BETA     9 pl", "GAMMA"]
        _, text, _, actions = s.windows[1]                       # one question at a time
        assert "«GAMMA»: 9 pl по 2 PDF" in text and f"Готово:\n«{name}»" in text
        actions[0][1]()
        assert sorted(s.day) == [name, "BETA     9 pl", "GAMMA     9 pl"] and len(s.windows) == 2


def test_f8_says_what_is_missing():
    s = Screen({"ACME": PDFS})
    for chosen, why in ((None, "Не вижу, что выделено"), ([], "Выделите папку заказа и нажмите F8")):
        s.chosen = chosen
        s.keys.press("count", 7)
        assert why in s.windows[-1][1] and s.windows[-1][0] == "Подсчёт пластин"
    opened = []

    def off(hwnd):
        raise rustyfiles.SwitchedOff("rustyfiles.exe")

    s.selected, s.show_the_switch = off, opened.append
    s.keys.press("count", 7)
    title, text, _, actions = s.windows[-1]
    assert title == "Подсчёт пластин" and "Разрешить скриптам" in text
    actions[0][1]()
    assert opened == ["rustyfiles.exe"]

    def broken(hwnd):
        raise RuntimeError("Explorer is gone")

    s.selected = broken
    s.keys.press("count", 7)
    assert s.windows[-1][:2] == ("Подсчёт пластин", "Не получилось: Explorer is gone")


def test_f9_right_after_f8_waits_for_it():
    s = Screen({"ACME": PDFS})
    counting, go_on, order = threading.Event(), threading.Event(), []

    def slow(hwnd, path):
        counting.set()
        go_on.wait(5)
        order.append("f8 done")

    s.select_again = slow
    s.keys._enter = lambda turn, p, answer, spent: order.append("f9")
    f8 = threading.Thread(target=s.keys.press, args=("count", 7))
    f8.start()
    assert counting.wait(5)
    f9 = threading.Thread(target=s.keys.press, args=("enter", 7))
    f9.start()
    threading.Timer(0.2, go_on.set).start()
    f8.join(5)
    f9.join(5)
    assert order == ["f8 done", "f9"]
