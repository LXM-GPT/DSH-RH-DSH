"""记忆画布（Canvas）

类似 Obsidian Canvas / Anytype 的自由布局画布：把记忆对象（或纯文本便签）摆到
二维坐标上并持久化位置，便于做主题梳理与路线图。画布与卡片仅所有者可见，
引用对象时还要求对该对象有读权限。

Revision ID: 0011_canvas
Revises: 0010_webhooks
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op

revision = "0011_canvas"
down_revision = "0010_webhooks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.canvas_boards (
            board_id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_principal_id uuid NOT NULL REFERENCES dsh.principals(principal_id) ON DELETE CASCADE,
            name               text NOT NULL,
            description        text,
            created_at         timestamptz NOT NULL DEFAULT now(),
            updated_at         timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_canvas_boards_name
        ON dsh.canvas_boards(owner_principal_id, lower(name))
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS dsh.canvas_cards (
            card_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            board_id   uuid NOT NULL REFERENCES dsh.canvas_boards(board_id) ON DELETE CASCADE,
            object_id  uuid REFERENCES dsh.memory_objects(object_id) ON DELETE CASCADE,
            text_note  text,
            x          double precision NOT NULL DEFAULT 0,
            y          double precision NOT NULL DEFAULT 0,
            width      double precision NOT NULL DEFAULT 220,
            height     double precision NOT NULL DEFAULT 140,
            color      text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_canvas_card_target CHECK (object_id IS NOT NULL OR coalesce(text_note, '') <> '')
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_canvas_cards_board ON dsh.canvas_cards(board_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_canvas_cards_object ON dsh.canvas_cards(object_id)")

    op.execute("ALTER TABLE dsh.canvas_boards ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.canvas_boards FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY canvas_boards_owner ON dsh.canvas_boards
        FOR ALL USING (owner_principal_id = dsh.current_principal())
        WITH CHECK (owner_principal_id = dsh.current_principal())
        """
    )

    op.execute("ALTER TABLE dsh.canvas_cards ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dsh.canvas_cards FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY canvas_cards_owner ON dsh.canvas_cards
        FOR ALL
        USING (EXISTS (
            SELECT 1 FROM dsh.canvas_boards b
            WHERE b.board_id = canvas_cards.board_id
              AND b.owner_principal_id = dsh.current_principal()
        ))
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM dsh.canvas_boards b
                WHERE b.board_id = canvas_cards.board_id
                  AND b.owner_principal_id = dsh.current_principal()
            )
            AND (object_id IS NULL OR dsh.can_read_object(object_id))
        )
        """
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.canvas_boards TO dsh_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON dsh.canvas_cards TO dsh_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dsh.canvas_cards")
    op.execute("DROP TABLE IF EXISTS dsh.canvas_boards")
