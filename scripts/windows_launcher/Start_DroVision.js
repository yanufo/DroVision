var shell = new ActiveXObject("WScript.Shell");
var fso = new ActiveXObject("Scripting.FileSystemObject");
var folder = fso.GetParentFolderName(WScript.ScriptFullName);
var script = fso.BuildPath(folder, "Start_DroVision.ps1");

try {
    // RemoteSigned applies to this PowerShell process only; IT policy still wins.
    var command = 'powershell.exe -NoProfile -NonInteractive -STA -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + script + '"';
    var exitCode = shell.Run(command, 0, true);
    if (exitCode === 1) {
        shell.Popup("The loading screen could not start. Check that both launcher files are together and that PowerShell scripts are permitted by your Windows or IT policy.", 0, "DroVision", 16);
    }
} catch (error) {
    shell.Popup("Unable to start DroVision: " + error.message, 0, "DroVision", 16);
}
