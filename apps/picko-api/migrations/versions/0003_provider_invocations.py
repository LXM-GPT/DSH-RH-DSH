"""P2/P3/P17 模型调用链：Provider 配额与调用计量

Provider 增加月度 token 配额与单价；新增调用记录表，支撑调用日志、成本统计与成功率。
探活只验证连通性，真正的模型调用走 `/v1/providers/{id}/invoke`。

Revision ID: 0003_provider_invocations
Revises: 0002_tool_runtime
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op

revision = "0003_provider_invocations"
down_revision = "0002_tool_runtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS monthly_token_limit bigint")
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS cost_per_1k_prompt numeric(10,6)")
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS cost_per_1k_completion numeric(10,6)")
    op.execute("ALTER TABLE picko.providers ADD COLUMN IF NOT EXISTS default_model text")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS picko.provider_invocations (
            invocation_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            provider_id       uuid NOT NULL REFERENCES picko.providers(provider_id) ON DELETE CASCADE,
            user_id           uuid NOT NULL,
            model             text NOT NULL,
            status            text NOT NULL CHECK (status IN ('SUCCESS','FAILED')),
            prompt_tokens     int NOT NULL DEFAULT 0,
            completion_tokens int NOT NULL DEFAULT 0,
            total_tokens      int NOT NULL DEFAULT 0,
            cost_usd          numeric(12,6) NOT NULL DEFAULT 0,
            latency_ms        int NOT NULL DEFAULT 0,
            error             text,
            request_excerpt   text,
            created_at        timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_provider_invocations_provider "
        "ON picko.provider_invocations(provider_id, created_at DESC)"
    )
    op.execute("GRANT SELECT, INSERT ON picko.provider_invocations TO dsh_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS picko.provider_invocations")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS monthly_token_limit")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS cost_per_1k_prompt")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS cost_per_1k_completion")
    op.execute("ALTER TABLE picko.providers DROP COLUMN IF EXISTS default_model")
