"""RLS 收口：Outbox / 审计 / 幂等表纳入数据库边界

- outbox_events 增加 owner_principal_id：事件按主体隔离，投递只触达自己的事件；
- audit_events 查询受 RLS 约束：非 audit:read 令牌只能看到自己产生的审计；
- 审计链取上一条哈希改走 SECURITY DEFINER 函数，避免 RLS 截断全局链；
- idempotency_records 按主体隔离；未使用的 worker_jobs 收回应用角色权限。

Revision ID: 0016_rls_hardening
Revises: 0015_api_tokens
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision = "0016_rls_hardening"
down_revision = "0015_api_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- outbox：归属与隔离 -------------------------------------------------
    op.execute(
        "ALTER TABLE dsh.outbox_events ADD COLUMN IF NOT EXISTS owner_principal_id uuid "
        "REFERENCES dsh.principals(principal_id)"
    )

    # 历史事件尽量从聚合对象反推归属
    op.execute(
        """
        UPDATE dsh.outbox_events e
        SET owner_principal_id = s.owner_principal_id
        FROM dsh.memory_spaces s
        WHERE e.owner_principal_id IS NULL
          AND e.aggregate_kind = 'SPACE'
          AND e.aggregate_id = s.space_id
        """
    )
    op.execute(
        """
        UPDATE dsh.outbox_events e
        SET owner_principal_id = o.owner_principal_id
        FROM dsh.memory_objects o
        WHERE e.owner_principal_id IS NULL
          AND e.aggregate_kind = 'OBJECT'
          AND e.aggregate_id = o.object_id
        """
    )
    op.execute(
        """
        UPDATE dsh.outbox_events e
        SET owner_principal_id = g.grantor_principal_id
        FROM dsh.share_grants g
        WHERE e.owner_principal_id IS NULL
          AND e.aggregate_kind = 'GRANT'
          AND e.aggregate_id = g.grant_id
        """
    )
    op.execute(
        """
        UPDATE dsh.outbox_events e
        SET owner_principal_id = r.requester_principal_id
        FROM dsh.deletion_requests r
        WHERE e.owner_principal_id IS NULL
          AND e.aggregate_kind = 'DELETION'
          AND e.aggregate_id = r.request_id
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_outbox_owner ON dsh.outbox_events(owner_principal_id)"
    )
    op.execute("ALTER TABLE dsh.outbox_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.outbox_events FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY outbox_owner_read ON dsh.outbox_events
        FOR SELECT USING (owner_principal_id = dsh.current_principal())
        """
    )
    op.execute(
        """
        CREATE POLICY outbox_owner_insert ON dsh.outbox_events
        FOR INSERT WITH CHECK (
            owner_principal_id = dsh.current_principal()
            OR dsh.current_principal() IS NULL
        )
        """
    )
    op.execute(
        """
        CREATE POLICY outbox_owner_update ON dsh.outbox_events
        FOR UPDATE USING (owner_principal_id = dsh.current_principal())
        WITH CHECK (owner_principal_id = dsh.current_principal())
        """
    )

    # ---- 审计：全局链读取函数 + 查询隔离 -----------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.last_audit_hash() RETURNS text
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT entry_hash FROM dsh.audit_events ORDER BY chain_seq DESC LIMIT 1
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION dsh.last_audit_hash() TO dsh_app")

    op.execute("ALTER TABLE dsh.audit_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.audit_events FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY audit_append ON dsh.audit_events
        FOR INSERT WITH CHECK (true)
        """
    )
    op.execute(
        """
        CREATE POLICY audit_read ON dsh.audit_events
        FOR SELECT USING (
            actor_principal_id = dsh.current_principal()
            OR dsh.has_scope('audit:read')
        )
        """
    )

    # ---- 幂等记录：按主体隔离 ------------------------------------------------
    op.execute("ALTER TABLE dsh.idempotency_records ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.idempotency_records FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY idempotency_owner ON dsh.idempotency_records
        FOR ALL USING (principal_id = dsh.current_principal())
        WITH CHECK (principal_id = dsh.current_principal())
        """
    )

    # ---- 未使用的内部表收回应用角色权限 -------------------------------------
    op.execute("REVOKE ALL ON dsh.worker_jobs FROM dsh_app")


def downgrade() -> None:
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.worker_jobs TO dsh_app")
    op.execute("DROP POLICY IF EXISTS idempotency_owner ON dsh.idempotency_records")
    op.execute("ALTER TABLE dsh.idempotency_records NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.idempotency_records DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS audit_read ON dsh.audit_events")
    op.execute("DROP POLICY IF EXISTS audit_append ON dsh.audit_events")
    op.execute("ALTER TABLE dsh.audit_events NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.audit_events DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS dsh.last_audit_hash()")
    op.execute("DROP POLICY IF EXISTS outbox_owner_update ON dsh.outbox_events")
    op.execute("DROP POLICY IF EXISTS outbox_owner_insert ON dsh.outbox_events")
    op.execute("DROP POLICY IF EXISTS outbox_owner_read ON dsh.outbox_events")
    op.execute("ALTER TABLE dsh.outbox_events NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.outbox_events DISABLE ROW LEVEL SECURITY")
    op.execute("DROP INDEX IF EXISTS dsh.ix_outbox_owner")
    op.execute("ALTER TABLE dsh.outbox_events DROP COLUMN IF EXISTS owner_principal_id")
