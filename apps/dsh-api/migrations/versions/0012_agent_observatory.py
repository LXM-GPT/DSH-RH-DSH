"""AI 记忆观察室（Agent Observatory）

- `agent_owners`：记录 Agent 主体的人类归属（首次接入授权时建立）。
- `agent_memory_jobs`：Agent 记忆整理任务，用于展示“最近整理完成时间”。
- `agent_observatory` / `agent_memory_map` / `agent_object_preview`：
  SECURITY DEFINER 聚合函数，仅向 Agent 的 owner（或 Agent 自己）返回**元数据**，
  不返回正文；正文读取仍由 `can_read_object` + 授权决定。

Revision ID: 0012_agent_observatory
Revises: 0011_canvas
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op

revision = "0012_agent_observatory"
down_revision = "0011_canvas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.agent_owners (
            agent_principal_id uuid PRIMARY KEY
                REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            owner_principal_id uuid NOT NULL
                REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            created_at         timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_agent_owners_owner ON dsh.agent_owners(owner_principal_id)"
    )
    op.execute("ALTER TABLE dsh.agent_owners ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.agent_owners FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY agent_owners_scope ON dsh.agent_owners
        FOR ALL
        USING (
            owner_principal_id = dsh.current_principal()
            OR agent_principal_id = dsh.current_principal()
        )
        WITH CHECK (owner_principal_id = dsh.current_principal())
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.agent_owners TO dsh_app")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.agent_memory_jobs (
            job_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            agent_principal_id uuid NOT NULL
                REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            kind               text NOT NULL DEFAULT 'ORGANIZE',
            status             text NOT NULL DEFAULT 'COMPLETED'
                CHECK (status IN ('RUNNING','COMPLETED','FAILED')),
            summary            jsonb NOT NULL DEFAULT '{}'::jsonb,
            started_at         timestamptz NOT NULL DEFAULT now(),
            finished_at        timestamptz,
            created_by         uuid REFERENCES dsh.principals(principal_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_agent_jobs_agent ON dsh.agent_memory_jobs(agent_principal_id, finished_at DESC)"
    )
    op.execute("ALTER TABLE dsh.agent_memory_jobs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.agent_memory_jobs FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY agent_jobs_scope ON dsh.agent_memory_jobs
        FOR ALL
        USING (
            agent_principal_id = dsh.current_principal()
            OR EXISTS (
                SELECT 1 FROM dsh.agent_owners o
                WHERE o.agent_principal_id = agent_memory_jobs.agent_principal_id
                  AND o.owner_principal_id = dsh.current_principal()
            )
        )
        WITH CHECK (
            agent_principal_id = dsh.current_principal()
            OR EXISTS (
                SELECT 1 FROM dsh.agent_owners o
                WHERE o.agent_principal_id = agent_memory_jobs.agent_principal_id
                  AND o.owner_principal_id = dsh.current_principal()
            )
        )
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.agent_memory_jobs TO dsh_app")

    # ------------------------------------------------------------------
    # 观察室聚合（只返回计数/时间/分类，不返回正文）
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.agent_visible(p_agent uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            SELECT p_agent = dsh.current_principal()
                OR EXISTS (
                    SELECT 1 FROM dsh.agent_owners o
                    WHERE o.agent_principal_id = p_agent
                      AND o.owner_principal_id = dsh.current_principal()
                )
        $$
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.agent_observatory(p_agent uuid) RETURNS jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
        DECLARE
            result jsonb;
        BEGIN
            IF NOT dsh.agent_visible(p_agent) THEN
                RETURN jsonb_build_object('authorized', false);
            END IF;

            WITH spaces AS (
                SELECT space_id FROM dsh.memory_spaces
                WHERE owner_principal_id = p_agent AND status <> 'DELETED'
            ), objs AS (
                SELECT o.* FROM dsh.memory_objects o
                JOIN spaces s ON s.space_id = o.space_id
                WHERE o.status <> 'PURGED'
            ), cats AS (
                SELECT object_type AS object_type, count(*) AS count
                FROM objs GROUP BY object_type
            ), grants AS (
                SELECT g.* FROM dsh.share_grants g
                WHERE g.grantor_principal_id = p_agent
                   OR EXISTS (SELECT 1 FROM objs o WHERE o.object_id = g.resource_id)
                   OR EXISTS (SELECT 1 FROM spaces s WHERE s.space_id = g.resource_id)
                ORDER BY g.created_at DESC
                LIMIT 8
            )
            SELECT jsonb_build_object(
                'authorized', true,
                'agent_id', p_agent,
                'display_name', (SELECT display_name FROM dsh.principals WHERE principal_id = p_agent),
                'principal_status', (SELECT status FROM dsh.principals WHERE principal_id = p_agent),
                'owner_since', (SELECT created_at FROM dsh.agent_owners WHERE agent_principal_id = p_agent),
                'space_count', (SELECT count(*) FROM spaces),
                'object_count', (SELECT count(*) FROM objs),
                'daily_count', (SELECT count(*) FROM objs WHERE 'daily' = ANY(tags)),
                'relation_count', (
                    SELECT count(*) FROM dsh.memory_relations r
                    WHERE r.status = 'ACTIVE'
                      AND EXISTS (SELECT 1 FROM objs a WHERE a.object_id = r.from_object_id)
                      AND EXISTS (SELECT 1 FROM objs b WHERE b.object_id = r.to_object_id)
                ),
                'last_updated_at', (SELECT max(updated_at) FROM objs),
                'last_organized_at', (
                    SELECT max(finished_at) FROM dsh.agent_memory_jobs j
                    WHERE j.agent_principal_id = p_agent AND j.status = 'COMPLETED'
                ),
                'categories', (
                    SELECT coalesce(jsonb_agg(jsonb_build_object('object_type', object_type, 'count', count)
                                             ORDER BY count DESC), '[]'::jsonb)
                    FROM cats
                ),
                'share_grant_count', (
                    SELECT count(*) FROM dsh.share_grants g
                    WHERE g.grantor_principal_id = p_agent AND g.status = 'ACTIVE'
                ),
                'recent_grants', (
                    SELECT coalesce(jsonb_agg(jsonb_build_object(
                        'grant_id', g.grant_id,
                        'resource_kind', g.resource_kind,
                        'resource_title', coalesce(o.title, sp.name),
                        'grantee_principal_id', g.grantee_principal_id,
                        'permissions', g.permissions,
                        'status', g.status,
                        'created_at', g.created_at,
                        'expires_at', g.expires_at
                    ) ORDER BY g.created_at DESC), '[]'::jsonb)
                    FROM grants g
                    LEFT JOIN dsh.memory_objects o
                           ON g.resource_kind = 'OBJECT' AND o.object_id = g.resource_id
                    LEFT JOIN dsh.memory_spaces sp
                           ON g.resource_kind = 'SPACE' AND sp.space_id = g.resource_id
                )
            ) INTO result;
            RETURN result;
        END
        $$
        """
    )

    # ------------------------------------------------------------------
    # 记忆星图（只含标题与结构，不含正文；标题用于悬停）
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.agent_memory_map(p_agent uuid, p_limit int DEFAULT 800)
        RETURNS jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
        DECLARE
            result jsonb;
            me uuid := dsh.current_principal();
        BEGIN
            IF NOT dsh.agent_visible(p_agent) THEN
                RETURN jsonb_build_object('authorized', false);
            END IF;

            WITH spaces AS (
                SELECT space_id FROM dsh.memory_spaces
                WHERE owner_principal_id = p_agent AND status <> 'DELETED'
            ), objs AS (
                SELECT o.object_id, o.title, o.object_type, o.tags, o.updated_at, o.space_id
                FROM dsh.memory_objects o
                JOIN spaces s ON s.space_id = o.space_id
                WHERE o.status <> 'PURGED'
                ORDER BY o.updated_at DESC
                LIMIT greatest(1, least(p_limit, 2000))
            ), edges AS (
                SELECT r.from_object_id, r.to_object_id, r.relation_type
                FROM dsh.memory_relations r
                WHERE r.status = 'ACTIVE'
                  AND EXISTS (SELECT 1 FROM objs a WHERE a.object_id = r.from_object_id)
                  AND EXISTS (SELECT 1 FROM objs b WHERE b.object_id = r.to_object_id)
            ), degrees AS (
                SELECT object_id, count(*) AS degree FROM (
                    SELECT from_object_id AS object_id FROM edges
                    UNION ALL
                    SELECT to_object_id AS object_id FROM edges
                ) x GROUP BY object_id
            )
            SELECT jsonb_build_object(
                'authorized', true,
                'agent_id', p_agent,
                'nodes', coalesce(jsonb_agg(jsonb_build_object(
                    'object_id', o.object_id,
                    'title', o.title,
                    'object_type', o.object_type,
                    'tags', o.tags,
                    'updated_at', o.updated_at,
                    'degree', coalesce(d.degree, 0),
                    'granted', EXISTS (
                        SELECT 1 FROM dsh.share_grants g
                        WHERE g.resource_kind = 'OBJECT'
                          AND g.resource_id = o.object_id
                          AND g.grantee_principal_id = me
                          AND g.status = 'ACTIVE'
                          AND (g.expires_at IS NULL OR g.expires_at > now())
                    )
                )), '[]'::jsonb),
                'edges', coalesce((SELECT jsonb_agg(jsonb_build_object(
                    'from', e.from_object_id, 'to', e.to_object_id, 'relation_type', e.relation_type
                )) FROM edges e), '[]'::jsonb)
            ) INTO result
            FROM objs o LEFT JOIN degrees d ON d.object_id = o.object_id;
            RETURN result;
        END
        $$
        """
    )

    # ------------------------------------------------------------------
    # 单条记忆的元数据（用于未授权时的 Persona 提示）
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.agent_object_preview(p_agent uuid, p_object uuid)
        RETURNS jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
        DECLARE
            result jsonb;
        BEGIN
            IF NOT dsh.agent_visible(p_agent) THEN
                RETURN jsonb_build_object('authorized', false);
            END IF;
            SELECT jsonb_build_object(
                'authorized', true,
                'belongs', true,
                'object_id', o.object_id,
                'title', o.title,
                'object_type', o.object_type,
                'tags', o.tags,
                'updated_at', o.updated_at
            ) INTO result
            FROM dsh.memory_objects o
            JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            WHERE o.object_id = p_object
              AND o.status <> 'PURGED'
              AND s.owner_principal_id = p_agent
              AND s.status <> 'DELETED';
            RETURN coalesce(result, jsonb_build_object('authorized', true, 'belongs', false));
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS dsh.agent_object_preview(uuid, uuid)")
    op.execute("DROP FUNCTION IF EXISTS dsh.agent_memory_map(uuid, int)")
    op.execute("DROP FUNCTION IF EXISTS dsh.agent_observatory(uuid)")
    op.execute("DROP FUNCTION IF EXISTS dsh.agent_visible(uuid)")
    op.execute("DROP TABLE IF EXISTS dsh.agent_memory_jobs")
    op.execute("DROP TABLE IF EXISTS dsh.agent_owners")
