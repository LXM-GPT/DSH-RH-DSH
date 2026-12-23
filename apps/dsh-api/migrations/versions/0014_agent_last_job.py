"""观察室补充：最近一次整理任务的明细

Revision ID: 0014_agent_last_job
Revises: 0013_agent_isolation
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op

revision = "0014_agent_last_job"
down_revision = "0013_agent_isolation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.agent_last_job(p_agent uuid) RETURNS jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
        DECLARE
            result jsonb;
        BEGIN
            IF NOT dsh.agent_visible(p_agent) THEN
                RETURN NULL;
            END IF;
            SELECT jsonb_build_object(
                'job_id', j.job_id,
                'status', j.status,
                'summary', j.summary,
                'started_at', j.started_at,
                'finished_at', j.finished_at
            ) INTO result
            FROM dsh.agent_memory_jobs j
            WHERE j.agent_principal_id = p_agent AND j.status = 'COMPLETED'
            ORDER BY j.finished_at DESC NULLS LAST
            LIMIT 1;
            RETURN result;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS dsh.agent_last_job(uuid)")
