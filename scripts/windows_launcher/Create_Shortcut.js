// Creates the DroVision shortcut on the Desktop and in the Start menu.
// It points to the launcher in this folder: run it again if the folder moves.
var shell = new ActiveXObject("WScript.Shell");
var fso = new ActiveXObject("Scripting.FileSystemObject");
var folder = fso.GetParentFolderName(WScript.ScriptFullName);
var launcher = fso.BuildPath(folder, "Start_DroVision.js");
var needed = ["Start_DroVision.js", "Start_DroVision.ps1", "DroVision.ico"];

try {
    for (var i = 0; i < needed.length; i++) {
        if (!fso.FileExists(fso.BuildPath(folder, needed[i]))) {
            throw new Error(needed[i] + " is missing from " + folder);
        }
    }
    var places = [shell.SpecialFolders("Desktop"), shell.SpecialFolders("Programs")];
    for (var j = 0; j < places.length; j++) {
        var link = shell.CreateShortcut(fso.BuildPath(places[j], "DroVision.lnk"));
        link.TargetPath = shell.ExpandEnvironmentStrings("%WINDIR%\\System32\\wscript.exe");
        link.Arguments = '"' + launcher + '"';
        link.WorkingDirectory = folder;
        link.IconLocation = fso.BuildPath(folder, "DroVision.ico") + ",0";
        link.Description = "Start DroVision";
        link.Save();
    }
    shell.Popup("DroVision shortcut created on the Desktop and in the Start menu.", 0, "DroVision", 64);
} catch (error) {
    shell.Popup("Could not create the shortcut: " + error.message, 0, "DroVision", 16);
}
