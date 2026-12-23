"""D13 多模态附件元数据

附件登记时探测媒体类型与基础元数据（图片尺寸、音视频时长、文档页数等），
便于前端预览与按模态检索。

Revision ID: 0006_asset_metadata
Revises: 0005_transfer_owner
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0006_asset_metadata"
down_revision = "0005_transfer_owner"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE dsh.multimodal_assets ADD COLUMN IF NOT EXISTS media_kind text NOT NULL DEFAULT 'FILE'"
    )
    op.execute("ALTER TABLE dsh.multimodal_assets ADD COLUMN IF NOT EXISTS filename text")
    op.execute(
        "ALTER TABLE dsh.multimodal_assets ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}'::jsonb"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE dsh.multimodal_assets DROP COLUMN IF EXISTS metadata")
    op.execute("ALTER TABLE dsh.multimodal_assets DROP COLUMN IF EXISTS filename")
    op.execute("ALTER TABLE dsh.multimodal_assets DROP COLUMN IF EXISTS media_kind")
