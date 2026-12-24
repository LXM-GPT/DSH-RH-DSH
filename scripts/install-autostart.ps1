# Register or remove a per-user Windows scheduled task that keeps the complete
# DSH Docker Compose stack in deploy/dsh running. Run deploy/dsh/init-env.ps1 first.
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -WithVllm
#   powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Uninstall
param(
    [switch]$WithVllm,
    [switch]$Uninstall,
    [switch]$NoStart,
    [string]$TaskName = "DSH-RH-API"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$deployDir = Join-Path $root "deploy\dsh"
$envFile = Join-Path $deployDir ".env"
$runner = Join-Path $PSScriptRoot "run-dsh-compose.ps1"

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed the logon task '$TaskName'. Running containers are untouched; stop them with 'docker compose --profile gpu down' in deploy\dsh." -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path -LiteralPath $runner)) {
    throw "Runner not found: $runner"
}
if (-not (Test-Path -LiteralPath $envFile)) {
    throw "Missing $envFile. Run deploy\dsh\init-env.ps1 (or create the .env from .env.example) first."
}

$powerShellExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`""
if ($WithVllm) {
    $arguments += " -WithVllm"
}

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $powerShellExe -Argument $arguments -WorkingDirectory $root
$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
# Each tick runs an idempotent `docker compose up -d`, so a missing service or
# stopped container is recovered within a minute. IgnoreNew skips overlapping
# runs while a previous tick is still waiting for Docker Desktop.
$watchdogTrigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) `
    -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($logonTrigger, $watchdogTrigger) -Settings $settings `
    -Principal $principal -Description "DSH-RH full Docker Compose stack: start after logon and ensure it stays up every minute (hidden window)" -Force | Out-Null
Write-Host "Registered logon task '$TaskName' for $currentUser (full Compose stack, one-minute self-check)." -ForegroundColor Green

if ($NoStart) {
    exit 0
}

$apiPort = "8001"
foreach ($line in Get-Content -LiteralPath $envFile) {
    if ($line -match '^\s*DSH_API_PORT\s*=\s*(.*?)\s*$') {
        $candidate = $Matches[1].Trim().Trim('"').Trim("'")
        if ($candidate -match '^\d+$') { $apiPort = $candidate }
        break
    }
}

Start-ScheduledTask -TaskName $TaskName
$healthy = $false
for ($i = 0; $i -lt 90; $i++) {
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:${apiPort}/health" -TimeoutSec 2
        $healthy = $true
        break
    } catch {
        Start-Sleep -Seconds 1
    }
}

if ($healthy) {
    Write-Host "DSH Compose stack is ready: http://127.0.0.1:${apiPort}/docs (hidden background task)." -ForegroundColor Green
} else {
    Write-Warning "Task started, but DSH-API /health did not pass within 90 seconds. Check deploy\dsh\logs\."
    exit 1
}
