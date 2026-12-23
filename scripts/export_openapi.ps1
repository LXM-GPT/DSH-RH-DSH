# 导出两个后端的 OpenAPI 快照到 packages/contracts/openapi
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

$target = Join-Path $root "packages\contracts\openapi"
New-Item -ItemType Directory -Force -Path $target | Out-Null

Push-Location (Join-Path $root "apps\dsh-api")
& .\.venv\Scripts\python.exe -c "import json, pathlib; from dsh_api.main import app; pathlib.Path(r'$target\dsh.json').write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding='utf-8'); print('dsh openapi ok')"
Pop-Location

Push-Location (Join-Path $root "apps\picko-api")
& .\.venv\Scripts\python.exe -c "import json, pathlib; from picko_api.main import app; pathlib.Path(r'$target\picko.json').write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding='utf-8'); print('picko openapi ok')"
Pop-Location

Write-Host "接口合同已输出到 $target" -ForegroundColor Green
