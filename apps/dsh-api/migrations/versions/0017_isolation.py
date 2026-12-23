"""多账号/多 Agent 隔离收口

- 人类账号之间默认互不可见，只能看到自己与本人名下 Agent；
- Agent 只能看到自己与归属人类；
- 审计事件只对“行为人本人 / 其人类所有者”可见，全局链校验走专用函数；
- API Token 只对“本人 / 其人类所有者”可见与可写；
- 组织空间不再对所有人类隐式可读，改为显式成员/授权。

Revision ID: 0017_isolation
Revises: 0016_rls_hardening
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision = "0017_isolation"
down_revision = "0016_rls_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 当前主体可管理的目标：自己，或自己名下的 Agent/Persona
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.can_manage_principal(p_target uuid)
        RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT dsh.current_principal() IS NOT NULL
               AND (
                   p_target = dsh.current_principal()
                   OR EXISTS (
                       SELECT 1 FROM dsh.agent_owners o
                       WHERE o.agent_principal_id = p_target
                         AND o.owner_principal_id = dsh.current_principal()
                   )
               )
        $$
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION dsh.can_manage_principal(uuid) TO dsh_app"
    )

    # 当前主体可见的目标：自己、自己名下的 Agent，或（当前是 Agent 时的）归属人类
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.is_principal_visible(p_target uuid)
        RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT dsh.current_principal() IS NOT NULL
               AND (
                   p_target = dsh.current_principal()
                   OR EXISTS (
                       SELECT 1 FROM dsh.agent_owners o
                       WHERE o.agent_principal_id = p_target
                         AND o.owner_principal_id = dsh.current_principal()
                   )
                   OR EXISTS (
                       SELECT 1 FROM dsh.agent_owners o
                       WHERE o.agent_principal_id = dsh.current_principal()
                         AND o.owner_principal_id = p_target
                   )
               )
        $$
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION dsh.is_principal_visible(uuid) TO dsh_app"
    )

    # 审计事件可见性：本人动作，或人类所有者查看自己 Agent 的动作
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.audit_actor_visible(p_actor uuid)
        RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT dsh.current_principal() IS NOT NULL
               AND (
                   p_actor = dsh.current_principal()
                   OR EXISTS (
                       SELECT 1 FROM dsh.agent_owners o
                       WHERE o.agent_principal_id = p_actor
                         AND o.owner_principal_id = dsh.current_principal()
                   )
               )
        $$
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION dsh.audit_actor_visible(uuid) TO dsh_app"
    )

    op.execute("DROP POLICY IF EXISTS audit_read ON dsh.audit_events")
    op.execute(
        """
        CREATE POLICY audit_read ON dsh.audit_events
        FOR SELECT USING (dsh.audit_actor_visible(actor_principal_id))
        """
    )

    # 全局审计链校验只返回聚合结果，不把其他账号的 payload 暴露给调用方
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.audit_chain_rows()
        RETURNS TABLE (
            event_type text,
            subject_kind text,
            subject_id uuid,
            payload jsonb,
            prev_hash text,
            entry_hash text
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT event_type, subject_kind, subject_id, payload, prev_hash, entry_hash
            FROM dsh.audit_events
            ORDER BY chain_seq
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION dsh.audit_chain_rows() TO dsh_app")

    # API Token 只能由本人或名下 Agent 的所有者操作
    op.execute("DROP POLICY IF EXISTS api_tokens_owner ON dsh.api_tokens")
    op.execute(
        """
        CREATE POLICY api_tokens_owner ON dsh.api_tokens
        FOR ALL
        USING (dsh.can_manage_principal(principal_id))
        WITH CHECK (dsh.can_manage_principal(principal_id))
        """
    )

    # 组织空间默认隔离：跨人类/跨 Agent 读取必须走显式成员或 ShareGrant
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.can_read_space(p_space uuid)
        RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM dsh.memory_spaces s
                WHERE s.space_id = p_space
                  AND s.status <> 'DELETED'
                  AND (
                      s.owner_principal_id = dsh.current_principal()
                      OR EXISTS (
                          SELECT 1 FROM dsh.space_memberships m
                          WHERE m.space_id = s.space_id
                            AND m.principal_id = dsh.current_principal()
                      )
                      OR dsh.has_grant('SPACE', s.space_id, 'READ')
                  )
            )
        $$
        """
    )


def downgrade() -> None:
    # 恢复 0013 的 can_read_space（组织空间对非 Agent/PERSONA 隐式可读）
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.can_read_space(p_space uuid)
        RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1 FROM dsh.memory_spaces s
                WHERE s.space_id = p_space
                  AND s.status <> 'DELETED'
                  AND (
                      s.owner_principal_id = dsh.current_principal()
                      OR EXISTS (
                          SELECT 1 FROM dsh.space_memberships m
                          WHERE m.space_id = s.space_id
                            AND m.principal_id = dsh.current_principal()
                      )
                      OR dsh.has_grant('SPACE', s.space_id, 'READ')
                      OR (
                          s.space_type = 'ORGANIZATION'
                          AND NOT EXISTS (
                              SELECT 1 FROM dsh.principals p
                              WHERE p.principal_id = dsh.current_principal()
                                AND p.principal_type IN ('AGENT', 'PERSONA')
                          )
                      )
                  )
            )
        $$
        """
    )
    op.execute("DROP POLICY IF EXISTS api_tokens_owner ON dsh.api_tokens")
    op.execute(
        """
        CREATE POLICY api_tokens_owner ON dsh.api_tokens
        FOR ALL
        USING (
            principal_id = dsh.current_principal()
            OR dsh.has_scope('memory:admin')
        )
        WITH CHECK (
            principal_id = dsh.current_principal()
            OR dsh.has_scope('memory:admin')
        )
        """
    )
    op.execute("DROP FUNCTION IF EXISTS dsh.audit_chain_rows()")
    op.execute("DROP POLICY IF EXISTS audit_read ON dsh.audit_events")
    op.execute(
        """
        CREATE POLICY audit_read ON dsh.audit_events
        FOR SELECT USING (
            actor_principal_id = dsh.current_principal()
            OR dsh.has_scope('audit:read')
        )
        """
    )
    op.execute("DROP FUNCTION IF EXISTS dsh.audit_actor_visible(uuid)")
    op.execute("DROP FUNCTION IF EXISTS dsh.is_principal_visible(uuid)")
    op.execute("DROP FUNCTION IF EXISTS dsh.can_manage_principal(uuid)")
