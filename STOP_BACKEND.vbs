Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

root = fso.GetParentFolderName(WScript.ScriptFullName)

sh.Run """" & root & "\scripts\stop_backend_hidden_target.bat" & """", 0, False
MsgBox "StudyShot backend stop command has been sent. Close the desktop UI window manually if it is still open.", 64, "StudyShot"
