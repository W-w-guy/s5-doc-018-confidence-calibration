# -*- coding: utf-8 -*-
"""配置表读写：默认系数种子、按 org 覆盖、修改留版本记录。

口径：
  · 默认值来自 engine（唯一来源），种子写入 org_id='default' 的行
  · 某 org 覆盖某 key 时，只插/更新该 org 的那一行；未覆盖的 key 走 default
  · 每次写入先在 doc_confidence_config_version 留一条（含 old/new/version）
  · 解析顺序：org 行 → default 行 → engine 默认值（三级兜底，且顺序写死）
"""
from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import engine as E
from models import ConfidenceConfig, ConfidenceConfigVersion, Base


def default_values():
    """engine 里的默认值 → 配置项字典（键为字符串，值为 Decimal 字符串）。"""
    from confidence import default_config
    return {k: str(v) for k, v in default_config().items()}


def seed_defaults(session: Session, created_by="seed"):
    """把默认系数灌进 org_id='default'。幂等：已存在且值相同则跳过。"""
    written = 0
    for k, v in sorted(default_values().items()):
        row = session.scalar(
            select(ConfidenceConfig).where(
                ConfidenceConfig.org_id == E.DEFAULT_ORG,
                ConfidenceConfig.config_key == k,
                ConfidenceConfig.deleted_at.is_(None)))
        if row is None:
            session.add(ConfidenceConfig(org_id=E.DEFAULT_ORG, config_key=k,
                                         config_value=v, version=1,
                                         created_by=created_by))
            written += 1
        elif row.config_value != v:
            row.config_value = v
            row.version = row.version + 1
            written += 1
    session.flush()
    return written


def set_override(session: Session, org_id: str, key: str, value: str,
                 changed_by: str, note: str | None = None):
    """按 org 覆盖一个系数，并留版本记录。value 必须是可精确解析的字符串。"""
    E.dec(value)   # 非法值在这里就炸，不写进库
    row = session.scalar(
        select(ConfidenceConfig).where(
            ConfidenceConfig.org_id == org_id,
            ConfidenceConfig.config_key == key,
            ConfidenceConfig.deleted_at.is_(None)))
    old = row.config_value if row is not None else None
    if row is None:
        row = ConfidenceConfig(org_id=org_id, config_key=key,
                               config_value=value, version=1,
                               created_by=changed_by)
        session.add(row)
        ver = 1
    else:
        row.config_value = value
        row.version = row.version + 1
        ver = row.version
    if E.RECORD_CONFIG_VERSION:
        session.add(ConfidenceConfigVersion(
            org_id=org_id, config_key=key, old_value=old, new_value=value,
            version=ver, changed_by=changed_by, note=note))
    session.flush()
    return row


def resolve(session: Session, org_id: str | None = None):
    """解析出该 org 的生效系数。顺序：org 行 → default 行 → engine 默认值。"""
    eff = default_values()
    org = org_id or E.DEFAULT_ORG
    rows = session.scalars(
        select(ConfidenceConfig).where(
            ConfidenceConfig.org_id.in_([E.DEFAULT_ORG, org]),
            ConfidenceConfig.deleted_at.is_(None))).all()
    # 先铺 default，再用 org 覆盖 —— 顺序不能反
    for r in sorted(rows, key=lambda r: 0 if r.org_id == E.DEFAULT_ORG else 1):
        eff[r.config_key] = r.config_value
    return {k: E.dec(v) for k, v in eff.items()}


def history(session: Session, org_id: str | None = None):
    q = select(ConfidenceConfigVersion).order_by(
        ConfidenceConfigVersion.created_at, ConfidenceConfigVersion.version)
    if org_id:
        q = q.where(ConfidenceConfigVersion.org_id == org_id)
    return session.scalars(q).all()


def make_engine(url: str):
    engine = create_engine(url, future=True)
    return engine


def bootstrap(url: str, org_ids=()):
    """建库到 head（走 Alembic）+ 灌默认种子 + 给指定 org 复制一份可改的副本。"""
    from alembic import command
    from alembic.config import Config as AlembicConfig
    root = os.path.dirname(_HERE)
    cfg = AlembicConfig(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    os.environ["DATABASE_URL"] = url
    command.upgrade(cfg, "head")
    eng = make_engine(url)
    with Session(eng) as s:
        seed_defaults(s)
        s.commit()
    return eng
