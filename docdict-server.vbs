' Run the local server with NO visible console window.
' The last argument is True so wscript waits for the child: the scheduled task
' then stays "Running" instead of flipping to "Ready" (otherwise the
' every-minute trigger would keep spawning more copies).
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "cmd /c serve.bat", 0, True
