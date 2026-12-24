# 注册/移除当前用户的 Windows 登录计划任务：登录后自动启动 DSH-API 8001。
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -WithVllm
#   powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Uninstall
param(
    [switch]$WithVllm,
    [switch]$Uninstall,
    [switch]$NoStart,
    [string]$TaskName = "DSH-RH-API",
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8001
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "run-dsh-api.ps1"

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "已移除登录自启动任务 '$TaskName'。已经运行的 DSH-API 进程不会被杀掉；重启后不再自动启动。" -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path $runner)) {
    throw "找不到启动脚本：$runner"
}

$powerShellExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`" -BindHost $BindHost -Port $Port"
if ($WithVllm) {
    $arguments += " -WithVllm"
}

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $powerShellExe -Argument $arguments -WorkingDirectory $root
$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
# 每分钟自检一次：run-dsh-api.ps1 发现 8001 已在监听会立即退出；任务实例随 API 退出而结束，
# 因此 API 异常退出后最多约一分钟会被重新拉起。MultipleInstances=IgnoreNew 避免健康时重复启动。
$watchdogTrigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) `
    -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($logonTrigger, $watchdogTrigger) -Settings $settings `
    -Principal $principal -Description "DSH-RH API 8001：登录后自动启动，每分钟自检拉起（隐藏窗口）" -Force | Out-Null
Write-Host "已注册登录自启动任务 '$TaskName'（当前用户：$currentUser；每分钟自检）。" -ForegroundColor Green

if ($NoStart) {
    exit 0
}

Start-ScheduledTask -TaskName $TaskName
$healthy = $false
$probeHost = $BindHost
if ($probeHost -eq "0.0.0.0") { $probeHost = "127.0.0.1" }
for ($i = 0; $i -lt 90; $i++) {
    try {
        $null = Invoke-RestMethod -Uri "http://${probeHost}:$Port/health" -TimeoutSec 2
        $healthy = $true
        break
    } catch {
        Start-Sleep -Seconds 1
    }
}

if ($healthy) {
    Write-Host "DSH-API 已就绪：http://${probeHost}:$Port/docs（隐藏后台运行）。" -ForegroundColor Green
} else {
    Write-Warning "已启动计划任务，但 90 秒内 /health 未通过。请检查 apps\dsh-api\data\logs\ 下的日志。"
}
