"""RustyFiles' answer about its windows (switcher/rustyfiles.py), as its own state_api.rs documents and makes it."""

import json

import pytest

from switcher import ctp_run, rustyfiles
from switcher.ctp import Refusal

SHARE = r"\\srv\f\вывод\2026\ДЕКАБРЬ\30,12,26"


def tab(*selection, **more):
    return {"cursor": None, "kind": "folder", "path": SHARE, "selection": list(selection), "selection_truncated": False,
            "selection_unavailable": False, **more}


def answer(*windows):
    return json.dumps({"version": 1, "windows": [
        {"active": i == 0, "active_tab": number, "hwnd": str(hwnd), "pid": 4242, "tabs": tabs}
        for i, (hwnd, number, tabs) in enumerate(windows)]}, ensure_ascii=False)


def test_the_folder_selected_on_the_open_tab_of_the_window_in_front():
    text = answer((700, 0, [tab(f"{SHARE}\\другая     2 pl")]),
                  (900, 1, [tab(f"{SHARE}\\не та вкладка     1 pl"), tab(f"{SHARE}\\AKVAREL     4 pl")]))
    assert rustyfiles.selected(text, 900) == [f"{SHARE}\\AKVAREL     4 pl"]
    assert rustyfiles.selected(text, 700) == [f"{SHARE}\\другая     2 pl"]
    assert rustyfiles.selected(text, 901) is None                      # its file picker, the preview: not in the answer


def test_two_panes_give_the_one_in_use():
    text = answer((900, 0, [tab(f"{SHARE}\\левая     4 pl", other_path="D:\\", other_kind="folder",
                                other_selection=["D:\\правая     5 pl"])]))
    assert rustyfiles.selected(text, 900) == [f"{SHARE}\\левая     4 pl"]


def test_nothing_or_several_selected_is_told_as_in_explorer():
    text = answer((900, 0, [tab()]), (901, 0, [tab("D:\\a", "D:\\b")]), (902, 0, [tab(kind="settings", path=None)]))
    everything_is_a_folder = {"is_folder": lambda path: True, "network_path": lambda path: path}
    for hwnd, said in ((900, "Ничего не выделено"), (901, "Выделите одну папку"), (902, "Ничего не выделено")):
        with pytest.raises(Refusal, match=said):
            ctp_run.pick(rustyfiles.selected(text, hwnd), **everything_is_a_folder)


def test_what_it_cannot_tell_is_not_guessed():
    assert rustyfiles.selected(answer((900, 0, [tab("D:\\a", selection_unavailable=True)])), 900) is None
    assert rustyfiles.selected(answer((900, 3, [tab("D:\\a")])), 900) is None
    assert rustyfiles.selected(answer((900, 0, [])), 900) is None
    assert rustyfiles.selected('{"version":1,"error":"rustyfiles did not answer"}', 900) is None


def test_its_switch_is_off():
    with pytest.raises(rustyfiles.SwitchedOff, match="Разрешить скриптам получать список открытых папок"):
        rustyfiles.selected('{"version":1,"enabled":false}', 900)


def test_long_paths_come_without_their_prefix():
    text = answer((900, 0, [tab("\\\\?\\UNC\\srv\\f\\заказ     4 pl")]), (901, 0, [tab("\\\\?\\D:\\заказ     4 pl")]))
    assert rustyfiles.selected(text, 900) == ["\\\\srv\\f\\заказ     4 pl"]
    assert rustyfiles.selected(text, 901) == ["D:\\заказ     4 pl"]


def test_the_folder_shown_in_a_window():
    text = answer((900, 1, [tab(), tab(path="D:\\заказы")]), (901, 0, [tab(kind="settings", path=None)]),
                  (902, 0, [tab(kind="search", path="D:\\заказы")]), (903, 0, [tab(path="\\\\?\\UNC\\srv\\f\\вывод")]))
    assert rustyfiles.folder(text, 900) == "D:\\заказы"
    assert rustyfiles.folder(text, 903) == "\\\\srv\\f\\вывод"
    assert [rustyfiles.folder(text, hwnd) for hwnd in (901, 902, 999)] == [None, None, None]
    with pytest.raises(rustyfiles.SwitchedOff):
        rustyfiles.folder('{"version":1,"enabled":false}', 900)


def test_its_settings_tell_whether_the_files_are_counted():
    unpacked = r"D:\rf\current\rustyfiles.exe"
    roaming = r"C:\Users\Оператор\AppData\Roaming"
    assert rustyfiles.settings_file(unpacked, roaming, lambda path: path == r"D:\rf\.portable") == r"D:\rf\data\settings.toml"
    installed = r"C:\Users\Оператор\AppData\Local\rustyfiles\current\rustyfiles.exe"
    assert rustyfiles.settings_file(installed, roaming, lambda path: False) == roaming + r"\rustyfiles\settings.toml"
    assert rustyfiles.counts_files("") and rustyfiles.counts_files('language = "ru-RU"\nshow_statusbar = true\n')
    assert not rustyfiles.counts_files('language = "ru-RU"\r\nshow_statusbar = false\r\n[keybindings]\r\n')
