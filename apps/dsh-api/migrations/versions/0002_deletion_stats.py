"""删除范围核对函数

Revision ID: 0002_deletion_stats
Revises: 0001_initial
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0002_deletion_stats"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.deletion_scope_stats(p_kind text, p_id uuid)
        RETURNS TABLE (
            live_objects bigint,
            segments bigint,
            embeddings bigint,
            unscrubbed_versions bigint,
            space_status text
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            WITH scope AS (
                SELECT o.object_id
                FROM dsh.memory_objects o
                WHERE (p_kind = 'OBJECT' AND o.object_id = p_id)
                   OR (p_kind = 'SPACE' AND o.space_id = p_id)
            )
            SELECT
                (SELECT count(*) FROM dsh.memory_objects o
                  WHERE o.object_id IN (SELECT object_id FROM scope)
                    AND o.status IN ('ACTIVE','ARCHIVED')),
                (SELECT count(*) FROM dsh.retrieval_segments s
                  WHERE s.object_id IN (SELECT object_id FROM scope)),
                (SELECT count(*) FROM dsh.embedding_records e
                  WHERE e.object_id IN (SELECT object_id FROM scope)),
                (SELECT count(*) FROM dsh.memory_object_versions v
                  WHERE v.object_id IN (SELECT object_id FROM scope)
                    AND v.content_text <> ''),
                (SELECT status FROM dsh.memory_spaces
                  WHERE space_id = p_id AND p_kind = 'SPACE')
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION dsh.deletion_scope_stats(text, uuid) TO dsh_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS dsh.deletion_scope_stats(text, uuid)")
