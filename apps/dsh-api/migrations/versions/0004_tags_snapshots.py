"""标签、过期与对象快照

Revision ID: 0004_tags_snapshots
Revises: 0003_audit_chain_seq
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0004_tags_snapshots"
down_revision = "0003_audit_chain_seq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE dsh.memory_objects ADD COLUMN tags text[] NOT NULL DEFAULT ARRAY[]::text[]")
    op.execute("ALTER TABLE dsh.memory_objects ADD COLUMN expires_at timestamptz")
    op.execute("CREATE INDEX ix_memory_objects_tags ON dsh.memory_objects USING gin(tags)")
    op.execute("CREATE INDEX ix_memory_objects_expires ON dsh.memory_objects(expires_at) WHERE expires_at IS NOT NULL")
    op.execute(
        """
        CREATE TABLE dsh.object_snapshots (
            snapshot_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            object_id   uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
            version_no  int NOT NULL,
            label       text,
            created_by  uuid NOT NULL REFERENCES dsh.principals(principal_id),
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("ALTER TABLE dsh.object_snapshots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.object_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY snapshots_read ON dsh.object_snapshots FOR SELECT "
        "USING (dsh.can_read_object(object_id))"
    )
    op.execute(
        "CREATE POLICY snapshots_write ON dsh.object_snapshots FOR INSERT "
        "WITH CHECK (dsh.can_write_object(object_id))"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.object_snapshots TO dsh_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dsh.object_snapshots")
    op.execute("DROP INDEX IF EXISTS dsh.ix_memory_objects_expires")
    op.execute("DROP INDEX IF EXISTS dsh.ix_memory_objects_tags")
    op.execute("ALTER TABLE dsh.memory_objects DROP COLUMN IF EXISTS expires_at")
    op.execute("ALTER TABLE dsh.memory_objects DROP COLUMN IF EXISTS tags")
