"""Agent 隔离收紧：组织空间不再对 Agent 默认开放

人类可以在 ORGANIZATION 空间里协作；Agent 只有在被显式加为成员或获得
SPACE 授权时才可读取，确保“AI 不能直接看人类用户的记忆”。

Revision ID: 0013_agent_isolation
Revises: 0012_agent_observatory
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op

revision = "0013_agent_isolation"
down_revision = "0012_agent_observatory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.can_read_space(p_space uuid) RETURNS boolean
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


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.can_read_space(p_space uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM dsh.memory_spaces s
                WHERE s.space_id = p_space
                  AND s.status <> 'DELETED'
                  AND (
                      s.owner_principal_id = dsh.current_principal()
                      OR s.space_type = 'ORGANIZATION'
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
