; AutoHotkey v1.  RustyFiles для своих скриптов: какие папки выделены, и как выделить папку снова.
; Отвечает сама RustyFiles, если в ней включено: Настройки → Система → Инструменты →
; «Разрешить скриптам получать список открытых папок».

; Окно hwnd — её ли это окно.
IsRustyFiles(hwnd) {
    WinGet, program, ProcessName, ahk_id %hwnd%
    return program = "rustyfiles.exe"
}

; Что выделено в окне hwnd: список путей.  Пустой — ничего; если этого не узнать, в why написано почему.
SelectedInRustyFiles(hwnd, ByRef why := "") {
    paths := RustyFilesTab(hwnd)
    why := paths = "off" ? "RustyFiles не показывает другим программам, что в ней выделено.`n`nВключите в RustyFiles:`nНастройки → Система → Инструменты →`n«Разрешить скриптам получать список открытых папок»."
        : paths = "?" ? "Не вижу, что выделено в этом окне RustyFiles." : ""
    return why = "" && paths != "" ? StrSplit(paths, "`n") : []
}

; Папку before переименовали в path — RustyFiles сняла с неё выделение.  Вернуть его, чтобы следующая клавиша сработала
; сразу: курсор остался на той же строке; если на ней или выделена уже другая папка, не трогать ничего.
SelectAgainInRustyFiles(hwnd, path, before) {
    pressed := false
    Loop, 30 {
        Sleep, 50                                    ; новое имя RustyFiles видит не сразу
        selected := RustyFilesTab(hwnd, cursor)
        if (selected = path)
            return true
        if (selected != "" && selected != before && selected != "?" && selected != "off")
            return false                             ; уже выделили другую
        if (!pressed && selected = "" && cursor = path && WinActive("ahk_id " . hwnd)) {
            Send, ^{Space}
            pressed := true
        }
    }
    return false
}

; Что выделено на открытой вкладке окна hwnd: пути через `n; «off» — не разрешено, «?» — не ответила.  cursor: строка с курсором.
RustyFilesTab(hwnd, ByRef cursor := "") {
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
    if (size = most)                                 ; тысячи выделенных файлов: ответ не поместился
        return "?"
    answer := StrGet(&buffer, size, "UTF-8"), at := 1
    state := RustyFilesJson(answer, at)
    if (state.HasKey("enabled") && !state.enabled)
        return "off"
    for number, window in state.windows {
        if (window.hwnd != hwnd + 0)
            continue
        tab := window.tabs[window.active_tab + 1]    ; у них счёт с нуля
        if (!IsObject(tab) || tab.selection_unavailable)
            return "?"
        cursor := RustyFilesPlain(tab.cursor), paths := ""
        for number, path in tab.selection
            paths .= (number > 1 ? "`n" : "") . RustyFilesPlain(path)
        return paths
    }
    return "?"
}

; Путь без приставки длинных путей: \\?\UNC\сервер\… → \\сервер\…
RustyFilesPlain(path) {
    if (SubStr(path, 1, 8) = "\\?\UNC\")
        return "\\" . SubStr(path, 9)
    return SubStr(path, 1, 4) = "\\?\" ? SubStr(path, 5) : path
}

; Разбор JSON с места at: {…} и […] — объекты (списки с 1), true — 1, false и null — пусто.
; Не ComObjCreate("htmlfile"): в первый раз после запуска Windows он думает несколько секунд.
RustyFilesJson(ByRef text, ByRef at) {
    at := RegExMatch(text, "\S", sign, at)
    if (sign = "{" || sign = "[") {
        value := {}, number := 0, last := sign = "{" ? "}" : "]", at += 1
        while (at := RegExMatch(text, "[^\s,:]", sign, at)) {
            if (sign = last) {
                at += 1
                break
            }
            key := last = "}" ? RustyFilesJson(text, at) : ++number
            at := RegExMatch(text, "[^\s:]", sign, at)
            value[key] := RustyFilesJson(text, at)
        }
        return value
    }
    if (sign != """") {
        at := RegExMatch(text, "[^\s,\]}]+", word, at) + StrLen(word)
        return word = "true" ? 1 : word = "false" || word = "null" ? "" : word
    }
    at := RegExMatch(text, "s)""((?:[^""\\]++|\\.)*+)""", string, at) + StrLen(string)
    if !InStr(string1, "\")
        return string1
    slash := Chr(1), string1 := StrReplace(string1, "\\", slash)
    while RegExMatch(string1, "\\u([0-9a-fA-F]{4})", code)
        string1 := StrReplace(string1, code, Chr("0x" . code1))
    string1 := StrReplace(StrReplace(StrReplace(string1, "\""", """"), "\/", "/"), "\t", A_Tab)
    return StrReplace(StrReplace(StrReplace(string1, "\n", "`n"), "\r", "`r"), slash, "\")
}
