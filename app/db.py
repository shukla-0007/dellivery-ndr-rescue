"""Persistence: SQLite by default, Postgres when DATABASE_URL points to one."""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import (JSON, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine,
                        event)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(String(32), primary_key=True, default=new_id)
    tenant = Column(String(16), index=True, nullable=False)       # hash of the TMS key, never the key itself
    awb = Column(String(64), index=True, nullable=False)
    ndr_id = Column(String(64), index=True)
    brand = Column(String(64), index=True)
    reason_code = Column(String(64), index=True)
    language = Column(String(16), index=True)
    status = Column(String(24), index=True, default="new")
    source = Column(String(16), default="poller")
    ndr = Column(JSON)            # NDR snapshot (contains PII: stays in our DB, never sent to an LLM)
    state = Column(JSON)          # engine state
    outcome = Column(JSON)
    phone_hash = Column(String(16), index=True)
    handled_by = Column(String(64))   # ops agent who took over, if any
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    first_contact_at = Column(DateTime(timezone=True))
    last_customer_at = Column(DateTime(timezone=True))
    last_agent_at = Column(DateTime(timezone=True))
    reminder_sent_at = Column(DateTime(timezone=True))
    resolved_at = Column(DateTime(timezone=True))
    agent_messages = Column(Integer, default=0)


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(32), ForeignKey("conversations.id"), index=True, nullable=False)
    sender = Column(String(16), nullable=False)    # agent | customer | ops | system
    text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class TimelineEvent(Base):
    __tablename__ = "timeline"
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant = Column(String(16), index=True)
    awb = Column(String(64), index=True, nullable=False)
    conversation_id = Column(String(32), index=True)
    type = Column(String(48), nullable=False)
    detail = Column(JSON)
    at = Column(DateTime(timezone=True), default=utcnow, index=True)


class WriteLedger(Base):
    """Every TMS write we intend, keyed by its idempotency key. Survives restarts."""
    __tablename__ = "write_ledger"
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant = Column(String(16), index=True)
    awb = Column(String(64), index=True)
    action = Column(String(24))
    payload = Column(JSON)
    idempotency_key = Column(String(80), unique=True)
    status = Column(String(16), default="pending")   # pending | ok | failed
    attempts = Column(Integer, default=0)
    response = Column(JSON)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow)


class OptOut(Base):
    __tablename__ = "opt_outs"
    __table_args__ = (UniqueConstraint("tenant", "phone_hash"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant = Column(String(16), index=True)
    phone_hash = Column(String(16), index=True)
    awb = Column(String(64))
    at = Column(DateTime(timezone=True), default=utcnow)


class SeenNdr(Base):
    """NDRs the poller has already picked up (webhook + polling dedupe)."""
    __tablename__ = "seen_ndrs"
    __table_args__ = (UniqueConstraint("tenant", "ndr_id"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant = Column(String(16), index=True)
    ndr_id = Column(String(64))
    at = Column(DateTime(timezone=True), default=utcnow)


def _make_engine(url: str):
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    eng = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _pragma(dbapi_conn, _):  # pragma: no cover
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()
    return eng


def _safe_engine(url: str):
    try:
        return _make_engine(url)
    except Exception as exc:  # e.g. an unresolved ${{Postgres.DATABASE_URL}} reference
        logging.getLogger("db").error("bad DATABASE_URL (%s), falling back to SQLite", type(exc).__name__)
        return _make_engine("sqlite:///./ndr.db")


engine = _safe_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db(eng=None) -> None:
    global engine
    target = eng or engine
    for attempt in range(5):
        try:
            Base.metadata.create_all(target)
            return
        except Exception as exc:
            logging.getLogger("db").error("database not reachable (%s), attempt %d", type(exc).__name__, attempt + 1)
            time.sleep(2 * (attempt + 1))
    logging.getLogger("db").error("falling back to SQLite")
    engine = _make_engine("sqlite:///./ndr.db")
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(engine)


def reset_engine(url: str) -> None:
    """Used by tests to point at a fresh database."""
    global engine
    engine = _make_engine(url)
    SessionLocal.configure(bind=engine)
    init_db(engine)


@contextmanager
def session_scope() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
