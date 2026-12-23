#!/bin/sh
set -eu

# 单实例部署：每次启动先执行到最新 head 的迁移（已是最新时是幂等的）。
# 用 python -m 保证工作目录 /app 在 sys.path 中，迁移版本可导入 migrations.sql_runner。
python -m alembic -c alembic.ini upgrade head

exec python -m uvicorn dsh_api.main:app --host 0.0.0.0 --port 8001
