# 后台常驻运行 DSH-API（8001）。由 Windows 登录计划任务调用，也可以手动运行。
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8001,
    [switch]$WithVllm,
    [switch]$SkipInfra
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$logDir = Join-Path $root "apps\dsh-api\data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$launcherLog = Join-Path $logDir "launcher-$Port.log"
$outLog = Join-Path $logDir "api-$Port.out.log"
$errLog = Join-Path $logDir "api-$Port.err.log"
$migrateOut = Join-Path $logDir "migrate-$Port.out.log"
$migrateErr = Join-Path $logDir "migrate-$Port.err.log"
$composeOut = Join-Path $logDir "compose-$Port.out.log"
$composeErr = Join-Path $logDir "compose-$Port.err.log"

function Write-LauncherLog([string]$Message) {
    Add-Content -Encoding UTF8 -Path $launcherLog -Value ("[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message)
}

$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($existing) {
    Write-LauncherLog "DSH-API already listening on port $Port (PID $($existing.OwningProcess)); launcher exits."
    exit 0
}

Write-LauncherLog "Launcher started. BindHost=$BindHost Port=$Port WithVllm=$WithVllm SkipInfra=$SkipInfra"

if (-not $SkipInfra) {
    $docker = Get-Command docker -ErrorAction SilentlyContinue
    if (-not $docker) {
        Write-LauncherLog "docker command not found; cannot start postgres/vllm."
        exit 1
    }

    $dockerReady = $false
    $dockerDesktop = $null
    & docker info 2>$null | Out-Null
    $dockerReady = ($LASTEXITCODE -eq 0)
    if (-not $dockerReady) {
        $dockerDesktopCandidates = @(
            (Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe"),
            (Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe")
        )
        $dockerDesktop = $dockerDesktopCandidates |
            Where-Object { $_ -and (Test-Path -LiteralPath $_) } |
            Select-Object -First 1
        if ($dockerDesktop) {
            Write-LauncherLog "Docker engine is not ready; starting Docker Desktop: $dockerDesktop"
            # Docker Desktop is an Electron app. Do not let a parent Electron/Node
            # context force it to start as a plain Node process.
            Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
            Start-Process -FilePath $dockerDesktop -WindowStyle Minimized | Out-Null
        } else {
            Write-LauncherLog "Docker engine is not ready and Docker Desktop was not found in the usual install locations."
        }
    }
    for ($i = 0; $i -lt 120; $i++) {
        & docker info 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $dockerReady = $true
            break
        }
        if ($i -eq 0 -and -not $dockerDesktop) {
            Write-LauncherLog "Waiting for Docker Desktop (up to 6 minutes)..."
        } elseif ($i -eq 0) {
            Write-LauncherLog "Waiting for Docker engine (up to 6 minutes)..."
        } elseif ($i -gt 0 -and ($i % 20) -eq 0) {
            Write-LauncherLog "Still waiting for Docker engine ($($i * 3) seconds elapsed)..."
        }
        Start-Sleep -Seconds 3
    }
    if (-not $dockerReady) {
        Write-LauncherLog "Docker Desktop is not ready after 6 minutes; giving up this start."
        exit 1
    }

    $composeArgs = @("compose", "-f", "infra/compose/docker-compose.yml")
    $services = @("postgres")
    if ($WithVllm) {
        $composeArgs += @("--profile", "gpu")
        $services += @("vllm")
    }
    $composeArgs += @("up", "-d") + $services

    $compose = Start-Process -FilePath $docker.Source -ArgumentList $composeArgs -WorkingDirectory $root `
        -RedirectStandardOutput $composeOut -RedirectStandardError $composeErr `
        -NoNewWindow -PassThru -Wait
    if ($compose.ExitCode -ne 0) {
        Write-LauncherLog "docker compose up failed (exit $($compose.ExitCode)); see compose-$Port.err.log."
        exit 1
    }

    $pgHealthy = $false
    for ($i = 0; $i -lt 60; $i++) {
        $state = & docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' dsh-rh-postgres 2>$null |
            Select-Object -First 1
        if ($state -eq "healthy") {
            $pgHealthy = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $pgHealthy) {
        Write-LauncherLog "Postgres did not become healthy within 120 seconds."
        exit 1
    }
}

$apiDir = Join-Path $root "apps\dsh-api"
$python = Join-Path $apiDir ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-LauncherLog "Python venv not found: $python"
    exit 1
}

$migrate = Start-Process -FilePath $python -ArgumentList @("-m", "alembic", "upgrade", "head") `
    -WorkingDirectory $apiDir -RedirectStandardOutput $migrateOut -RedirectStandardError $migrateErr `
    -NoNewWindow -PassThru -Wait
if ($migrate.ExitCode -ne 0) {
    Write-LauncherLog "alembic upgrade head failed (exit $($migrate.ExitCode)); see migrate-$Port.err.log."
    exit 1
}

Write-LauncherLog "Starting DSH-API at http://${BindHost}:$Port"
$api = Start-Process -FilePath $python `
    -ArgumentList @("-m", "uvicorn", "dsh_api.main:app", "--app-dir", "src", "--host", $BindHost, "--port", "$Port") `
    -WorkingDirectory $apiDir -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
    -NoNewWindow -PassThru

Write-LauncherLog "DSH-API process started (PID $($api.Id)). Waiting for it to exit..."
$api.WaitForExit()
Write-LauncherLog "DSH-API exited with code $($api.ExitCode)."
exit $api.ExitCode
