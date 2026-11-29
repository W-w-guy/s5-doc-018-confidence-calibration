# -*- coding: utf-8 -*-
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(HERE, "pkg")
for p in (HERE, PKG):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture(scope="session")
def db_engine(tmp_path_factory):
    """真实数据库：走 Alembic 迁移建表（不是 create_all），再灌默认种子。

    ★ 为什么必须走迁移：若用 Base.metadata.create_all 建表，测的是 ORM 声明，
      迁移脚本写错了也发现不了——买家按 README 先跑 pytest 再 alembic upgrade
      就会撞 DuplicateTable。建表权归迁移。
    """
    import config_store
    d = tmp_path_factory.mktemp("db")
    db = d / "conf.sqlite"
    url = "sqlite:///" + str(db).replace("\\", "/")
    eng = config_store.bootstrap(url)
    return eng


@pytest.fixture()
def session(db_engine):
    from sqlalchemy.orm import Session
    with Session(db_engine) as s:
        yield s
        s.rollback()
