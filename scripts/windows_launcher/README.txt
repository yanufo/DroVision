DroVision Windows launcher
==========================

A desktop shortcut that starts DroVision's backend in WSL, shows a loading
window until it is ready, then opens DroVision in Edge app mode.

Files (keep them together in one folder, e.g. C:\DroVision):
  Create_Shortcut.js   Run once: creates the DroVision shortcut on the Desktop
                       and in the Start menu, pointing to this folder.
  Start_DroVision.js   What the shortcut runs. Starts the .ps1 without a window.
  Start_DroVision.ps1  The loading window and the checks.
  DroVision.ico        Icon.

Setup: copy this folder to Windows and double-click Create_Shortcut.js. If the
folder is moved later, run Create_Shortcut.js again from the new place.

What it checks, for up to 3 minutes:
  1. Starts the WSL distribution in the background and keeps it running.
  2. Docker answers.
  3. Every container of the "drovision" Docker Compose project is running and
     its health check, if it has one, has passed.
  4. http://localhost:8501/_stcore/health answers.
It does not start or stop containers: they start by themselves with WSL.

Settings, at the top of Start_DroVision.ps1:
  $appUrl, $startupTimeoutSeconds, $browser
  $composeProject  Must match "name:" in docker-compose.yml.
  $wslDistro       Empty uses the default WSL distribution. Set it, e.g. to
                   'Ubuntu', if Docker runs in another one (see wsl -l -v).

If it fails, the message names what it was waiting for. Details:
  %LOCALAPPDATA%\DroVision\launcher.log

Cancel stops waiting only. Closing Edge leaves the backend running, so a
processing job is not interrupted.

No PowerShell execution policy is changed. If Windows blocks the scripts
because they were downloaded, use Properties > Unblock, if your IT policy
allows it.
