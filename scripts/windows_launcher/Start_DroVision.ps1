# DroVision silent launcher for Windows PowerShell 5.1 and WSL2.
# This checks existing auto-start services; it does not start/stop containers.
$ErrorActionPreference = 'Stop'
$appUrl = 'http://localhost:8501'
$healthUrl = $appUrl + '/_stcore/health'
$startupTimeoutSeconds = 180
$browser = 'msedge.exe'
# Waits for every container of this Docker Compose project (name: in docker-compose.yml).
$composeProject = 'drovision'
# WSL distribution that runs Docker. Empty uses the default one (wsl -l -v shows it).
$wslDistro = ''
$wsl = Join-Path $env:WINDIR 'System32\wsl.exe'
$logDirectory = Join-Path $env:LOCALAPPDATA 'DroVision'
$logPath = Join-Path $logDirectory 'launcher.log'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

# Prevent duplicate loading windows if the shortcut is clicked twice.
$mutex = [System.Threading.Mutex]::new($false, 'Local\DroVisionStartup')
$ownsMutex = $false
try {
    $ownsMutex = $mutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
    $ownsMutex = $true
}
if (-not $ownsMutex) { $mutex.Dispose(); exit 0 }

# Record only startup messages and container names/statuses for troubleshooting.
function Write-LauncherLog([string]$message) {
    try {
        [void][System.IO.Directory]::CreateDirectory($logDirectory)
        Add-Content -LiteralPath $logPath -Value ('{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $message)
    } catch {}
}
try {
    [void][System.IO.Directory]::CreateDirectory($logDirectory)
    Set-Content -LiteralPath $logPath -Value 'DroVision launcher v3'
} catch {}

$script:cancelled = $false
$script:closing = $false
$script:form = [System.Windows.Forms.Form]::new()
$form.Text = 'DroVision'
$form.ClientSize = [System.Drawing.Size]::new(530, 295)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.TopMost = $true
$form.BackColor = [System.Drawing.Color]::FromArgb(14, 24, 42)
$form.ForeColor = [System.Drawing.Color]::White
$form.Font = [System.Drawing.Font]::new('Segoe UI', [single]10)
$iconPath = Join-Path $PSScriptRoot 'DroVision.ico'
if (Test-Path -LiteralPath $iconPath) {
    try { $form.Icon = [System.Drawing.Icon]::new($iconPath) } catch {}
}

$heading = [System.Windows.Forms.Label]::new()
$heading.Text = 'Starting DroVision'
$heading.Font = [System.Drawing.Font]::new('Segoe UI', [single]20, [System.Drawing.FontStyle]::Bold)
$heading.SetBounds(24, 20, 480, 42)
$form.Controls.Add($heading)

$state = [System.Windows.Forms.Label]::new()
$state.Text = 'Preparing the backend...'
$state.ForeColor = [System.Drawing.Color]::FromArgb(111, 228, 234)
$state.Font = [System.Drawing.Font]::new('Segoe UI', [single]11, [System.Drawing.FontStyle]::Bold)
$state.SetBounds(25, 75, 480, 25)
$form.Controls.Add($state)

$progress = [System.Windows.Forms.ProgressBar]::new()
$progress.Style = 'Marquee'
$progress.MarqueeAnimationSpeed = 25
$progress.SetBounds(25, 109, 480, 10)
$form.Controls.Add($progress)

$detail = [System.Windows.Forms.Label]::new()
$detail.Text = 'Please wait. The application will open automatically when it is ready.'
$detail.ForeColor = [System.Drawing.Color]::FromArgb(194, 208, 225)
$detail.SetBounds(25, 134, 480, 99)
$form.Controls.Add($detail)

$elapsedLabel = [System.Windows.Forms.Label]::new()
$elapsedLabel.ForeColor = $detail.ForeColor
$elapsedLabel.SetBounds(25, 254, 330, 22)
$form.Controls.Add($elapsedLabel)

$cancelButton = [System.Windows.Forms.Button]::new()
$cancelButton.Text = 'Cancel'
$cancelButton.FlatStyle = 'Flat'
$cancelButton.SetBounds(411, 245, 94, 32)
$cancelButton.Add_Click({ $script:cancelled = $true })
$form.Controls.Add($cancelButton)
$form.Add_FormClosing({
    param($sender, $evt)
    if (-not $script:closing) {
        $script:cancelled = $true
        $evt.Cancel = $true
    }
})

$timer = [System.Diagnostics.Stopwatch]::StartNew()

function Pump-UI {
    if ($script:cancelled) { throw [System.OperationCanceledException]::new() }
    $elapsedLabel.Text = ('Elapsed: {0}s  |  Timeout: {1}s' -f [int]$timer.Elapsed.TotalSeconds, $startupTimeoutSeconds)
    [System.Windows.Forms.Application]::DoEvents()
    if ($script:cancelled) { throw [System.OperationCanceledException]::new() }
}

function Update-Status([string]$title, [string]$description) {
    $state.Text = $title
    $detail.Text = $description
    Pump-UI
}

function Pause-Responsive([int]$ms) {
    $until = [DateTime]::UtcNow.AddMilliseconds($ms)
    while ([DateTime]::UtcNow -lt $until) {
        Pump-UI
        Start-Sleep -Milliseconds 100
    }
}

function New-WslProcess([string]$arguments, [bool]$capture) {
    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $wsl
    if ($wslDistro) { $arguments = "-d `"$wslDistro`" $arguments" }
    $startInfo.Arguments = $arguments
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $capture
    $startInfo.RedirectStandardError = $capture
    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $startInfo
    [void]$process.Start()
    return $process
}

function Run-Wsl([string]$arguments) {
    $process = New-WslProcess $arguments $true
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $until = [DateTime]::UtcNow.AddSeconds(10)
        while (-not $process.HasExited) {
            Pump-UI
            if ([DateTime]::UtcNow -ge $until -or $timer.Elapsed.TotalSeconds -ge $startupTimeoutSeconds) {
                return [pscustomobject]@{ OK = $false; Out = ''; Error = 'WSL command timed out.' }
            }
            Start-Sleep -Milliseconds 100
        }
        $process.WaitForExit()
        return [pscustomobject]@{ OK = ($process.ExitCode -eq 0); Out = $stdout.Result; Error = $stderr.Result }
    } finally {
        # Only stop this short-lived probe if it is still running.
        if (-not $process.HasExited) {
            try { $process.Kill() } catch {}
        }
        $process.Dispose()
    }
}

function Test-WebApp {
    $request = [System.Net.HttpWebRequest]::Create($healthUrl)
    $request.Method = 'GET'
    $request.Proxy = $null
    $request.Timeout = 2000
    $request.ReadWriteTimeout = 2000
    $request.AllowAutoRedirect = $false
    try {
        $response = $request.GetResponse()
        try { return ([int]$response.StatusCode -eq 200) }
        finally { $response.Close() }
    } catch { return $false }
}

$exitCode = 0
$lastProblem = 'Docker is not ready.'
try {
    $form.Show()
    Pump-UI

    if ($composeProject -notmatch '^[a-z0-9][a-z0-9_-]*$') {
        throw "Invalid Docker Compose project name: $composeProject"
    }

    Update-Status 'Starting WSL...' 'Starting Ubuntu and its existing Docker services in the background.'
    # flock is part of standard Ubuntu. It avoids adding another keepalive on every launch.
    # This hidden foreground Linux process keeps WSL running after the splash closes.
    $keeper = New-WslProcess '--exec flock -n /tmp/drovision-windows-launcher.lock sleep infinity' $false
    $keeper.Dispose()

    $ready = $false
    while ($timer.Elapsed.TotalSeconds -lt $startupTimeoutSeconds) {
        Update-Status 'Checking Docker and DroVision containers...' ('Checking the containers of the "{0}" Docker Compose project.' -f $composeProject)
        # Read a compact, delimiter-separated status list instead of parsing
        # the full docker inspect JSON in Windows PowerShell 5.1.
        # Only the project's service containers: not one-off "docker compose run" ones.
        $listing = Run-Wsl ('--exec docker ps -a --filter label=com.docker.compose.project={0} --filter label=com.docker.compose.oneoff=False --format "{{{{.Names}}}}|{{{{.State}}}}|{{{{.Status}}}}"' -f $composeProject)
        if (-not $listing.OK) {
            $lastProblem = 'Docker status command failed: ' + ([string]$listing.Error).Trim()
            Write-LauncherLog $lastProblem
            Update-Status 'Waiting for Docker...' $lastProblem
            Pause-Responsive 2000
            continue
        }
        $raw = ([string]$listing.Out) -replace '\x00', ''
        Write-LauncherLog ("Docker status output:" + [Environment]::NewLine + $raw.Trim())

        $byName = @{}
        foreach ($line in ($raw -split '\r?\n')) {
            $parts = $line.Trim().TrimStart([char]0xFEFF) -split '\|', 3
            if ($parts.Count -ne 3) { continue }
            $name = $parts[0].Trim()
            if ($name -notmatch '^[A-Za-z0-9][A-Za-z0-9_.-]*$') { continue }
            $byName[$name] = [pscustomobject]@{
                State = $parts[1].Trim()
                Status = $parts[2].Trim()
            }
        }
        if ($byName.Count -eq 0 -and $raw.Trim()) {
            $lastProblem = 'Docker returned output, but the launcher could not interpret the container status lines.'
            Write-LauncherLog $lastProblem
            Update-Status 'Could not read container statuses...' $lastProblem
            Pause-Responsive 2000
            continue
        }

        if ($byName.Count -eq 0) {
            $lastProblem = "No containers of the Docker Compose project '$composeProject' were found. Was DroVision installed with docker compose up -d?"
            Write-LauncherLog $lastProblem
            Update-Status 'DroVision containers not found...' $lastProblem
            Pause-Responsive 3000
            continue
        }

        $pending = @()
        foreach ($name in @($byName.Keys | Sort-Object)) {
            $s = $byName[$name]
            if ($s.State -ne 'running') {
                $pending += "$name : $($s.Status)"
            } elseif ($s.Status -match '\((?:unhealthy|health:\s*starting|starting)\)') {
                $pending += "$name : $($s.Status)"
            }
        }

        if ($pending.Count -gt 0) {
            $lastProblem = $pending -join [Environment]::NewLine
            Write-LauncherLog ("Pending containers:" + [Environment]::NewLine + $lastProblem)
            $visible = @($pending | Select-Object -First 4)
            if ($pending.Count -gt 4) { $visible += ('... and {0} more' -f ($pending.Count - 4)) }
            Update-Status ('Waiting for {0} of {1} containers...' -f $pending.Count, $byName.Count) ($visible -join [Environment]::NewLine)
            Pause-Responsive 3000
            continue
        }

        Update-Status 'Checking DroVision web application...' 'All DroVision containers are running and configured health checks have passed. Waiting for the web app.'
        if (Test-WebApp) {
            $ready = $true
            break
        }
        $lastProblem = "DroVision did not return HTTP 200 from $healthUrl."
        Write-LauncherLog $lastProblem
        Pause-Responsive 2000
    }

    if (-not $ready) {
        throw "DroVision was not ready within $startupTimeoutSeconds seconds.`r`n`r`nStill waiting for:`r`n$lastProblem`r`n`r`nThe backend was left running for troubleshooting."
    }

    Write-LauncherLog 'All configured container and web checks passed.'
    Update-Status 'Opening DroVision...' 'The application is ready.' 
    $shell = New-Object -ComObject WScript.Shell
    [void]$shell.Run("$browser --app=$appUrl", 1, $false)
} catch [System.OperationCanceledException] {
    $exitCode = 2
} catch {
    $exitCode = 2
    Write-LauncherLog $_.Exception.Message
    [void][System.Windows.Forms.MessageBox]::Show($form, ($_.Exception.Message + "`r`n`r`nDiagnostic log: $logPath"), 'DroVision could not start', 'OK', 'Warning')
} finally {
    $script:closing = $true
    $form.Close()
    $form.Dispose()
    if ($ownsMutex) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
exit $exitCode
