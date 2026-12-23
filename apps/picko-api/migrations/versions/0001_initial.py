"""Picko 基线 Schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-18
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

from migrations.sql_runner import split_statements

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parent.parent / "sql" / "0001_schema.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    bind = op.get_bind()
    for statement in split_statements(sql):
        bind.exec_driver_sql(statement)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS picko CASCADE")
