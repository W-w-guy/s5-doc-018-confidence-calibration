# -*- coding: utf-8 -*-
"""doc_confidence_config 与版本表

Revision ID: 0001_init
Revises:
Create Date: 2026-11-28

注意：迁移里不能用 `sa.JSON`/JSONB —— 那样 sqlite 与 PostgreSQL 行为不一致。
值统一用 TEXT 存十进制字符串。
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_init"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "doc_confidence_config",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("config_key", sa.String(64), nullable=False),
        sa.Column("config_value", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("org_id", "config_key", name="uq_conf_cfg_org_key"),
        sa.CheckConstraint("config_value <> ''", name="ck_conf_cfg_nonempty"),
    )
    op.create_index("ix_doc_confidence_config_org_id",
                    "doc_confidence_config", ["org_id"])

    op.create_table(
        "doc_confidence_config_version",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("config_key", sa.String(64), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("changed_by", sa.String(64), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_index("ix_doc_confidence_config_version_org_id",
                    "doc_confidence_config_version", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_doc_confidence_config_version_org_id",
                  table_name="doc_confidence_config_version")
    op.drop_table("doc_confidence_config_version")
    op.drop_index("ix_doc_confidence_config_org_id",
                  table_name="doc_confidence_config")
    op.drop_table("doc_confidence_config")
