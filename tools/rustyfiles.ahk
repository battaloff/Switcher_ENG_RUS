; AutoHotkey v1.  RustyFiles для своих скриптов: какая папка выделена, и как выделить её снова.
; Отвечает сама RustyFiles, если в ней включено: Настройки → Система → Инструменты →
; «Разрешить скриптам получать список открытых папок».

; Папка (или файл), выделенная в окне hwnd: её путь.  Пусто — ничего или несколько, тогда в why написано почему.
SelectedInRustyFiles(hwnd, ByRef why := "") {
    paths := RustyFilesTab(hwnd)
    why := paths = "off" ? "RustyFiles не показывает другим программам, что в ней выделено.`n`nВключите в RustyFiles:`nНастройки → Система → Инструменты →`n«Разрешить скриптам получать список открытых папок»."
        : paths = "?" ? "Не вижу, что выделено в этом окне."
        : paths = "" ? "Ничего не выделено. Выделите одну папку."
        : InStr(paths, "`n") ? "Выделено несколько. Выделите одну папку." : ""
    return why = "" ? paths : ""
}

; Папку переименовали — RustyFiles сняла с неё выделение.  Вернуть его, чтобы следующая клавиша сработала сразу:
; курсор остался на той же строке; если на ней уже другая папка, не трогать ничего.
SelectAgainInRustyFiles(hwnd, path) {
    pressed := false
    Loop, 30 {
        Sleep, 50                                    ; новое имя RustyFiles видит не сразу
        selected := RustyFilesTab(hwnd, cursor)
        if (selected = path)
            return true
        if (!pressed && selected = "" && cursor = path && WinActive("ahk_id " . hwnd)) {
            Send, ^{Space}
            pressed := true
        }
    }
    return false
}

; Что выделено на открытой вкладке окна hwnd: пути через `n; «off» — не разрешено, «?» — не ответила.  cursor: строка с курсором.
RustyFilesTab(hwnd, ByRef cursor := "") {
    static page := ""
    cursor := ""
    EnvGet, user, USERNAME
    StringLower, user, user
    DllCall("ProcessIdToSessionId", "UInt", DllCall("GetCurrentProcessId", "UInt"), "UInt*", session)
    name := "\\.\pipe\rustyfiles-state-" . user . "-" . session
    Loop, 20 {                                       ; между двумя ответами канала на миг нет
        DllCall("WaitNamedPipe", "Str", name, "UInt", 1000)
        pipe := DllCall("CreateFile", "Str", name, "UInt", 0x80000000, "UInt", 0, "Ptr", 0, "UInt", 3, "UInt", 0, "Ptr", 0, "Ptr")
        if (pipe != -1)
            break
        Sleep, 20
    }
    if (pipe = -1)
        return "off"
    size := 0, most := 1 << 20
    VarSetCapacity(buffer, most, 0)
    while (size < most && DllCall("ReadFile", "Ptr", pipe, "Ptr", &buffer + size, "UInt", most - size, "UInt*", got, "Ptr", 0) && got)
        size += got
    DllCall("CloseHandle", "Ptr", pipe)
    answer := StrGet(&buffer, size, "UTF-8")
    if InStr(answer, """enabled"":false")
        return "off"
    if !page {                                       ; JSON разбирает сам Windows
        page := ComObjCreate("htmlfile")
        page.write("<meta http-equiv='X-UA-Compatible' content='IE=9'>")
        page.parentWindow.execScript("function tab(text, hwnd) { var w = JSON.parse(text).windows || [], i;"
            . " for (i = 0; i < w.length; i++) if (w[i].hwnd == hwnd) return w[i].tabs[w[i].active_tab]; }"
            . " function selected(text, hwnd) { var t = tab(text, hwnd);"
            . " return t && !t.selection_unavailable ? t.selection.join('\n') : '?'; }"
            . " function cursor(text, hwnd) { var t = tab(text, hwnd); return t && t.cursor || ''; }")
    }
    cursor := page.parentWindow.cursor(answer, "" . (hwnd + 0))
    return page.parentWindow.selected(answer, "" . (hwnd + 0))
}
