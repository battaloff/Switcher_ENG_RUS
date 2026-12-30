"""The presses of F8 and F9 in their turn (switcher/ctp_line.py), and where the time of one goes (ctp_spent.py)."""

import threading
import time

import pytest

from switcher import ctp_line
from switcher.ctp_line import Busy, Line
from switcher.ctp_spent import ANSWER, PAGES, SHARE, Spent

A, B, C = r"\\nas\5.12.26\A     4 pl", r"\\nas\5.12.26\B     4 pl", r"\\nas\5.12.26\C     4 pl"


def in_thread(work):
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    time.sleep(.02)
    return thread


def test_turns_come_in_the_order_of_the_presses():
    line, done = Line(), []
    turns = [line.join() for _ in range(3)]

    def work(number):
        line.wait(turns[number])
        done.append(number)
        line.leave(turns[number])

    threads = [in_thread(lambda n=n: work(n)) for n in (2, 1)]
    assert done == [] and line.first(turns[0]) and not line.first(turns[1])
    work(0)
    for thread in threads:
        thread.join(2)
    assert done == [0, 1, 2]


def test_a_folder_has_one_turn_whatever_its_name_becomes():
    line = Line()
    first, second, third = line.join(), line.join(), line.join()
    assert line.take(first, A) and not line.take(second, A.upper())
    assert line.take(second, B)
    line.renamed(A, C)                                         # it got its number …
    assert first.folder == C and not line.take(third, C) and not line.take(third, A)
    line.leave(first)
    assert line.take(third, A)                                 # … and it is another folder that has this name now


def test_who_waits_is_named_but_not_the_folders_of_a_list():
    line = Line()
    first, second, third, fourth = line.join(), line.join(), line.join(told=False), line.join()
    first.begun = True
    for turn, folder in ((first, A), (second, B), (third, C)):
        line.take(turn, folder)
    assert line.waiting() == [B]                               # the fourth has no folder yet
    assert line.drop_the_rest() == [B] and second.dropped and not third.dropped and not fourth.dropped
    assert line.waiting() == []


def test_f8_goes_first_while_the_first_one_waits_for_its_minute():
    line, done = Line(), []
    first, second, f8 = line.join(), line.join(), line.join(signs=True)

    def sign():
        line.wait(f8)
        done.append("f8")
        line.leave(f8)

    thread = in_thread(sign)
    assert done == []
    line.give_way(first)
    thread.join(2)
    assert done == ["f8"] and line.first(first)
    line.give_way(first)                                       # nobody to let by: at once
    line.leave(first)
    assert line.first(second)


def test_what_is_selected_is_asked_for_after_f8_has_renamed():
    line = Line()
    f8, f9 = line.join(signs=True), line.join()
    now, asked = ["old name"], []
    thread = in_thread(lambda: asked.append(line.selected(f9, lambda: now[0])))
    assert asked == []                                         # its selection comes and goes while F8 is at work
    now[0] = "new name"
    line.leave(f8)
    thread.join(2)
    assert asked == ["new name"]


def test_f8_that_is_only_in_the_line_is_not_waited_for():
    line = Line()
    line.join()
    line.join(signs=True)
    f9 = line.join()
    assert line.selected(f9, lambda: "at once") == "at once"


def test_an_answer_from_the_middle_of_f8_is_asked_for_again():
    line = Line()
    first, f8, f9 = line.join(), line.join(signs=True), line.join()
    answers = ["", "new name"]

    def ask():
        if len(answers) == 2:                                  # F8 begins and ends while the file manager answers
            line.leave(first)
            line.leave(f8)
        return answers.pop(0)

    assert line.selected(f9, ask) == "new name"


def test_a_share_that_does_not_answer_f8_is_not_waited_for_for_ever(monkeypatch):
    monkeypatch.setattr(ctp_line, "SIGNING_SECONDS", .01)
    line = Line()
    line.join(signs=True)
    with pytest.raises(Busy):
        line.selected(line.join(), lambda: "x")


# --- where the time goes ---------------------------------------------------------------------------------------------

class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def test_the_time_is_told_by_what_it_went_to():
    clock = Clock()
    spent = Spent(clock)

    class Disk:
        root = "x"

        def list(self, path, deep=False):
            clock.now += .3
            return [path, deep]

    disk = spent.watch(SHARE, Disk())
    assert disk.list("a", deep=True) == ["a", True] and disk.root == "x"
    with spent.on(PAGES):
        clock.now += .9
    clock.now += .2
    assert spent.text() == "1,4 с (папки на сервере 0,3 · страницы CRM 0,9)"
    with spent.on(ANSWER):                                     # the operator thinks: that is not Switcher's time
        clock.now += 60
    assert spent.text() == "1,4 с (папки на сервере 0,3 · страницы CRM 0,9 · ваш ответ 60,0)"


def test_several_threads_at_the_same_thing_count_once():
    clock = Clock()
    spent = Spent(clock)
    with spent.on(SHARE):
        clock.now += 1
        with spent.on(SHARE):
            clock.now += 1
        clock.now += 1
    with pytest.raises(OSError), spent.on(SHARE):
        clock.now += 1
        raise OSError
    assert spent.of[SHARE] == 4 and spent.text() == "4,0 с (папки на сервере 4,0)"
