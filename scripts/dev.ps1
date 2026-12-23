# 本地一键启动：基础设施 + 迁移 + 两个后端 + 两个前端
param(
    [switch]$SkipCompose,
    [switch]$SkipWeb,
    [switch]$WithVllm
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $SkipCompose) {
    Write-Host "[1/4] 启动 Postgres / Redis / RabbitMQ / MinIO / Temporal / OTel ..." -ForegroundColor Cyan
    $composeArgs = @("-f", "infra/compose/docker-compose.yml")
    if ($WithVllm) {
        Write-Host "      同时启动 vLLM（BAAI/bge-m3，需要 NVIDIA GPU）..." -ForegroundColor Cyan
        $composeArgs += @("--profile", "gpu")
    }
    docker compose @composeArgs up -d
    Start-Sleep -Seconds 8

    # 测试库（老数据卷不会重跑 init 脚本，这里做幂等补齐）
    foreach ($db in @("dsh_test", "picko_test")) {
        $exists = docker exec dsh-rh-postgres psql -U dsh -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'"
        if (-not $exists) {
            docker exec dsh-rh-postgres psql -U dsh -d postgres -c "CREATE DATABASE $db OWNER dsh" | Out-Null
            docker exec dsh-rh-postgres psql -U dsh -d postgres -c "GRANT CONNECT ON DATABASE $db TO dsh_app" | Out-Null
            docker exec dsh-rh-postgres psql -U dsh -d $db -c "CREATE EXTENSION IF NOT EXISTS vector" | Out-Null
            docker exec dsh-rh-postgres psql -U dsh -d $db -c "CREATE EXTENSION IF NOT EXISTS pg_trgm" | Out-Null
            Write-Host "已创建测试库 $db" -ForegroundColor DarkGray
        }
    }
}

Write-Host "[2/4] 执行数据库迁移 ..." -ForegroundColor Cyan
Push-Location apps/dsh-api
& .\.venv\Scripts\python.exe -m alembic upgrade head
Pop-Location
Push-Location apps/picko-api
& .\.venv\Scripts\python.exe -m alembic upgrade head
Pop-Location

Write-Host "[3/4] 启动后端 (8001 / 8002) ..." -ForegroundColor Cyan
Start-Process -FilePath "powershell" -ArgumentList "-NoExit", "-Command", "cd '$root\apps\dsh-api'; .\.venv\Scripts\python.exe -m uvicorn dsh_api.main:app --app-dir src --host 0.0.0.0 --port 8001 --reload"
Start-Process -FilePath "powershell" -ArgumentList "-NoExit", "-Command", "cd '$root\apps\picko-api'; .\.venv\Scripts\python.exe -m uvicorn picko_api.main:app --app-dir src --host 0.0.0.0 --port 8002 --reload"

if (-not $SkipWeb) {
    Write-Host "[4/4] 启动前端 (3000 / 3001) ..." -ForegroundColor Cyan
    Start-Process -FilePath "powershell" -ArgumentList "-NoExit", "-Command", "cd '$root'; pnpm --filter @dsh-rh/dsh-web dev"
    Start-Process -FilePath "powershell" -ArgumentList "-NoExit", "-Command", "cd '$root'; pnpm --filter @dsh-rh/picko-web dev"
}

Write-Host ""
Write-Host "DSH 控制台   http://localhost:3000   (API 8001 /docs)" -ForegroundColor Green
Write-Host "Picko 控制台 http://localhost:3001   (API 8002 /docs)" -ForegroundColor Green
Write-Host "Temporal UI  http://localhost:8080   MinIO http://localhost:9001" -ForegroundColor Green
if (-not $WithVllm) {
    Write-Host "未启动 vLLM；需要向量检索时运行：docker compose -f infra/compose/docker-compose.yml --profile gpu up -d vllm" -ForegroundColor Yellow
}
