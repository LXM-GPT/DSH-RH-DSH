from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from .config import settings

engine = create_engine(settings.picko_app_database_url, pool_pre_ping=True, echo=settings.picko_db_echo, future=True)
admin_engine = create_engine(settings.picko_database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
AdminSessionLocal = sessionmaker(bind=admin_engine, expire_on_commit=False, future=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def admin_scope() -> Iterator[Session]:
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


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()
