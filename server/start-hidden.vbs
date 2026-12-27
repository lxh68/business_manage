Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
py = fso.GetParentFolderName(base) & "\.venv\Scripts\python.exe"
ws.CurrentDirectory = base
' 先起守护进程 supervisor.py，由它拉起并在异常退出后自动重启 uvicorn
ws.Run """" & py & """ """ & base & "\supervisor.py""", 0, False
