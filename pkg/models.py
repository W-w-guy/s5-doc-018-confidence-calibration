# -*- coding: utf-8 -*-
"""表定义。业务表统一字段按【统一技术约定】：id(UUID)/org_id/site_id/
created_at/created_by/updated_at/deleted_at。

两张表：
  doc_confidence_config          当前生效的系数（每个 org 每个 key 一行）
  doc_confidence_config_version  每次修改留一条版本记录（含改前改后）

值用 TEXT 存十进制字符串而不是 NUMERIC/REAL：
  0.95 这种系数在 REAL 里存不住精确值，而置信度要进分箱、边界对末位敏感。
  存字符串 + Decimal 解析，SQLite 与 PostgreSQL 两侧结果逐位一致。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (CheckConstraint, DateTime, ForeignKey, Integer, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


class Base(DeclarativeBase):
    pass


class AuditMixin:
    """审计列。用 mixin，不用 `**dict` —— 类体里不能展开字典（SyntaxError）。"""
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=utcnow, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=utcnow, onupdate=utcnow,
                                                 nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),
                                                        nullable=True)


class ConfidenceConfig(Base, AuditMixin):
    __tablename__ = "doc_confidence_config"
    __table_args__ = (
        UniqueConstraint("org_id", "config_key", name="uq_conf_cfg_org_key"),
        CheckConstraint("config_value <> ''", name="ck_conf_cfg_nonempty"),
    )
    config_key: Mapped[str] = mapped_column(String(64), nullable=False)
    config_value: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ConfidenceConfigVersion(Base, AuditMixin):
    __tablename__ = "doc_confidence_config_version"
    config_key: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    changed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


metadata = Base.metadata
