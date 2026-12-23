"""对象收藏（个人 pin）

每个主体维护自己的收藏列表，收藏不对他人可见；收藏只要求可读，不改动对象本身。

Revision ID: 0008_object_pins
Revises: 0007_memory_proposals
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op

revision = "0008_object_pins"
down_revision = "0007_memory_proposals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.object_pins (
            principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            object_id    uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
            created_at   timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (principal_id, object_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_object_pins_principal ON dsh.object_pins(principal_id, created_at DESC)"
    )
    op.execute("ALTER TABLE dsh.object_pins ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.object_pins FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY object_pins_owner ON dsh.object_pins
        FOR ALL USING (principal_id = dsh.current_principal())
        WITH CHECK (principal_id = dsh.current_principal() AND dsh.can_read_object(object_id))
        """
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON dsh.object_pins TO dsh_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dsh.object_pins")
