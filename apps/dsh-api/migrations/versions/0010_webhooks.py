"""Webhook 订阅与投递（C3.5/C3.6）

把 outbox_events 从"只落库"变成可投递：订阅按主体隔离，投递记录逐条留存，
失败按指数退避重试，成功才把事件标记为 PUBLISHED。

Revision ID: 0010_webhooks
Revises: 0009_object_collections
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op

revision = "0010_webhooks"
down_revision = "0009_object_collections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.webhook_subscriptions (
            subscription_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            name               text NOT NULL,
            target_url         text NOT NULL,
            secret             text,
            event_types        text[] NOT NULL DEFAULT ARRAY[]::text[],
            status             text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
            created_at         timestamptz NOT NULL DEFAULT now(),
            last_delivery_at   timestamptz,
            last_status        int,
            last_error         text
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_webhook_subscriptions_name
        ON dsh.webhook_subscriptions(owner_principal_id, lower(name))
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.webhook_deliveries (
            delivery_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            subscription_id uuid NOT NULL REFERENCES dsh.webhook_subscriptions(subscription_id) ON DELETE CASCADE,
            event_id        uuid NOT NULL REFERENCES dsh.outbox_events(event_id) ON DELETE CASCADE,
            event_type      text NOT NULL,
            status          text NOT NULL CHECK (status IN ('DELIVERED','FAILED')),
            response_status int,
            attempts        int NOT NULL DEFAULT 1,
            error           text,
            created_at      timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_webhook_deliveries_sub "
        "ON dsh.webhook_deliveries(subscription_id, created_at DESC)"
    )

    op.execute("ALTER TABLE dsh.webhook_subscriptions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.webhook_subscriptions FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY webhook_subscriptions_owner ON dsh.webhook_subscriptions
        FOR ALL USING (owner_principal_id = dsh.current_principal())
        WITH CHECK (owner_principal_id = dsh.current_principal())
        """
    )
    op.execute("ALTER TABLE dsh.webhook_deliveries ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.webhook_deliveries FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY webhook_deliveries_owner ON dsh.webhook_deliveries
        FOR ALL
        USING (EXISTS (
            SELECT 1 FROM dsh.webhook_subscriptions s
            WHERE s.subscription_id = webhook_deliveries.subscription_id
              AND s.owner_principal_id = dsh.current_principal()
        ))
        WITH CHECK (EXISTS (
            SELECT 1 FROM dsh.webhook_subscriptions s
            WHERE s.subscription_id = webhook_deliveries.subscription_id
              AND s.owner_principal_id = dsh.current_principal()
        ))
        """
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.webhook_subscriptions TO dsh_app")
    op.execute("GRANT SELECT, INSERT ON dsh.webhook_deliveries TO dsh_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dsh.webhook_deliveries")
    op.execute("DROP TABLE IF EXISTS dsh.webhook_subscriptions")
