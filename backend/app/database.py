from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.config import get_settings


def _normalize_database_url(url: str) -> str:
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


class Base(DeclarativeBase):
    pass


class RawReport(Base):
    __tablename__ = "raw_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String, nullable=False, index=True)
    source = Column(String, nullable=False)
    text = Column(Text, nullable=False)
    normalized_region = Column(String, nullable=False)
    normalized_need = Column(String, nullable=False)
    extracted_min_people = Column(Integer, nullable=False, default=1)
    extracted_max_people = Column(Integer, nullable=False, default=1)
    urgency_level = Column(String, nullable=False)
    cluster_id = Column(Integer, ForeignKey("incident_clusters.id"), nullable=True, index=True)
    merge_status = Column(String, nullable=False, default="SEPARATE")
    merge_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class IncidentCluster(Base):
    __tablename__ = "incident_clusters"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String, nullable=False, index=True)
    title = Column(String, nullable=False)
    region = Column(String, nullable=False, index=True)
    need_type = Column(String, nullable=False, index=True)
    urgency_level = Column(String, nullable=False)
    min_people = Column(Integer, nullable=False, default=1)
    max_people = Column(Integer, nullable=False, default=1)
    independent_source_count = Column(Integer, nullable=False, default=1)
    verification_status = Column(String, nullable=False, default="SINGLE_SOURCE_READY")
    clarification_question = Column(Text, nullable=True)
    suggested_merge_cluster_id = Column(Integer, nullable=True)
    suggested_merge_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class ReliefPost(Base):
    __tablename__ = "relief_posts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    region = Column(String, nullable=False, index=True)
    food_packs = Column(Integer, nullable=False, default=0)
    water_liters = Column(Integer, nullable=False, default=0)
    medical_kits = Column(Integer, nullable=False, default=0)
    rescue_units = Column(Integer, nullable=False, default=0)


class DispatchPlan(Base):
    __tablename__ = "dispatch_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String, nullable=False, index=True)
    cluster_id = Column(Integer, ForeignKey("incident_clusters.id"), nullable=False, index=True)
    post_id = Column(Integer, ForeignKey("relief_posts.id"), nullable=False)
    allocated_items_json = Column(JSONB, nullable=False, default=dict)
    decision_status = Column(String, nullable=False, default="PENDING_APPROVAL")
    idempotency_key = Column(String, unique=True, nullable=True)
    trace_id = Column(String, nullable=False)
    used_fallback = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class AgentTrace(Base):
    __tablename__ = "agent_traces"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String, nullable=False, index=True)
    trace_id = Column(String, nullable=False, index=True)
    report_id = Column(Integer, nullable=True)
    stage = Column(String, nullable=False)
    input_summary = Column(Text, nullable=False)
    output_summary = Column(Text, nullable=False)
    duration_ms = Column(Float, nullable=False, default=0.0)
    fallback_used = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


settings = get_settings()
engine = create_engine(
    _normalize_database_url(settings.database_url),
    pool_pre_ping=True,
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    """Create all PostgreSQL tables if they do not exist."""
    Base.metadata.create_all(bind=engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_health(db: Session) -> bool:
    """Verify active PostgreSQL connection."""
    db.execute(text("SELECT 1"))
    return True
