param(
    [string]$Path = (Join-Path $PSScriptRoot ".env"),
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if ((Test-Path -LiteralPath $Path) -and -not $Force) {
    throw "目标 .env 已存在：$Path。如需覆盖请加 -Force。"
}

function New-RandomHex {
    return [guid]::NewGuid().ToString("N")
}

$templatePath = Join-Path $PSScriptRoot ".env.example"
if (-not (Test-Path -LiteralPath $templatePath)) {
    throw "找不到模板：$templatePath"
}

$content = [IO.File]::ReadAllText($templatePath, [Text.Encoding]::UTF8)
$values = [ordered]@{
    DSH_DB_PASSWORD = "dshdb_" + (New-RandomHex)
    DSH_APP_DB_PASSWORD = "dshapp_" + (New-RandomHex)
    DSH_JWT_SECRET = (New-RandomHex) + (New-RandomHex)
    DSH_BOOTSTRAP_SECRET = "boot_" + (New-RandomHex)
}

foreach ($key in $values.Keys) {
    $pattern = "(?m)^" + [regex]::Escape($key) + "=.*$"
    $replacement = $key + "=" + $values[$key]
    $content = [regex]::Replace($content, $pattern, $replacement)
}

$parent = Split-Path -Parent $Path
if ($parent -and -not (Test-Path -LiteralPath $parent)) {
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
}

[IO.File]::WriteAllText($Path, $content, (New-Object System.Text.UTF8Encoding($false)))
Write-Output "已生成 $Path（随机密码与密钥已写入，不会打印）。请妥善保管这个文件。"
