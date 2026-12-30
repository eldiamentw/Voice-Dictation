#Requires AutoHotkey v2.0
#SingleInstance Force

; ============================================================================
; Configuration (change TOGGLE_HOTKEY to any AutoHotkey v2 hotkey, e.g. "F8", "^!v")
; ============================================================================
TOGGLE_HOTKEY  := "F9"
SERVER_URL     := "http://127.0.0.1:8765/toggle"
HEALTH_URL     := "http://127.0.0.1:8765/health"
SHUTDOWN_URL   := "http://127.0.0.1:8765/shutdown"
PASTE_DELAY_MS := 450
SERVER_START_TIMEOUT_MS := 180000

global g_isRecording := false
global g_isBusy      := false

A_TrayMenu.Add()
A_TrayMenu.Add("Stop Voice Server Now (Free GPU)", StopVoiceServerNow)

Hotkey(TOGGLE_HOTKEY, ToggleDictation)

ToggleDictation(*) {
    global g_isBusy

    if (g_isBusy) {
        return
    }
    g_isBusy := true
    try {
        DoToggle()
    } finally {
        g_isBusy := false
    }
}

DoToggle() {
    global g_isRecording

    ; Cancel any pending auto-hide timer from an earlier error/info tooltip.
    SetTimer(ClearToolTip, 0)

    if (!g_isRecording && !HasMicrophone()) {
        ShowTempToolTip("No microphone detected. Connect a mic and press " TOGGLE_HOTKEY ".", 2500)
        return
    }

    if (g_isRecording) {
        ToolTip("Transcribing...")
    }

    http := SendToggleRequest()
    if (!IsObject(http)) {
        if (g_isRecording) {
            g_isRecording := false
            ShowTempToolTip("Dictation server stopped unexpectedly.", 3000)
            return
        }

        if (!EnsureServerRunning()) {
            g_isRecording := false
            return
        }

        http := SendToggleRequest()
        if (!IsObject(http)) {
            g_isRecording := false
            ShowTempToolTip("Dictation server did not respond after startup.", 3000)
            return
        }
    }

    if (http.Status = 409) {
        ShowTempToolTip("Still transcribing previous clip...", 1500)
        return
    }

    if (http.Status < 200 || http.Status >= 300) {
        g_isRecording := false
        detail := ExtractJsonString(DecodeResponseUtf8(http), "detail")
        if (detail != "") {
            ShowTempToolTip(detail, 3000)
        } else {
            ShowTempToolTip("Dictation server error (HTTP " http.Status ").", 3000)
        }
        return
    }

    responseText := DecodeResponseUtf8(http)
    status := ExtractJsonString(responseText, "status")

    if (status = "recording") {
        g_isRecording := true
        ToolTip("Listening...")
    } else if (status = "done") {
        g_isRecording := false
        ToolTip()
        detectedLang := ExtractJsonString(responseText, "language")
        dictated := ExtractJsonString(responseText, "text")
        if (dictated != "") {
            PastePreservingClipboard(dictated)
            langLabel := FormatLanguageLabel(detectedLang)
            if (langLabel != "") {
                ShowTempToolTip(langLabel, 900)
            }
        } else {
            ShowTempToolTip("No speech detected.", 1500)
        }
    } else {
        g_isRecording := false
        ShowTempToolTip("Unexpected server response.", 2500)
    }
}

HasMicrophone() {
    return DllCall("winmm\waveInGetNumDevs", "UInt") > 0
}

SendToggleRequest() {
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.SetTimeouts(1000, 1000, 5000, 600000)
        http.Open("POST", SERVER_URL, false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-Dictation", "1")
        http.Send()
        return http
    } catch {
        return ""
    }
}

DecodeResponseUtf8(http) {
    try {
        stream := ComObject("ADODB.Stream")
        stream.Type := 1  ; adTypeBinary
        stream.Open()
        stream.Write(http.ResponseBody)
        stream.Position := 0
        stream.Type := 2  ; adTypeText
        stream.Charset := "utf-8"
        text := stream.ReadText()
        stream.Close()
        return text
    } catch {
        return http.ResponseText
    }
}

FormatLanguageLabel(langCode) {
    switch StrLower(langCode) {
        case "bn": return "Bangla"
        case "en": return "English"
        default:   return langCode != "" ? StrUpper(langCode) : ""
    }
}

IsServerHealthy() {
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.SetTimeouts(500, 500, 1000, 1000)
        http.Open("GET", HEALTH_URL, false)
        http.Send()
        return http.Status = 200
    } catch {
        return false
    }
}

StopVoiceServerNow(*) {
    global g_isRecording, g_isBusy
    g_isRecording := false
    g_isBusy := false
    SetTimer(ClearToolTip, 0)
    ToolTip()

    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.SetTimeouts(500, 500, 1000, 3000)
        http.Open("POST", SHUTDOWN_URL, false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-Dictation", "1")
        http.Send()
        if (http.Status >= 200 && http.Status < 300) {
            ShowTempToolTip("Voice server stopped (GPU freed).", 2000)
            return
        }
    } catch {
    }
    ShowTempToolTip("Voice server is already stopped.", 1800)
}

FindServerPid() {
    try {
        wmi := ComObject("WbemScripting.SWbemLocator").ConnectServer()
        procs := wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE (Name = 'python.exe' OR Name = 'pythonw.exe') AND CommandLine LIKE '%server.py%'")
        for proc in procs {
            return Integer(proc.ProcessId)
        }
    } catch {
    }
    return 0
}

EnsureServerRunning() {
    pythonwExe := A_ScriptDir "\.venv\Scripts\pythonw.exe"
    serverPy   := A_ScriptDir "\server.py"

    if (!FileExist(pythonwExe) || !FileExist(serverPy)) {
        ShowTempToolTip("Setup incomplete. Run start.bat once to create .venv.", 3500)
        return false
    }

    pid := FindServerPid()
    if (pid) {
        ToolTip("Voice engine is still starting...")
    } else {
        ToolTip("Starting voice engine...")
        try {
            Run('"' pythonwExe '" "' serverPy '"', A_ScriptDir, "Hide", &pid)
        } catch {
            ShowTempToolTip("Failed to launch dictation server.", 3000)
            return false
        }
    }

    deadline := A_TickCount + SERVER_START_TIMEOUT_MS
    while (A_TickCount < deadline) {
        if (IsServerHealthy()) {
            return true
        }
        if (pid && !ProcessExist(pid)) {
            if (IsServerHealthy()) {
                return true
            }
            ShowTempToolTip("Dictation server exited during startup. Check server.log.", 3500)
            return false
        }
        Sleep(400)
    }

    ShowTempToolTip("Dictation server is still loading. Try again in a moment.", 3500)
    return false
}

PastePreservingClipboard(text) {
    savedClipboard := ""
    hasSaved := false
    try {
        savedClipboard := ClipboardAll()
        hasSaved := true
    } catch {
        hasSaved := false
    }

    try {
        A_Clipboard := ""
        A_Clipboard := text
        if !ClipWait(1) {
            ShowTempToolTip("Failed to copy transcribed text to clipboard.", 2500)
            return
        }
        Send("^v")
        Sleep(PASTE_DELAY_MS)
    } catch {
        ShowTempToolTip("Failed to paste transcribed text.", 2500)
    } finally {
        if (hasSaved) {
            try {
                if (A_Clipboard == text) {
                    A_Clipboard := savedClipboard
                }
            } catch {
            }
        }
        savedClipboard := ""
    }
}

ShowTempToolTip(message, durationMs := 2000) {
    ToolTip(message)
    SetTimer(ClearToolTip, -durationMs)
}

ClearToolTip() {
    ToolTip()
}

; Extracts and unescapes a string value for a given JSON key.
ExtractJsonString(jsonStr, key) {
    needle := '"' key '"'
    pos := InStr(jsonStr, needle)
    if (!pos) {
        return ""
    }

    pos += StrLen(needle)
    len := StrLen(jsonStr)

    ; Skip whitespace and colon
    while (pos <= len) {
        ch := SubStr(jsonStr, pos, 1)
        if (ch = ":") {
            pos++
            break
        }
        pos++
    }

    ; Skip whitespace before opening quote
    while (pos <= len) {
        ch := SubStr(jsonStr, pos, 1)
        if (ch != " " && ch != "`t" && ch != "`r" && ch != "`n") {
            break
        }
        pos++
    }

    if (pos > len || SubStr(jsonStr, pos, 1) != '"') {
        return ""
    }
    pos++  ; Move past opening quote

    out := ""
    while (pos <= len) {
        ch := SubStr(jsonStr, pos, 1)
        if (ch = '"') {
            return out
        }
        if (ch = "\") {
            pos++
            if (pos > len) {
                break
            }
            esc := SubStr(jsonStr, pos, 1)
            switch esc {
                case '"':  out .= '"'
                case "\":  out .= "\"
                case "/":  out .= "/"
                case "n":  out .= "`n"
                case "r":  out .= "`r"
                case "t":  out .= "`t"
                case "b":  out .= "`b"
                case "f":  out .= "`f"
                case "u":
                    hex := SubStr(jsonStr, pos + 1, 4)
                    if (StrLen(hex) = 4) {
                        out .= Chr(Integer("0x" hex))
                        pos += 4
                    }
                default:   out .= esc
            }
        } else {
            out .= ch
        }
        pos++
    }
    return out
}
