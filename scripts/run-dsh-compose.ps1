# Ensure the full DSH Docker Compose stack in deploy/dsh is running.
# Used by the optional Windows logon scheduled task; can also be run manually.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\run-dsh-compose.ps1 -WithVllm
param(
    [switch]$WithVllm,
    [switch]$SkipDockerStart,
    [int]$WaitDockerSeconds = 360
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$deployDir = Join-Path $root "deploy\dsh"
$envFile = Join-Path $deployDir ".env"
$logDir = Join-Path $deployDir "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$launcherLog = Join-Path $logDir "compose-launcher.log"
$composeOut = Join-Path $logDir "compose-up.out.log"
$composeErr = Join-Path $logDir "compose-up.err.log"

function Write-LauncherLog([string]$Message) {
    Add-Content -Encoding UTF8 -Path $launcherLog -Value ("[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message)
}

function Get-EnvSetting([string]$Name, [string]$Default) {
    foreach ($line in Get-Content -LiteralPath $envFile -ErrorAction Stop) {
        if ($line -match ("^\s*" + [regex]::Escape($Name) + "\s*=\s*(.*?)\s*$")) {
            $value = $Matches[1].Trim().Trim('"').Trim("'")
            if (-not [string]::IsNullOrWhiteSpace($value)) { return $value }
            break
        }
    }
    return $Default
}

function Test-DockerReady {
    & docker info 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

if (-not (Test-Path -LiteralPath $envFile)) {
    Write-LauncherLog "Missing deploy/dsh/.env. Run deploy/dsh/init-env.ps1 first."
    exit 1
}

$apiPort = Get-EnvSetting "DSH_API_PORT" "8001"
$apiBind = Get-EnvSetting "DSH_API_BIND_IP" "127.0.0.1"
$probeHost = $apiBind
if ($probeHost -in @("0.0.0.0", "::", "[::]")) { $probeHost = "127.0.0.1" }

$docker = Get-Command docker -ErrorAction SilentlyContinue
if (-not $docker) {
    Write-LauncherLog "docker command not found; cannot start the DSH Compose stack."
    exit 1
}

$dockerReady = Test-DockerReady
if (-not $dockerReady) {
    Write-LauncherLog "Docker engine is not ready."
    if (-not $SkipDockerStart) {
        $dockerDesktopCandidates = @(
            (Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe"),
            (Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe")
        )
        $dockerDesktop = $dockerDesktopCandidates |
            Where-Object { $_ -and (Test-Path -LiteralPath $_) } |
            Select-Object -First 1
        if ($dockerDesktop) {
            Write-LauncherLog "Starting Docker Desktop: $dockerDesktop"
            # Do not let a parent Electron/Node context force an Electron app to start as plain Node.
            Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
            Start-Process -FilePath $dockerDesktop -WindowStyle Minimized | Out-Null
        } else {
            Write-LauncherLog "Docker Desktop was not found in the usual install locations."
        }
    }
    $attempts = [Math]::Max(1, [int]($WaitDockerSeconds / 3))
    for ($i = 0; $i -lt $attempts; $i++) {
        Start-Sleep -Seconds 3
        if (Test-DockerReady) {
            $dockerReady = $true
            break
        }
        if (($i % 20) -eq 19) {
            Write-LauncherLog "Still waiting for Docker engine ($(($i + 1) * 3) seconds elapsed)..."
        }
    }
}
if (-not $dockerReady) {
    Write-LauncherLog "Docker engine is not ready after $WaitDockerSeconds seconds; giving up this start."
    exit 1
}

Write-LauncherLog "Ensuring DSH Compose stack is up (WithVllm=$WithVllm)."
$composeArgs = @("compose")
if ($WithVllm) {
    $composeArgs += @("--profile", "gpu")
}
$composeArgs += @("up", "-d")

$compose = Start-Process -FilePath $docker.Source -ArgumentList $composeArgs -WorkingDirectory $deployDir `
    -RedirectStandardOutput $composeOut -RedirectStandardError $composeErr `
    -NoNewWindow -PassThru -Wait
if ($compose.ExitCode -ne 0) {
    Write-LauncherLog "docker compose up failed (exit $($compose.ExitCode)); see compose-up.err.log."
    exit 1
}

$healthy = $false
for ($i = 0; $i -lt 90; $i++) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "http://${probeHost}:${apiPort}/health" -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $healthy = $true
            break
        }
    } catch {
        # The API container may still be starting; retry until the deadline.
    }
    Start-Sleep -Seconds 1
}
if (-not $healthy) {
    Write-LauncherLog "Compose up completed, but DSH-API health check failed at http://${probeHost}:${apiPort}/health."
    exit 1
}

Write-LauncherLog "DSH Compose stack is up; API health OK at http://${probeHost}:${apiPort}/health."
exit 0
