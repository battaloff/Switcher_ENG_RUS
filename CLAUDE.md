# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Switcher: a Punto Switcher–like RU/EN keyboard-layout auto-switcher for Windows with typo
autocorrect, learning from the user's corrections, Claude (Anthropic API) integration, snippets,
an AutoHotkey scripts manager, an installer and a one-click updater. **What the user wants from
the program is in [REQUIREMENTS.md](REQUIREMENTS.md)** — read it before changing behaviour; its
quoted examples are real failures that must keep working. README.md documents features for users.

The user is a non-developer who speaks Russian: talk to them in Russian, be direct, say plainly
when something is impossible or not yet verified, and find causes from evidence (logs, tests,
the Windows E2E) instead of guessing. All UI text, notifications and CHANGELOG items are Russian;
code, comments and commit messages are English. Only Windows matters to the user (macOS/Linux
backends exist but are not shipped).

## Commands

```bash
pip install -e ".[gui,dev]"                  # gui = customtkinter, pystray, pillow
python -m pytest -q                          # all tests (GUI tests skip without tkinter/a display)
xvfb-run -a python -m pytest -q              # include the GUI tests on Linux
python -m pytest tests/test_controller.py -k two_capitals   # one test / a few
ruff check .                                 # has pre-existing findings (how many depends on the ruff version): add none
python -m switcher explain ghbdtn            # how the engine scores a word and why it converts or not
xvfb-run -a -s "-screen 0 1280x900x24" python tools/gui_screenshots.py OUT_DIR   # every settings page, light+dark
```

Accuracy tools (need `wordfreq`; build models without held-out words, ~20 s). Any change to
thresholds or scoring must be measured with them, and the new numbers written into the docstring
of the tuning, README «Точность» and the CHANGELOG:

- `tools/evaluate.py` — end-of-word decisions (false switches / misses);
- `tools/evaluate_early.py` — switching after the first letters (`--sweep` for variants);
- `tools/evaluate_spelling.py` — typo autocorrect (`--sweep`).

Windows-only end-to-end checks run on CI: `tools/windows_smoke.py` (real typing into Notepad,
Save As, snippets, AutoHotkey, recovery after lock/sleep), `tools/windows_mouse_check.py` (a real mouse on the
«Сохранить как» panel and a window like F9's; `--library` shows the fault it is for), `tools/windows_list_check.py`
(names typed into the lists of Explorer and an Open dialog; names given after F2 and a web form, with Tab; F8 in Explorer
on a disk, a share and a mapped drive; the list of Ctrl+Shift+F9 in front of Explorer, with a made-up CRM), `tools/windows_update_smoke.py`,
`packaging/windows/check_install.ps1`; build with `python packaging/windows/build.py`.

## Releasing (automatic)

Raise `__version__` in `switcher/__init__.py` and add a `## X.Y.Z — DD.MM.YYYY` section to
CHANGELOG.md whose items start with «Новое:» or «Исправлено:» (tests/test_updater.py enforces
it), then push to the default branch (`claude/remote-control-za56cu`). `.github/workflows/windows.yml`
builds the installer, runs every check on windows-latest and publishes the GitHub release
(installer + `releases.json`) only if all pass; the running app then offers the update. A pushed
version that never got published is folded into the next CHANGELOG section. Pushes without a new
version are only built and tested. While a release is being built push nothing that changes `.github/workflows`:
0.9.10 passed every check and `gh release create` was refused, most likely because the workflow files on the branch
were no longer those of the commit it released (the next build, with nothing pushed over them, went out).

A version the user wants taken back goes into `packaging/windows/WITHDRAWN.txt` (0.7.5 and 0.7.6
are there): CI never publishes it again and `releases.json` leaves it out. This session can't delete
or edit GitHub releases (403); the user deletes them on github.com. Items of a withdrawn version
that stay in the code go into the next CHANGELOG section again, so the user sees them.

The repository must stay **public**: the app (and the update E2E) download `releases.json` and the
installer anonymously, so a private repository answers 404 and in-app updates stop working. If the
update E2E fails with «GitHub ответил ошибкой 404», check the repository's visibility first and ask
the user to make it public; never change it yourself.

Reading CI from a cloud session: job logs are not downloadable (blob redirect), so failures are
surfaced as annotations — `tests/conftest.py` writes one per failed test, `windows_smoke.py` turns
every `FAIL` line into an error and `note()` into a notice. Read them with
`gh api repos/battaloff/Switcher_ENG_RUS/check-runs/<job id>/annotations` (job id from
`actions/runs/<run id>/jobs`). Cancelling, re-running and manually starting (`workflow_dispatch`)
a workflow run from here are all refused (403): only a push starts CI.

The Notepad check runs through `tools/ci_notepad_check.ps1`, which also sends what the check has
written so far to check runs named «Notepad check: …» every few seconds. A job that hangs until its
45 minutes run out keeps no annotations at all, so read those instead:
`gh api repos/battaloff/Switcher_ENG_RUS/commits/<sha>/check-runs --jq '.check_runs[] | select(.name|test("Notepad check")) | .output.title, .output.text'`.

## Architecture

**Event flow.** The OS backend (`switcher/platform/`, `create_backend`) runs a pynput keyboard
hook; each key becomes a `KeyEvent` put on `App.queue` (`app.py`). A single worker thread
(`App._worker`) feeds them to `Controller.handle` — the controller is single-threaded by design;
anything else that must touch it goes through `App.post(fn)`. A health thread restarts a dead or
hung worker and asks the backend to `heal()` its hook. Besides real keys, the backend emits
synthetic events the controller understands: `mouse`, `save-dialog`, `hook-restored` (keys were
missed: reset), `hook-reinstalled` (precaution: keep the word), `foreign-input` (AutoHotkey typed:
forget the word).

**Deciding.** `Controller` (`controller.py`) tracks the word being typed and the last few finished
words, and on each delimiter commits the word: `Engine.decide` (`engine.py`) scores the typed
reading against the other-layout reading (lexicon Zipf from `langmodel.py`, letter n-gram
plausibility for unknown words, user rules from `profile.py`, phrase context, per-app thresholds),
then two-capitals / Caps Lock fixes and `Speller.suggest` (`speller.py`, one-edit candidates with
keyboard-aware costs). `decide_prefix` does the Punto-style early switch while typing. Look-back
converts short previous words together with the current one. Every change the controller makes
records what was typed, so double Shift (`convert_last`) restores exactly the original.
`convert_selection` (Shift+Pause) only swaps the layout of the selection, as Punto does, and keeps
it selected; `fix_selection` (own hotkey, unassigned by default) fixes it word by word and hands
what it cannot fix to Claude (`ai.py`).

**Learning.** `learner.py` turns undos, manual conversions and retypes into layout rules, typo
rules, personal vocabulary and per-app threshold offsets, all in a local SQLite profile.
`engine.risky_rule` forbids learned/AI rules for a single key or for keys that read as a very
common word in the other language (they once turned every «я» into «z»); hand-added rules still
apply. Claude's periodic review (`Assistant.review` → `apply_review`) proposes rules that are
validated locally before they touch the profile.

**Windows backend** (`platform/windows.py` + helpers). Characters are derived from the physical
key and the *foreground window's* layout (pynput's own translation is wrong), numpad included.
Text is typed as Unicode `SendInput` tagged with `OWN_INPUT` so the hook drops our own keys, and Switcher's
own Ctrl+C/Ctrl+V (`_shortcut`, Shift+Pause) go by key codes the same way — pynput looks a letter up in the
layout of Switcher's own thread and sends a plain «c» where that layout has none (Russian);
AutoHotkey's tagged input (`AHK_INPUT`) is dropped too and resets the word; other injected input,
keys and clicks, is trusted only after a run of such keys (remote desktop). Modifiers are re-read from the OS
(`GetAsyncKeyState`) because the lock screen swallows releases. `win_watchdog.py` + `hook_health.py`
reinstall a hook Windows silently dropped (Raw Input sees keys the hook doesn't), and after
sleep/unlock/a long break; keys typed into an elevated program are not mistaken for a dead hook,
and such programs are reported to the user. `win_rivals.py` looks for another layout switcher
(Punto Switcher, `punto.exe`) at start and every minute: two switchers both answer Pause and retype words,
which mangled the user's text (their video: «Пантон в сьнл» + Pause → «Пантонссьнmyk», with Punto's
«Отмена невозможна.»); `App.check_rivals` asks once a session and, on a yes, ends it and takes it out of the
user's Run key and Startup folder. `win_events.py` watches for Save As/Export dialogs
(`platform/dialogs.py`: by title or by the Save button) to switch to English and to allow snippets
there; slow dialogs are re-checked.

**Shift+Pause and the clipboard** (`platform/win_clipboard.py`: `Selection` is pure, `System` is the clipboard). The
selection is taken with Ctrl+C and a line is typed over it; several lines and long texts are pasted, and so is whatever
was copied together with a picture: a text selected as an object in CorelDRAW, where letters are commands (Office gives a
picture of any text). Only one program at a time can have the clipboard open, and a program told to copy or paste just
then does nothing and says nothing: up to 0.9.15 Shift+Pause switched the layout and left the text (on CI 2 of 4 with
nobody around but Windows, 0 of 4 beside a program that opens it for 20 ms after every change). Explorer opens it 74–105
ms after a change, the history 211 ms after it, so 30 ms of quiet before Ctrl+V were not enough either. Never put a mark
on the clipboard, never write over something newer. Wine 9 shows all this in a container (`env -i`, a Windows Python from
NuGet, Wine's Notepad).

**GUI and app shell.** `gui_main.py` is the entry point of `Switcher.exe` (single instance, logging to
`%APPDATA%\Switcher\switcher.log`, `--selftest` used by the build). Tk runs on the main thread (`gui.Ui`); other
threads must hand UI work over with `Ui.call(fn)` or a value polled from the Tk thread — never call Tk from another
thread. CustomTkinter comes from `switcher/ctk.py` (`from .ctk import ctk`, a test forbids importing it directly):
its buttons act on a mouse release, and Tk for Windows makes releases up (its docstring tells how), so they acted
when the mouse only passed over them — the panel made a "PDF" folder by itself; there a button acts only when
pressed and let go on it. `tray.py` (pystray) menus are rebuilt with `update_menu()` when state changes. Settings
live in `config.py` (dataclasses ↔ `config.json`; unknown keys ignored, new fields get defaults; `_migrate` for real
changes). `updater.py` reads `releases.json` from GitHub Releases and reinstalls silently (update or rollback); an antivirus may
hold the installer it has just downloaded, and up to 0.9.12 the page stood at «36 из 36 МБ» for good then.

**AutoHotkey.** `ahk.py` (`AhkManager`) lists configured + running scripts (found by their hidden
`AutoHotkey` windows, paths compared via `realpath` because of 8.3 short names), starts them like a
double click, stops/reloads them with their tray-menu WM_COMMANDs, syntax-checks with
`/validate`/`/iLib`, and keeps the file's encoding. `ahk_editor.py` is the editor;
`ahk_conflicts.py` parses hotkeys/hotstrings and reports clashes with Switcher's keys and
snippets; `ahk_hotkeys.py` relabels and adds hotkeys for the «Клавиши AHK» page.

**Names typed into lists.** Letters typed into a list (Explorer, RustyFiles, file dialogs, trees) look for a name, and
Backspace there is «Назад»: up to 0.9.11 Switcher retyped them like a text, and Explorer went back a folder for every
letter. `in_a_list` (`platform/win_lists.py`) is asked at the start of every word: it goes by the class of the control
with the keyboard; RustyFiles draws its window whole, but gives it an input context only while a text box has the
keyboard, and the thread's input method window (`WM_IME_CONTROL`) answers zeros without one (the same on Windows 10 and
11). In a list the controller keeps a `listsearch.Name` instead of a `Token`: nothing is erased, nothing is learned. The
names in the list tell the layout (`listsearch.meant`): none begins with what was typed, one does in the other layout.
Explorer is put on it at once (`IFolderView.SelectItem`; 2000 names are read in 30 ms); elsewhere the name is typed again
after the 0.9 s in which programs forget the first letters. SelectItem overtakes the keys a busy Explorer has not read
yet (a waiting Delete would take the wrong folder), so not within 2 s after such a key, nor when Explorer answers slowly:
then the name is typed again there too, in its turn — by key codes (`press_keys`): RustyFiles' list hears no Unicode
input. The names come from Explorer's view, from the folder RustyFiles' pipe or a file dialog's address bar tells;
elsewhere the letters themselves tell (`decide_prefix`). Tab in a rename box goes on to the next file's name, and up to
0.9.11 the correction of the last word went there (proven: the next folder was renamed to «не», in Explorer and in
RustyFiles): `one_line` tells such a text, and nothing is changed in it after Tab and Enter; nor after Tab in a browser
(proven in Edge: the next field of a form got the word) and in Excel (`TAB_LEAVES`; not tried, there is none on CI).
`_rewrite` never sends Backspace into a list. `tools/windows_list_check.py` types into the real ones.

**«Сохранить как» panel.** `savebar.py` (pure: the dialog's folder from its address bar text, what a button copies,
the "PDF" plan, placement), `platform/win_savebar.py` (the dialog's parts: the "Адрес: …" toolbar, the row of «Новая
папка» between the address band and the panes, the file name box; opening a folder through the address bar — a click
posted to its empty part after the last folder (works in any language of Windows), else Ctrl+L, else Alt+D (English
only: it did nothing on the user's Russian Windows); never F4, which drops the recent-folders list over the dialog
and made the user withdraw 0.7.5–0.7.6; Enter is sent to that box itself (`_key_in`): one from the keyboard saved
the file when the user had clicked elsewhere meanwhile, and so did the file name box + «Сохранить», the way of last
resort up to 0.9.9 — it tries again instead, and never presses «Сохранить»), `savebar_ui.py` (a non-activating Tk
strip on the Tk thread that polls the foreground window; button work runs on its own thread). Its hotkeys are
swallowed in `WindowsBackend._hook_filter` only while its dialog is in front. Settings: `Config.save_bar`.
Ctrl+V and Enter pressed before a button has done its work wait for it (`savebar_early.py`, pure; its docstring has the
rules): the keyboard hook keeps them (`_early_key`), the window gets them once the caret is before the file name, and they
are forgotten when "PDF" could not be opened. Up to 0.9.19 the copied name took the place of the file's name, or went into
the address box, for a third of a second after every button (measured on both kinds of windows).
RustyFiles can draw the save windows of other programs (its switch «rustyfiles в окнах «Открыть» и «Сохранить»», off by
default); the panel is there too («Да, сделай эти кнопки и в окне RustyFiles»). Nothing in that window is a control:
`rustyfiles_save.py` (pure; its docstring tells which keys save the file or rename it there) goes by its keys — Ctrl+L and
Ctrl+C read the folder, «PDF\» typed there and Ctrl+Enter open it — and `platform/win_rustyfiles_save.py` has the window's
side and `SaveDialogs`, which gives the panel either kind of window. What the window is for, the file's name and the places of
the name box and «Сохранить» come through UI Automation (`platform/win_uia.py`, ctypes, on a thread of its own: neither the
panel nor the keyboard hook may wait for a busy program); an ordinary window of RustyFiles is never asked that way.
`tests/test_rustyfiles_save_random.py` plays a window that hangs and a user who does not wait against the buttons: it found
file names lost in ways nobody had thought of, so run it longer after a change there
(`python tests/test_rustyfiles_save_random.py 1 60`).

**«Подсчёт пластин».** F8 / Shift+F8 on order folders in Explorer or RustyFiles (`ctp_ui.CrmKeys._count`, `ctp_plates`):
the plates by the names of the PDFs, written into the folder's name. The rules are the user's own AutoHotkey v1 script,
ported word for word («Лучше сделай всё в Switcher без зависимости от ahk»); both were run on 3000 random folders (the script
under Wine), and they differ only where the docstring of `ctp_plates.py` says so. The script itself is not in this repository:
it has the share's address and a client's name in it. F9 must agree with what F8 signs, or the operator is sent from one key
to the other for good: `ctp.read_order` says which file F8 counts otherwise. F9 pressed right after F8 waits for it.

**«Внести в CRM».** F9 / Shift+F9 on an order folder in Explorer or RustyFiles (`ctp_ui.CrmKeys`, on a thread of its own;
F8, F9 and the folders of a list take turns in `ctp_line.Line`):
`ctp.read_order` (the folder's rules, pure), `ctp_number` (F7's counter and renaming), `ctp_reader` (the CRM's
MySQL, SELECT only), `ctp_run` (the plan, Shift+F9's text), `ctp_crm` (the CRM's own forms over HTTP: add a row,
change a row's quantity, product and names on «Изменить услугу»), `ctp_enter.enter` (one press, the journal in the
profile, the fuse), `ctp_again` (a folder entered before against the CRM). It is money: two rows for one order
charge the company twice, so nothing is added beside a row of the same order, another order's row is never changed,
the CRM is asked rather than the journal, and a doubt is a window that says what to do. Order numbers repeat (and are
copied along with a folder) — never decide by the number alone: a row is changed only if every other folder of the
client with that number has a row of its own (`ctp_again.check`; 0.9.8 went by one file name in common and offered
to put a copy's plates into the first order's row).
Ctrl+Shift+F9 (`ctp_batch`, pure; `ctp_batch_ui`, its window): several folders from a list. They are only read first; «Внести»
enters exactly the plan that was shown (`ctp_enter.enter(shown=…)`), «Чей это заказ?» is asked before the first one, and a
folder F9 has any other question about is left to F9 (`ALONE`) — a list never answers for the operator.
Why F9 was slow up to 0.9.14: the check of the CRM's form loaded its heaviest page ten times at the first press of a day,
every press listed all the days of the month, half a year of rows was read every ten minutes. Now `CrmKeys.keep_ready` does
before the press what can be done once; on the copy a press takes 0.6–1.2 s, the first of a day 1.6 (0.8–2 and 6.3), and what
is left is the CRM building its whole page for every row it adds, though it only answers with a redirect (the owner's to
change). `ctp_spent` tells what a press went to («Подробнее», switcher.log): ask for that before guessing. The fuse: a full
minute is waited for (`_may_send`), the day's limit switches F9 off.
Facts of the CRM, from its code: every row of `service` counts; only a director deletes one, and then it is gone;
`service.active` is 0 when the row was entered with «Отданная сумма» and is never read (a filter `active = 1`
lost such rows and let an order in twice); operators may change a row; a change makes the CRM count the sum and
the balance, but not the stock; a POST of the login with a live session is answered by the first page (200), so
`login` starts with an empty cookie jar. The CRM's code is in a private repository of the owner (find it with
`list_repos`, attach it for reading, quote none of it here): run it against a made-up database with `php -S` and
MariaDB in the container and try `ctp_crm`/`ctp_enter` on it before a release. `tests/test_ctp_random.py` plays
random weeks of what operators do (change the folder, copy it with its number, divide it, lose answers, two PCs, lists of
Ctrl+Shift+F9 while other things happen, a careless click on the first button) against the invariants above: it found what the hand-written tests had not, so
teach it whatever new thing an operator can do and run it longer after a change (`python tests/test_ctp_random.py
careless 1 60`, a few at once with other seeds). The live CRM, the share and the owner's data are never reachable
from a cloud session, and no real names, addresses or paths go into this public repository.
RustyFiles (`rustyfiles.py`, pure, and `platform/win_rustyfiles.py`) is a file manager the shop uses beside Explorer
(github.com/gelenmedya/rustyfiles, Rust). It has no shell objects; a named pipe of its own
(`\\.\pipe\rustyfiles-state-<user>-<session>`) answers every connection with a JSON of its windows, tabs and what is
selected, but only while its switch «Разрешить скриптам получать список открытых папок» is on. It is off by default:
then F8 and F9 say so (`SwitchedOff`) and their button opens that switch by RustyFiles' own link. When another program
renames the selected folder (F8), RustyFiles drops the selection and leaves only the keyboard cursor on that row; F9 never
goes by the cursor, for another folder may be there by then: `select_again` puts the selection back right after F8's
renaming (Ctrl+Space, only with the cursor on the new name). F8 deletes in RustyFiles when its «Клавиши Total Commander»
are on (off by default): Switcher's hook keeps the key from it. `tools/windows_rustyfiles_check.py` tries all of this on
the real program (the panel in its save windows: `tools/windows_rustyfiles_save_check.py`),
in a workflow of its own (`rustyfiles.yml`, with `windows_list_check.py` on it too) that runs only
when these files change.

**CorelDRAW docker.** The user's docker «POLITEXT» was made by «Corel Docker Studio» (a .NET tool;
not on GitHub, not found on their PC) and lives in `C:\Program Files\Corel\CorelDRAW Graphics
Suite\26\Programs64\Addons\Politext`: `Politext.html` (the panel, an IE web view talking to
`window.external.Application`; its buttons are the JSON `var config = {…};`), `dockerstudio.json`
(the same list as Docker Studio's project), `Politext.gms` + `Macros.bas` (a VBA macro per button,
numbers compiled in). `coreldocker.py` reads and rewrites the two lists (`Docker.load/save/undo`,
copies in `%APPDATA%\Switcher\corel_docker`); a button whose numbers no longer match its macro
loses `generatedMacroName`, and the page's own JavaScript does the same work. The folder is in
Program Files: `platform/win_access.py` runs `icacls` elevated once (UAC) to give the user Modify on
that folder. Page «Докер Corel» in `gui.py`, dialogs in `coreldocker_dialogs.py`. «Сохранить докер в
файл…» zips the docker (no .gms/.bas/backups); «Установить из файла…» installs it into every chosen
CorelDRAW (`corel_targets`: …\Programs64\CorelDRW.exe) as a docker of its own — folder
`<Caption>_Switcher`, new GUIDs for its command, page and docker in AppUI/UserUI.xslt, the caption
«POLITEXT 2» when one is taken, no VBA (a .gms project name would clash), Windows' Zone.Identifier
mark removed (with it the docker shows empty), `switcher-install.json` so a reinstall updates in
place; `win_access.make_writable` creates the folders in Program Files with one UAC question.
«Вид и проверки…» (`Look`: buttons in a row, height, caption size) adds one `<style id="switcher-look">`
before `</head>` that overrides the page's `.preset` rule; its switches (`Docker.options`) turn off the page's
document check (`showDocumentAudit`), refreshing it on every CorelDRAW event (`enableLiveUpdates`), checking
when the docker opens (`auditOnOpen`) and each check (`auditChecks`: spot, rgb, fonts, ole, effects) — in
CorelDRAW 27 on the user's other PC the check hung Corel for 1–2 minutes (each call into Corel is slow there,
the check makes ~16–20 per object), while their myScripts docker (only `GMSManager.RunMacro`) did not. Every
write also patches the page (`improved`): `getApplication`/`getCorelMajor` remember their answer (the page
asked twice per button), and `lighter_check` — all or nothing, else the page is left and the dialog shows no
per-check switches — makes the check skip what is switched off and run a slice at a time (`auditInSteps`:
40 ms of work, then `setTimeout`, so Corel gets its window back; the page's own `refreshAudit` stays as
`refreshAuditAtOnce` for the preview and "no document"). A second step (0.8.5, on top of the first, so
pages patched by 0.8.4 get it too) takes PANTONE/Spot and OLE from the user's old docker «myScripts»: its
page makes one call, `GMSManager.RunMacro("myScripts", "Macros.getDocumentInfo")` (VBA inside Corel, fast;
returns "Spot colors: … / OLE objects: Found|Not found"), and that is why it never hung; the page asks it
when that project is loaded and walks the objects itself only for RGB/fonts/effects. The macro's source is
in the user's `TemplateWebDocker.gms` (olevba reads it once the bytes before the OLE header are cut off).
`test_the_lighter_check_finds_what_the_page_found` and `test_pantone_and_ole_come_from_the_old_dockers_macro`
run the cut-down check of `conftest.DOCKER_AUDIT` in node before and after the patch. The blue dashed
guideline a button puts on the Guides layer was printed and published to PDF in some of the user's files:
there «Направляющие (все страницы)» (the master page's Guides layer) was printable — their Object Manager
showed it, and «Так должно быть» with printing off. `guide_on_own_layer` (each step whole or not at all;
pages written by 0.9.3 get the second) sends the button's `layer.CreateGuideAngle(` through
`switcherCreateGuide`, and calls `switcherGuidesNotPrinted` (master and every page's `GuidesLayer.Printable =
false`) there and before every `setStatus('Команда выполнена.', false);` — after a VBA macro too. With
`config.guideOwnLayer` true (0.9.3's default, opt-in since 0.9.4) the guideline goes onto the master layer
«Направляющая (не печатается)» (its old guidelines deleted; the active layer put back — creating a layer can
make it the active one, and what is drawn next would not print), and every button loses `generatedMacroName`
(`_no_macros_for_the_guide`: a VBA macro can only use the Guides layer).
`test_the_buttons_switch_printing_off_for_the_guides_in_corel` runs `runPreset` in node against a fake
CorelDRAW (`conftest.DOCKER_PAGE` has the real page's way of running a button).
A docker installed into several CorelDRAWs (same GUIDs in `switcher-install.json`), or a docker of the same
caption in another CorelDRAW of the PC (the user's own POLITEXT in 26 and the copy Switcher installed from it
into 27: different GUIDs, and 0.9.4 changed only the copy), is one docker: the page writes every change into
all copies (`copies_of`), and copies that differ are made the same as the one changed last when the page
opens (0.8.2 changed only the first, CorelDRAW 26, while the user worked in 27); «Разрешить изменения» asks
Windows once for every copy's folder (`win_access.make_writable`). CorelDRAW is not on
CI: check a changed page by opening it in Chromium with a fake `window.external` (Playwright) and
clicking buttons; never commit the user's own docker files (tests use `conftest.make_docker`).

**Packaging.** `packaging/windows/build.py`: prebuilt language model → PyInstaller one-dir
`Switcher.exe` (linux/macos backends excluded) → `--selftest` of the bundle → Inno Setup installer.
Modules imported only on demand must also be imported in `gui_main.selftest` so a missing one fails
the build, not the user.

## Scripts for the user's own work (not part of Switcher)

The user also asks for small scripts for their print shop (AutoHotkey, cmd). Hand them over as
files (`SendUserFile`), don't commit them. Their work files are on `\\192.168.1.41\f\` (the owner's
PC sees the same share as `F:\`); a cloud session can't reach that network, so ask for a listing.

- **.cmd/.bat: English letters only.** cmd misreads Russian letters in a batch file on the user's
  PCs (`chcp 65001` doesn't fix it reliably). Put Russian paths and messages in PowerShell: either
  an ASCII cmd header that runs the rest of its own file (`set "SELF=%~f0"`, then
  `[IO.File]::ReadAllText($env:SELF, [Text.Encoding]::UTF8)` → `Invoke-Expression` from a marker
  on, `exit /b` before the marker), or a separate `.ps1` saved as UTF-8 with BOM. Save the cmd as
  UTF-8 without BOM, CRLF; a lone `%` in the cmd part is eaten (write `%%`).
- AutoHotkey: UTF-8 with BOM (v1 misreads Russian without it); the user's scripts are v1.

## Testing conventions

`tests/conftest.py`'s `FakeScreen` is a text field plus a simulated user wired to a real
`Controller`: `s.keys("ghbdtn ")` presses physical QWERTY keys under the current layout,
`s.write("привет ", RU)` types intended text, `s.double_shift()`, `s.switch_layout(EN)`,
`s._event("press", "save-dialog")`; assert on `s.text`. Reproduce a user's report this way first,
then fix, then keep it as a test. Windows-only behaviour gets a check in `tools/windows_smoke.py`;
in that script, hold modifiers until an AutoHotkey hotkey has finished typing and avoid F10 or
bare Alt combos (they open Notepad's menu and derail every later check). Its keyboard
(`GuardedUser`) presses keys only while Notepad is in front and stops the check otherwise (`Lost`):
keys typed blind once reached the CI machine's own terminal and froze the whole job. Close a Yes/No
question by its button (Esc does nothing there), never leave one open.
