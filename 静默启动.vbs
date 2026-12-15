Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("Wscript.Shell")
projectDir = fso.GetParentFolderName(WScript.ScriptFullName)
ws.CurrentDirectory = projectDir

If fso.FileExists(projectDir & "\.venv\Scripts\pythonw.exe") Then
    ws.Run """" & projectDir & "\.venv\Scripts\pythonw.exe"" app.py", 0, False
Else
    ws.Run "pythonw.exe app.py", 0, False
End If
