"""D4 记忆变更提议（PROPOSE / APPROVE）

Agent 只能提出变更建议，由具备对象管理权限的主体批准后才落为新版本。
提议表沿用对象级 RLS：可读对象即可提交提议，只有对象管理者可以裁决。

Revision ID: 0007_memory_proposals
Revises: 0006_asset_metadata
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0007_memory_proposals"
down_revision = "0006_asset_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.memory_proposals (
            proposal_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            object_id      uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
            proposed_by    uuid NOT NULL REFERENCES dsh.principals(principal_id),
            title          text,
            content        jsonb NOT NULL,
            change_summary text,
            status         text NOT NULL DEFAULT 'PENDING'
                           CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
            reviewed_by    uuid REFERENCES dsh.principals(principal_id),
            review_note    text,
            created_at     timestamptz NOT NULL DEFAULT now(),
            decided_at     timestamptz
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_memory_proposals_object ON dsh.memory_proposals(object_id, status)"
    )
    op.execute("ALTER TABLE dsh.memory_proposals ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.memory_proposals FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY proposals_read ON dsh.memory_proposals
        FOR SELECT USING (dsh.can_read_object(object_id))
        """
    )
    op.execute(
        """
        CREATE POLICY proposals_insert ON dsh.memory_proposals
        FOR INSERT WITH CHECK (dsh.can_read_object(object_id))
        """
    )
    op.execute(
        """
        CREATE POLICY proposals_update ON dsh.memory_proposals
        FOR UPDATE USING (dsh.can_admin_object(object_id))
        WITH CHECK (dsh.can_admin_object(object_id))
        """
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON dsh.memory_proposals TO dsh_app"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dsh.memory_proposals")
