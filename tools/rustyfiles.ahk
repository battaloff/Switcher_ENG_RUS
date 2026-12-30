; AutoHotkey v1.  Папка (или файл), выделенная в окне RustyFiles hwnd: её путь; пусто — ничего или несколько,
; тогда в why написано почему.  Отвечает сама RustyFiles, если в ней включено: Настройки → Система →
; Инструменты → «Разрешить скриптам получать список открытых папок».
SelectedInRustyFiles(hwnd, ByRef why := "") {
    off := "RustyFiles не показывает другим программам, что в ней выделено.`n`nВключите в RustyFiles:`nНастройки → Система → Инструменты →`n«Разрешить скриптам получать список открытых папок»."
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
    if (pipe = -1) {
        why := off
        return ""
    }
    size := 0, most := 1 << 20
    VarSetCapacity(buffer, most, 0)
    while (size < most && DllCall("ReadFile", "Ptr", pipe, "Ptr", &buffer + size, "UInt", most - size, "UInt*", got, "Ptr", 0) && got)
        size += got
    DllCall("CloseHandle", "Ptr", pipe)
    answer := StrGet(&buffer, size, "UTF-8")
    if InStr(answer, """enabled"":false") {
        why := off
        return ""
    }
    page := ComObjCreate("htmlfile")                 ; JSON разбирает сам Windows
    page.write("<meta http-equiv='X-UA-Compatible' content='IE=9'>")
    page.parentWindow.execScript("function selected(text, hwnd) { var w = JSON.parse(text).windows || [], t, i;"
        . " for (i = 0; i < w.length; i++) if (w[i].hwnd == hwnd) { t = w[i].tabs[w[i].active_tab];"
        . " return t && !t.selection_unavailable ? t.selection.join('\n') : '?'; } return '?'; }")
    paths := page.parentWindow.selected(answer, "" . (hwnd + 0))
    why := paths = "?" ? "Не вижу, что выделено в этом окне." : paths = "" ? "Ничего не выделено. Выделите одну папку."
        : InStr(paths, "`n") ? "Выделено несколько. Выделите одну папку." : ""
    return why = "" ? paths : ""
}
