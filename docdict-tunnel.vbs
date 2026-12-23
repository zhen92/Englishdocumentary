' Run the public tunnel with NO visible console window.
' The last argument is True so wscript waits for the child and the scheduled
' task stays "Running".
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "cmd /c .venv\Scripts\python.exe tunnel.py > data\tunnel_stdout.log 2>&1", 0, True
