' Hidden launch wrapper for scripts\run-dsh-compose.ps1.
' Run by Windows Task Scheduler through wscript.exe. wscript is a GUI-subsystem
' process, so no console window is created and no black frame flashes once a minute.
Option Explicit

Dim shell, fso, scriptDir, ps1, powershell, command, i, extra
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = fso.BuildPath(scriptDir, "run-dsh-compose.ps1")
powershell = shell.ExpandEnvironmentStrings("%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe")

extra = ""
For i = 0 To WScript.Arguments.Count - 1
    extra = extra & " """ & Replace(WScript.Arguments(i), """", "\""") & """"
Next

command = """" & powershell & """ -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & ps1 & """" & extra
' 0 = SW_HIDE, True = wait for PowerShell to exit and pass its exit code back to Task Scheduler.
WScript.Quit shell.Run(command, 0, True)
