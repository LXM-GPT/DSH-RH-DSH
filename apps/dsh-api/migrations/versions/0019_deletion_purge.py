"""删除擦除范围补齐：派生数据清理与验证统计

删除不再只擦对象版本与检索索引，还要清理/擦除：
- multimodal_assets（行 + 由应用层删除本地文件/S3 对象）
- memory_proposals 的内容与标题
- provenance_records.source_excerpt
- idempotency_records 中保存的对象响应
- memory_relations / object_pins / collection_items / object_snapshots

Revision ID: 0019_deletion_purge
Revises: 0018_auth_rls
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision = "0019_deletion_purge"
down_revision = "0018_auth_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE dsh.deletion_plan_items "
        "DROP CONSTRAINT IF EXISTS deletion_plan_items_action_check"
    )
    op.execute(
        "ALTER TABLE dsh.deletion_plan_items ADD CONSTRAINT deletion_plan_items_action_check "
        "CHECK (action IN ('TOMBSTONE_OBJECT','SCRUB_VERSIONS','PURGE_SEGMENTS',"
        "'PURGE_EMBEDDINGS','ARCHIVE_SPACE','PURGE_DERIVED_DATA','RECORD_AUDIT'))"
    )

    # 有写权限的主体（空间 EDITOR 等）也要能重建自己的投影；
    # 原策略把投影删除/更新收紧到对象管理员，自动投影会失败。
    op.execute("DROP POLICY IF EXISTS documents_update ON dsh.retrieval_documents")
    op.execute(
        """
        CREATE POLICY documents_update ON dsh.retrieval_documents
        FOR UPDATE USING (dsh.can_write_object(object_id))
        WITH CHECK (dsh.can_write_object(object_id))
        """
    )
    op.execute("DROP POLICY IF EXISTS documents_delete ON dsh.retrieval_documents")
    op.execute(
        """
        CREATE POLICY documents_delete ON dsh.retrieval_documents
        FOR DELETE USING (
            dsh.can_write_object(object_id) OR dsh.can_admin_object(object_id)
        )
        """
    )
    op.execute("DROP POLICY IF EXISTS segments_delete ON dsh.retrieval_segments")
    op.execute(
        """
        CREATE POLICY segments_delete ON dsh.retrieval_segments
        FOR DELETE USING (
            dsh.can_write_object(object_id) OR dsh.can_admin_object(object_id)
        )
        """
    )
    op.execute("DROP POLICY IF EXISTS embeddings_delete ON dsh.embedding_records")
    op.execute(
        """
        CREATE POLICY embeddings_delete ON dsh.embedding_records
        FOR DELETE USING (
            dsh.can_write_object(object_id) OR dsh.can_admin_object(object_id)
        )
        """
    )

    op.execute("DROP FUNCTION IF EXISTS dsh.deletion_scope_stats(text, uuid)")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.deletion_scope_stats(p_kind text, p_id uuid)
        RETURNS TABLE (
            live_objects bigint,
            segments bigint,
            embeddings bigint,
            unscrubbed_versions bigint,
            space_status text,
            assets bigint,
            unscoped_proposals bigint,
            unscoped_provenance bigint,
            unscoped_idempotency bigint,
            relations bigint,
            pins bigint,
            collection_items bigint,
            snapshots bigint
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
            WITH scope AS (
                SELECT o.object_id
                FROM dsh.memory_objects o
                WHERE (p_kind = 'OBJECT' AND o.object_id = p_id)
                   OR (p_kind = 'SPACE' AND o.space_id = p_id)
            ), scope_text AS (
                SELECT object_id::text AS oid_text FROM scope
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
                  WHERE space_id = p_id AND p_kind = 'SPACE'),
                (SELECT count(*) FROM dsh.multimodal_assets a
                  WHERE a.object_id IN (SELECT object_id FROM scope)),
                (SELECT count(*) FROM dsh.memory_proposals p
                  WHERE p.object_id IN (SELECT object_id FROM scope)
                    AND (p.content <> '{}'::jsonb
                         OR p.title IS NOT NULL
                         OR p.change_summary IS NOT NULL)),
                (SELECT count(*) FROM dsh.provenance_records p
                  WHERE p.object_id IN (SELECT object_id FROM scope)
                    AND p.source_excerpt IS NOT NULL),
                (SELECT count(*) FROM dsh.idempotency_records i
                  WHERE i.response->>'object_id' IN (SELECT oid_text FROM scope_text)),
                (SELECT count(*) FROM dsh.memory_relations r
                  WHERE r.from_object_id IN (SELECT object_id FROM scope)
                     OR r.to_object_id IN (SELECT object_id FROM scope)),
                (SELECT count(*) FROM dsh.object_pins p
                  WHERE p.object_id IN (SELECT object_id FROM scope)),
                (SELECT count(*) FROM dsh.collection_items c
                  WHERE c.object_id IN (SELECT object_id FROM scope)),
                (SELECT count(*) FROM dsh.object_snapshots s
                  WHERE s.object_id IN (SELECT object_id FROM scope))
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION dsh.deletion_scope_stats(text, uuid) TO dsh_app")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.purge_derived_for_objects(p_ids text[])
        RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = dsh, pg_temp
        AS $$
        DECLARE
            ids uuid[];
            asset_rows jsonb;
            c_assets bigint := 0;
            c_proposals bigint := 0;
            c_provenance bigint := 0;
            c_idempotency bigint := 0;
            c_relations bigint := 0;
            c_pins bigint := 0;
            c_collection_items bigint := 0;
            c_snapshots bigint := 0;
        BEGIN
            SELECT coalesce(array_agg(x::uuid), ARRAY[]::uuid[]) INTO ids
            FROM unnest(p_ids) AS x;
            IF cardinality(ids) = 0 THEN
                RETURN jsonb_build_object('assets', '[]'::jsonb, 'counts', '{}'::jsonb);
            END IF;

            SELECT coalesce(jsonb_agg(jsonb_build_object(
                       'bucket', bucket, 'object_key', object_key)), '[]'::jsonb)
            INTO asset_rows
            FROM dsh.multimodal_assets
            WHERE object_id = ANY(ids);
            DELETE FROM dsh.multimodal_assets WHERE object_id = ANY(ids);
            GET DIAGNOSTICS c_assets = ROW_COUNT;

            UPDATE dsh.memory_proposals
            SET content = '{}'::jsonb, title = NULL, change_summary = NULL
            WHERE object_id = ANY(ids)
              AND (content <> '{}'::jsonb OR title IS NOT NULL OR change_summary IS NOT NULL);
            GET DIAGNOSTICS c_proposals = ROW_COUNT;

            UPDATE dsh.provenance_records
            SET source_excerpt = NULL
            WHERE object_id = ANY(ids) AND source_excerpt IS NOT NULL;
            GET DIAGNOSTICS c_provenance = ROW_COUNT;

            DELETE FROM dsh.idempotency_records i
            WHERE i.response->>'object_id' IN (SELECT x::text FROM unnest(ids) x);
            GET DIAGNOSTICS c_idempotency = ROW_COUNT;

            DELETE FROM dsh.memory_relations r
            WHERE r.from_object_id = ANY(ids) OR r.to_object_id = ANY(ids);
            GET DIAGNOSTICS c_relations = ROW_COUNT;

            DELETE FROM dsh.object_pins p WHERE p.object_id = ANY(ids);
            GET DIAGNOSTICS c_pins = ROW_COUNT;

            DELETE FROM dsh.collection_items c WHERE c.object_id = ANY(ids);
            GET DIAGNOSTICS c_collection_items = ROW_COUNT;

            DELETE FROM dsh.object_snapshots s WHERE s.object_id = ANY(ids);
            GET DIAGNOSTICS c_snapshots = ROW_COUNT;

            RETURN jsonb_build_object(
                'assets', asset_rows,
                'counts', jsonb_build_object(
                    'assets', c_assets,
                    'proposals', c_proposals,
                    'provenance', c_provenance,
                    'idempotency', c_idempotency,
                    'relations', c_relations,
                    'pins', c_pins,
                    'collection_items', c_collection_items,
                    'snapshots', c_snapshots
                )
            );
        END
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION dsh.purge_derived_for_objects(text[]) TO dsh_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS embeddings_delete ON dsh.embedding_records")
    op.execute(
        """
        CREATE POLICY embeddings_delete ON dsh.embedding_records
        FOR DELETE USING (dsh.can_admin_object(object_id))
        """
    )
    op.execute("DROP POLICY IF EXISTS segments_delete ON dsh.retrieval_segments")
    op.execute(
        """
        CREATE POLICY segments_delete ON dsh.retrieval_segments
        FOR DELETE USING (dsh.can_admin_object(object_id))
        """
    )
    op.execute("DROP POLICY IF EXISTS documents_delete ON dsh.retrieval_documents")
    op.execute(
        """
        CREATE POLICY documents_delete ON dsh.retrieval_documents
        FOR DELETE USING (dsh.can_admin_object(object_id))
        """
    )
    op.execute("DROP POLICY IF EXISTS documents_update ON dsh.retrieval_documents")
    op.execute(
        """
        CREATE POLICY documents_update ON dsh.retrieval_documents
        FOR UPDATE USING (dsh.can_admin_object(object_id))
        WITH CHECK (dsh.can_admin_object(object_id))
        """
    )
    op.execute(
        "ALTER TABLE dsh.deletion_plan_items "
        "DROP CONSTRAINT IF EXISTS deletion_plan_items_action_check"
    )
    op.execute(
        "ALTER TABLE dsh.deletion_plan_items ADD CONSTRAINT deletion_plan_items_action_check "
        "CHECK (action IN ('TOMBSTONE_OBJECT','SCRUB_VERSIONS','PURGE_SEGMENTS',"
        "'PURGE_EMBEDDINGS','ARCHIVE_SPACE','RECORD_AUDIT'))"
    )
    op.execute("DROP FUNCTION IF EXISTS dsh.purge_derived_for_objects(text[])")
    op.execute("DROP FUNCTION IF EXISTS dsh.deletion_scope_stats(text, uuid)")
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
