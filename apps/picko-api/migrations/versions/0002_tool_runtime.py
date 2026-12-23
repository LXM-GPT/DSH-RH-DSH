"""P11 工具运行时与 P2 Provider 探活

工具增加可执行配置（LOCAL handler / HTTP URL / MCP endpoint），调用记录补充
输出、耗时、失败原因与安全判定；Provider 增加可用性探活结果字段。

Revision ID: 0002_tool_runtime
Revises: 0001_initial
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0002_tool_runtime"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE picko.tools ADD COLUMN IF NOT EXISTS config jsonb NOT NULL DEFAULT '{}'::jsonb")

    op.execute("ALTER TABLE picko.tool_invocations ADD COLUMN IF NOT EXISTS output jsonb")
    op.execute("ALTER TABLE picko.tool_invocations ADD COLUMN IF NOT EXISTS latency_ms int")
    op.execute("ALTER TABLE picko.tool_invocations ADD COLUMN IF NOT EXISTS error_message text")
    op.execute("ALTER TABLE picko.tool_invocations ADD COLUMN IF NOT EXISTS safety_verdict text")
    op.execute("ALTER TABLE picko.tool_invocations ADD COLUMN IF NOT EXISTS request_id text")

    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS last_probe_status text")
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS last_probe_latency_ms int")
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS last_probe_error text")
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS last_probe_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS last_probe_at")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS last_probe_error")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS last_probe_latency_ms")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS last_probe_status")
    op.execute("ALTER TABLE picko.tool_invocations DROP COLUMN IF EXISTS request_id")
    op.execute("ALTER TABLE picko.tool_invocations DROP COLUMN IF EXISTS safety_verdict")
    op.execute("ALTER TABLE picko.tool_invocations DROP COLUMN IF EXISTS error_message")
    op.execute("ALTER TABLE picko.tool_invocations DROP COLUMN IF EXISTS latency_ms")
    op.execute("ALTER TABLE picko.tool_invocations DROP COLUMN IF EXISTS output")
    op.execute("ALTER TABLE picko.tools DROP COLUMN IF EXISTS config")
