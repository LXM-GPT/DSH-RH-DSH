"""所有权转移函数（D11.15）

转移会在同一个 UPDATE 中改变 owner_principal_id，普通 RLS 的 WITH CHECK
会用新行重新校验，导致原所有者在语句结束时失去写权限。这里用 SECURITY DEFINER
函数在库内先校验调用者身份，再完成转移，权限判定仍留在数据库层。

Revision ID: 0005_transfer_owner
Revises: 0004_tags_snapshots
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0005_transfer_owner"
down_revision = "0004_tags_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION dsh.transfer_object_owner(p_object uuid, p_new_owner uuid)
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = dsh, pg_temp
        AS $$
        BEGIN
            IF NOT dsh.can_admin_object(p_object) THEN
                RAISE EXCEPTION 'not authorized' USING ERRCODE = '42501';
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM dsh.principals
                WHERE principal_id = p_new_owner AND status = 'ACTIVE'
            ) THEN
                RAISE EXCEPTION 'target principal unavailable' USING ERRCODE = 'P0002';
            END IF;

            UPDATE dsh.memory_objects
               SET owner_principal_id = p_new_owner,
                   updated_at = now()
             WHERE object_id = p_object;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'object not found' USING ERRCODE = 'P0002';
            END IF;
        END;
        $$;
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION dsh.transfer_object_owner(uuid, uuid) TO dsh_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS dsh.transfer_object_owner(uuid, uuid)")
