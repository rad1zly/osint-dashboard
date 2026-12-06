"""Database models — SQLite (SQLAlchemy) untuk P1. Swap ke Postgres = ganti DATABASE_URL saja."""
import os
from datetime import datetime, timezone

from sqlalchemy import (
    Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, JSON, create_engine, Index
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DB_PATH = os.environ.get(
    "DATABASE_URL",
    "sqlite:///" + os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "osint.db"),
)
engine = create_engine(DB_PATH, connect_args={"check_same_thread": False, "timeout": 15} if DB_PATH.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Account(Base):
    __tablename__ = "accounts"
    id = Column(String, primary_key=True)  # "{handle}|{platform}"
    handle = Column(String, index=True)
    display_name = Column(String)
    platform = Column(String, index=True)
    profile_image = Column(String)
    tier = Column(String, index=True)  # tier1_amplifier / media / org_ngo / individu_watch / null
    first_seen = Column(DateTime, default=utcnow)
    last_seen = Column(DateTime, default=utcnow, onupdate=utcnow)


class AccountEvidenceCheck(Base):
    __tablename__ = "account_evidence_checks"
    account_id = Column(String, ForeignKey("accounts.id"), primary_key=True)
    next_check_at = Column(DateTime, nullable=False)


class Issue(Base):
    __tablename__ = "issues"
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True)
    query = Column(Text)  # boolean query MI API
    stance_target = Column(String, default="Pemerintah")
    category = Column(String, nullable=True)
    active = Column(Integer, default=1)


class IssueReference(Base):
    __tablename__ = "issue_references"
    issue_id = Column(Integer, ForeignKey("issues.id"), primary_key=True)
    kind = Column(String, nullable=False, index=True)
    source_url = Column(String, nullable=False)
    published_at = Column(DateTime)
    event_start = Column(DateTime)
    event_end = Column(DateTime)
    note = Column(Text)

class Post(Base):
    __tablename__ = "posts"
    id = Column(String, primary_key=True)  # id asli dari MI API
    account_id = Column(String, ForeignKey("accounts.id"), index=True)
    issue_id = Column(Integer, ForeignKey("issues.id"), index=True, nullable=True)
    content_text = Column(Text)
    post_type = Column(String, index=True)  # post / retweet / reply / ... (field `type` MI)
    platform = Column(String, index=True)
    url = Column(String)
    created_at = Column(DateTime, index=True)  # createdAt dari MI (WIB → UTC)
    likes = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    shares = Column(Integer, default=0)
    views = Column(Float, default=0)
    engagement = Column(Float, default=0)
    sentiment = Column(String, index=True)
    emotion = Column(String)
    history_topic = Column(JSON(none_as_null=True), nullable=True)
    raw = Column(JSON)  # baris mentah MI utk audit
    collected_at = Column(DateTime, default=utcnow)


Index("ix_posts_issue_account", Post.issue_id, Post.account_id)
Index("ix_posts_issue_created", Post.issue_id, Post.created_at)


class Interaction(Base):
    """Edge SNA hasil ekstraksi. type: mention | rt | reply | cooccur."""
    __tablename__ = "interactions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    source_account_id = Column(String, ForeignKey("accounts.id"), index=True)  # penulis post
    target_account_id = Column(String, ForeignKey("accounts.id"), index=True)  # yang di-mention/RT
    issue_id = Column(Integer, ForeignKey("issues.id"), index=True, nullable=True)
    type = Column(String, index=True)
    weight = Column(Integer, default=1)
    first_seen = Column(DateTime, default=utcnow)
    last_seen = Column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        UniqueConstraint("source_account_id", "target_account_id", "type", "issue_id", name="u_edge"),
    )


class StanceOverride(Base):
    """Koreksi manual / baseline laporan: basis='manual' (UI, prioritas tertinggi) atau
    'seed' (impor stance_seeds.json, prioritas di bawah manual, di atas aggregate)."""
    __tablename__ = "stance_overrides"
    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String, ForeignKey("accounts.id"), index=True)
    issue_id = Column(Integer, ForeignKey("issues.id"), nullable=True)  # null = global
    stance_score = Column(Float)  # -1 (kontra pemerintah) .. +1 (pro pemerintah)
    stance_target = Column(String, default="Pemerintah")
    basis = Column(String, default="manual")  # manual | seed
    source_quote = Column(Text, nullable=True)  # kutipan sumber (khusus seed)
    source_doc = Column(String, nullable=True)  # dokumen sumber (khusus seed)
    axis_note = Column(String, nullable=True)  # catatan translasi sumbu (mis. flip deck Wapres)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("account_id", "issue_id", name="u_stance"),)


def init_db() -> None:
    if engine.dialect.name == "sqlite":
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    for index in Post.__table__.indexes:
        index.create(engine, checkfirst=True)
    # Migrasi ringan untuk DB lama: tambah kolom seed kalau belum ada (SQLite ALTER).
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    cols = {c["name"] for c in insp.get_columns("stance_overrides")}
    with engine.begin() as conn:
        if "source_quote" not in cols:
            conn.execute(text("ALTER TABLE stance_overrides ADD COLUMN source_quote TEXT"))
        if "source_doc" not in cols:
            conn.execute(text("ALTER TABLE stance_overrides ADD COLUMN source_doc VARCHAR"))
        if "axis_note" not in cols:
            conn.execute(text("ALTER TABLE stance_overrides ADD COLUMN axis_note VARCHAR"))
    if "history_topic" not in {c["name"] for c in insp.get_columns("posts")}:
        with engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE posts ADD COLUMN history_topic JSON")
    camp_cols = {c["name"] for c in insp.get_columns("camps")}
    with engine.begin() as conn:
        if "content_keywords" not in camp_cols:
            conn.execute(text("ALTER TABLE camps ADD COLUMN content_keywords JSON"))
        if "coordination_signal" not in camp_cols:
            conn.execute(text("ALTER TABLE camps ADD COLUMN coordination_signal FLOAT"))
    if "category" not in {c["name"] for c in insp.get_columns("issues")}:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE issues ADD COLUMN category VARCHAR"))


class Camp(Base):
    """Kubu (Peta Kubu). Urutan hue_index menentukan warna di viewer (Okabe-Ito, FE-side)."""
    __tablename__ = "camps"
    id = Column(String, primary_key=True)  # "solo", "pdip", ...
    label = Column(String)
    camp_type = Column(String, default="patron")  # patron | party
    anchors = Column(JSON, default=list)  # [{account_id, note}] — disetujui Pak
    hue_index = Column(Integer, default=0)
    content_keywords = Column(JSON, default=list)  # leksikon Estimasi Condong (dinamis)
    coordination_signal = Column(Float, nullable=True)  # radialitas terbaik anggota (0..1)


class AccountCamp(Base):
    """Atribusi kubu per akun — selalu dgn skor + bukti, basis: manual > seed > computed."""
    __tablename__ = "account_camps"
    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String, ForeignKey("accounts.id"), index=True)
    camp_id = Column(String, ForeignKey("camps.id"), index=True)
    score = Column(Float, default=1.0)  # 0..1
    basis = Column(String, default="seed")  # manual | seed | computed
    evidence = Column(JSON, default=list)  # [{source, target, type, weight, issue}]
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("account_id", "camp_id", name="u_ac"),)


class RetrievedSupport(Base):
    __tablename__ = "retrieved_support"
    account_id = Column(String, ForeignKey("accounts.id"), primary_key=True)
    camp_id = Column(String, ForeignKey("camps.id"), primary_key=True)
    evidence = Column(JSON, nullable=False)


class AccountProfile(Base):
    """Profil terlaporkan (basis 'reported'): metadata + narasi manual dari deck/laporan.
    Sengaja terpisah dari statistik live — sumbernya manusia, bukan mesin."""
    __tablename__ = "account_profiles"
    account_id = Column(String, ForeignKey("accounts.id"), primary_key=True)
    data = Column(JSON)  # followers, bergabung, domisili, jenis_akun, narasi, dkk (blob mentah)
    source = Column(String)
    basis = Column(String, default="reported")
    imported_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class IdentityLink(Base):
    """Entity resolution §9b: beberapa akun-platform → satu orang (person_id).
    basis: 'auto' (handle sama lintas platform, confidence sedang) | 'manual' (merge oleh
    Pak di dossier — selalu menang, tidak ditimpa auto-link)."""
    __tablename__ = "identity_links"
    account_id = Column(String, ForeignKey("accounts.id"), primary_key=True)
    person_id = Column(String, index=True)
    basis = Column(String, default="auto")  # auto | manual
    confidence = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class User(Base):
    """Pengguna dashboard dengan RBAC: superadmin | admin | analyst."""
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="analyst", nullable=False)  # superadmin | admin | analyst
    active = Column(Integer, default=1)
    created_at = Column(DateTime, default=utcnow)
    last_login = Column(DateTime, nullable=True)


def get_session() -> Session:
    return SessionLocal()
