"""对象集合（Collections）

收藏（pin）用于快速标记单条记忆；集合用于按主题把多条记忆组织成一个可复用单元，
类似 Anytype / Obsidian 的 Collections。集合与其中条目都只对所有者可见。

Revision ID: 0009_object_collections
Revises: 0008_object_pins
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op

revision = "0009_object_collections"
down_revision = "0008_object_pins"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.object_collections (
            collection_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            name               text NOT NULL,
            description        text,
            color              text,
            created_at         timestamptz NOT NULL DEFAULT now(),
            updated_at         timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_object_collections_name
        ON dsh.object_collections(owner_principal_id, lower(name))
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.collection_items (
            collection_id uuid NOT NULL REFERENCES dsh.object_collections(collection_id) ON DELETE CASCADE,
            object_id     uuid NOT NULL REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
            added_at      timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (collection_id, object_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_collection_items_object ON dsh.collection_items(object_id)"
    )

    op.execute("ALTER TABLE dsh.object_collections ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.object_collections FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY object_collections_owner ON dsh.object_collections
        FOR ALL USING (owner_principal_id = dsh.current_principal())
        WITH CHECK (owner_principal_id = dsh.current_principal())
        """
    )

    op.execute("ALTER TABLE dsh.collection_items ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.collection_items FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY collection_items_owner ON dsh.collection_items
        FOR ALL
        USING (EXISTS (
            SELECT 1 FROM dsh.object_collections c
            WHERE c.collection_id = collection_items.collection_id
              AND c.owner_principal_id = dsh.current_principal()
        ))
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM dsh.object_collections c
                WHERE c.collection_id = collection_items.collection_id
                  AND c.owner_principal_id = dsh.current_principal()
            )
            AND dsh.can_read_object(object_id)
        )
        """
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.object_collections TO dsh_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON dsh.collection_items TO dsh_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dsh.collection_items")
    op.execute("DROP TABLE IF EXISTS dsh.object_collections")
