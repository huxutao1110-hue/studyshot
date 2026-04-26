Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

root = fso.GetParentFolderName(WScript.ScriptFullName)

sh.Run """" & root & "\scripts\backend_hidden_target.bat" & """", 0, False
WScript.Sleep 3500
sh.Run """" & root & "\scripts\desktop_hidden_target.bat" & """", 0, False
