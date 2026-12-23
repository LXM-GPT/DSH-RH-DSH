"""数据库会话：所有业务访问都通过受限角色 dsh_app 并绑定 app.principal_id。"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from .config import settings

engine = create_engine(
    settings.dsh_app_database_url,
    pool_pre_ping=True,
    echo=settings.dsh_db_echo,
    future=True,
)
admin_engine = create_engine(
    settings.dsh_database_url,
    pool_pre_ping=True,
    echo=settings.dsh_db_echo,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
AdminSessionLocal = sessionmaker(bind=admin_engine, expire_on_commit=False, future=True)


@contextmanager
def session_scope(
    principal_id: uuid.UUID | str | None = None,
    scopes: Iterable[str] | None = None,
) -> Iterator[Session]:
    """开启事务并按主体绑定 RLS 上下文（主体 + 作用域）。"""
    session = SessionLocal()
    try:
        session.execute(
            text("SELECT set_config('app.scopes', :s, true)"),
            {"s": ",".join(scopes or ())},
        )
        if principal_id is not None:
            session.execute(
                text("SELECT set_config('app.principal_id', :p, true)"),
                {"p": str(principal_id)},
            )
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def admin_scope() -> Iterator[Session]:
    """迁移、测试清理与系统维护使用的高权限会话。"""
    session = AdminSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database() -> bool:
    with admin_scope() as session:
        session.execute(text("SELECT 1"))
    return True
