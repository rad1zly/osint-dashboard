"""FastAPI P1: /api/graph + /api/situation sesuai kontrak front-end. CORS terbuka (lokal)."""
import os
import hashlib
import logging
import json as _json
import shutil
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import httpx
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import case, func
from sqlalchemy.orm import load_only

from .account_identity import account_identity
from .auth import (
    VALID_ROLES, create_token, get_current_user, hash_password,
    require_roles, seed_default_users, user_to_dict, verify_password,
)
from .bot_filter import is_non_political_bot
from .buzzer_map import compute_buzzer_map
from .graph_service import build_graph, invalidate_cache
from .models import Account, Camp, AccountCamp, AccountProfile, Issue, IssueReference, Post, StanceOverride, User, get_session

app = FastAPI(title="OSINT Situational Dashboard API", version="0.4.0-scheduler")
APP_STARTED_AT = datetime.now(timezone.utc)  # deteksi proses basi: bandingkan dgn waktu deploy
app.state.last_cycle = None  # diisi scheduler in-process
app.state.last_successful_cycle = None
app.state.last_classify = None


@app.on_event("startup")
def _startup_init_db():
    # API juga harus memastikan schema terbaru (tabel/kolom baru) ada —
    # sebelumnya hanya collector yang init_db, tabel baru bikin API 500 "no such table".
    from .models import init_db
    from .camp_scoring import discard_unverified_computed_assignments
    init_db()
    s = get_session()
    try:
        seed_default_users(s)
        discard_unverified_computed_assignments(s)
    finally:
        s.close()


logger = logging.getLogger(__name__)
ADMIN_ROLES = ("superadmin", "admin")


def collect_scheduled_cycle() -> None:
    from .collector import run_collect_cycle

    try:
        stats = run_collect_cycle()
    except Exception as exc:
        logger.exception("Siklus collector gagal")
        stats = {"issues": {}, "baru_total": 0, "errors": [type(exc).__name__]}

    at = datetime.now(timezone.utc).isoformat()
    if stats["errors"]:
        status = "partial" if stats.get("successful_windows") else "failed"
    else:
        status = "ok" if stats.get("collection_succeeded") else "idle"
    app.state.last_cycle = {
        "at": at,
        "baru_total": stats["baru_total"],
        "errors": stats["errors"],
        "status": status,
        "account_evidence": stats.get("account_evidence"),
    }
    if stats.get("collection_succeeded"):
        app.state.last_successful_cycle = at
    if stats.get("classification") is not None or stats.get("classification_error"):
        app.state.last_classify = {
            "at": at,
            **stats.get("classification", {}),
            "error": stats.get("classification_error"),
        }
    if stats["errors"]:
        logger.warning("Kegagalan collector per jendela: %s", stats["errors"])
    bust_cache()


@app.on_event("startup")
def start_collector_scheduler():
    """Run collection and subsequent classification on the same worker."""
    if os.environ.get("COLLECT_SCHEDULER", "1") != "1":
        return
    first_delay_s = int(os.environ.get("COLLECT_FIRST_DELAY_S", "20"))
    interval_min = int(os.environ.get("COLLECT_INTERVAL_MIN", "60"))

    def _loop():
        try:
            from .actor_map import query_actor_map
            query_actor_map(limit=1)
        except Exception:
            pass
        time.sleep(first_delay_s)
        while True:
            collect_scheduled_cycle()
            time.sleep(interval_min * 60)

    threading.Thread(target=_loop, daemon=True, name="collector-scheduler").start()


def bust_cache() -> None:
    """Panggil setiap ada tulisan ke DB (collector/override) supaya graph di-recompute.
    Catatan: cache di-proses API; kalau collector jalan sebagai proses terpisah,
    fallback TTL 5 menit yang menang sampai scheduler pindah in-process (P2)."""
    invalidate_cache()
    try:
        from .buzzer_map import invalidate_buzzer_map
        invalidate_buzzer_map()
    except ImportError:
        pass
    try:
        from .actor_map import invalidate_actor_map
        invalidate_actor_map()
    except ImportError:
        pass


ALLOWED_ORIGINS = os.environ.get("CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================== Autentikasi & Manajemen Pengguna (RBAC) ====================

class LoginIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=3, max_length=128)


class ChangePasswordIn(BaseModel):
    old_password: str = Field(min_length=3, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class UserCreateIn(BaseModel):
    username: str = Field(min_length=3, max_length=48)
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="analyst")
    active: bool = True


class UserUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


@app.post("/api/auth/login")
def auth_login(body: LoginIn):
    session = get_session()
    try:
        seed_default_users(session)
        uname = body.username.strip().lower()
        user = session.query(User).filter(func.lower(User.username) == uname).one_or_none()
        if user is None or not verify_password(body.password, user.password_hash):
            raise HTTPException(401, "Username atau password salah")
        if not user.active:
            raise HTTPException(403, "Akun ini sedang dinonaktifkan oleh Superadmin")
        user.last_login = datetime.now(timezone.utc)
        session.commit()
        return {"token": create_token(user), "user": user_to_dict(user)}
    finally:
        session.close()


@app.get("/api/auth/me")
def auth_me(request: Request):
    session = get_session()
    try:
        user = get_current_user(request, session)
        if user is None:
            raise HTTPException(401, "Belum login atau sesi berakhir")
        return {"user": user_to_dict(user)}
    finally:
        session.close()


@app.post("/api/auth/change-password")
def auth_change_password(request: Request, body: ChangePasswordIn):
    session = get_session()
    try:
        user = get_current_user(request, session)
        if user is None:
            raise HTTPException(401, "Sesi login diperlukan")
        if not verify_password(body.old_password, user.password_hash):
            raise HTTPException(400, "Password lama tidak sesuai")
        user.password_hash = hash_password(body.new_password)
        session.commit()
        return {"ok": True, "message": "Password berhasil diperbarui"}
    finally:
        session.close()


@app.get("/api/users")
def users_list(request: Request):
    session = get_session()
    try:
        require_roles(request, session, ("superadmin",))
        rows = session.query(User).order_by(User.id).all()
        return {"users": [user_to_dict(u) for u in rows]}
    finally:
        session.close()


@app.post("/api/users", status_code=201)
def users_create(request: Request, body: UserCreateIn):
    session = get_session()
    try:
        require_roles(request, session, ("superadmin",))
        role = body.role.strip().lower()
        if role not in VALID_ROLES:
            raise HTTPException(422, f"Role harus salah satu dari: {', '.join(VALID_ROLES)}")
        uname = body.username.strip().lower()
        if session.query(User).filter(func.lower(User.username) == uname).one_or_none():
            raise HTTPException(409, f"Username '{uname}' sudah digunakan")
        u = User(
            username=uname,
            full_name=body.full_name.strip(),
            password_hash=hash_password(body.password),
            role=role,
            active=int(body.active),
        )
        session.add(u)
        session.commit()
        return {"user": user_to_dict(u)}
    finally:
        session.close()


@app.put("/api/users/{user_id}")
def users_update(user_id: int, request: Request, body: UserUpdateIn):
    session = get_session()
    try:
        require_roles(request, session, ("superadmin",))
        u = session.get(User, user_id)
        if u is None:
            raise HTTPException(404, "Pengguna tidak ditemukan")
        if body.role is not None:
            r = body.role.strip().lower()
            if r not in VALID_ROLES:
                raise HTTPException(422, f"Role tidak valid: {r}")
            if u.role == "superadmin" and r != "superadmin":
                other_sa = session.query(User).filter(
                    User.role == "superadmin", User.active == 1, User.id != u.id
                ).count()
                if other_sa == 0:
                    raise HTTPException(400, "Minimal harus ada satu Superadmin aktif")
            u.role = r
        if body.active is not None:
            if not body.active and u.role == "superadmin":
                other_sa = session.query(User).filter(
                    User.role == "superadmin", User.active == 1, User.id != u.id
                ).count()
                if other_sa == 0:
                    raise HTTPException(400, "Tidak dapat menonaktifkan Superadmin terakhir")
            u.active = int(body.active)
        if body.full_name is not None:
            u.full_name = body.full_name.strip()
        if body.password:
            u.password_hash = hash_password(body.password)
        session.commit()
        return {"user": user_to_dict(u)}
    finally:
        session.close()


@app.delete("/api/users/{user_id}")
def users_delete(user_id: int, request: Request):
    session = get_session()
    try:
        actor = require_roles(request, session, ("superadmin",))
        u = session.get(User, user_id)
        if u is None:
            raise HTTPException(404, "Pengguna tidak ditemukan")
        if actor and actor.id == u.id:
            raise HTTPException(400, "Tidak dapat menghapus akun sendiri")
        if u.role == "superadmin":
            other_sa = session.query(User).filter(
                User.role == "superadmin", User.active == 1, User.id != u.id
            ).count()
            if other_sa == 0:
                raise HTTPException(400, "Tidak dapat menghapus Superadmin terakhir")
        session.delete(u)
        session.commit()
        return {"deleted": user_id}
    finally:
        session.close()


@app.get("/api/health")
def health():
    session = get_session()
    try:
        return {
            "status": "ok",
            "version": app.version,
            "started_at": APP_STARTED_AT.isoformat(),  # kalau lebih tua dari deploy terakhir = proses basi
            "last_cycle": app.state.last_cycle,
            "last_successful_cycle": app.state.last_successful_cycle,
            "last_classify": app.state.last_classify,
            "accounts": session.query(Account).count(),
            "posts": session.query(Post).count(),
            "issues": session.query(Issue).count(),
        }
    finally:
        session.close()


@app.get("/api/graph")
def graph(
    issue: str | None = Query(None, description="nama isu (issues.name); kosong = semua"),
    from_ms: str | None = None,
    to_ms: str | None = None,
    include_seeds: int = Query(0, description="alias lama dari include_baseline"),
    include_baseline: int = Query(0, description="1 = akun ber-baseline (stance/kubu) nonaktif ikut jadi node"),
    platforms: str | None = Query(None, description="filter platform, dipisah koma: twitter,tiktok"),
    recorded: bool = Query(False, description="Gunakan seluruh rentang postingan yang terekam untuk satu isu"),
    merge_platforms: int = Query(0, description="§9b: 1 = akun ter-link lintas platform digabung jadi satu orang"),
):
    if recorded:
        if not issue:
            raise HTTPException(422, "Graf rekaman harus memilih satu isu")
        with get_session() as session:
            first, last = session.query(func.min(Post.created_at), func.max(Post.created_at)).join(
                Issue, Issue.id == Post.issue_id,
            ).filter(Issue.name == issue).one()
        if first is None or last is None:
            return {"nodes": [], "edges": []}
        from_ms = str(int(first.replace(tzinfo=timezone.utc).timestamp() * 1000))
        to_ms = str(int(last.replace(tzinfo=timezone.utc).timestamp() * 1000))
    flag = bool(include_baseline or include_seeds) and not recorded
    plat_list = [p.strip().lower() for p in platforms.split(",") if p.strip()] if platforms else None
    return build_graph(issue, from_ms, to_ms, include_seeds=flag,
                       platforms=plat_list, merge_platforms=bool(merge_platforms))


@app.get("/api/camps")
def camps():
    """Daftar kubu utk legend viewer (Okabe-Ito hue = urutan camps.json)."""
    session = get_session()
    try:
        out = []
        for cp in session.query(Camp).order_by(Camp.hue_index).all():
            members = session.query(AccountCamp).filter_by(camp_id=cp.id).count()
            out.append({
                "id": cp.id, "label": cp.label, "type": cp.camp_type,
                "hue_index": cp.hue_index, "anchors": cp.anchors or [],
                "members": members,
                "coordination_signal": cp.coordination_signal,
            })
        return {"camps": out}
    finally:
        session.close()


@app.get("/api/topics")
def topics_list(include_engagement: bool = False):
    """Daftar topik pemantauan dan, bila diminta, engagement dalam 24 jam."""
    with get_session() as session:
        aggregates = [Post.issue_id, func.count().label("total")]
        if include_engagement:
            since = datetime.now(timezone.utc) - timedelta(hours=24)
            aggregates.append(func.sum(case(
                (Post.created_at >= since, func.coalesce(Post.engagement, 0)),
                else_=0,
            )).label("engagement_24h"))
        metrics = session.query(*aggregates).filter(Post.issue_id.isnot(None)).group_by(Post.issue_id).subquery()
        columns = [Issue, func.coalesce(metrics.c.total, 0), IssueReference]
        if include_engagement:
            columns.append(func.coalesce(metrics.c.engagement_24h, 0))
        rows = session.query(*columns).outerjoin(metrics, metrics.c.issue_id == Issue.id).outerjoin(
            IssueReference, IssueReference.issue_id == Issue.id,
        ).order_by(Issue.id)
        out = []
        for issue, count, reference, *recent in rows:
            item = {"id": issue.id, "name": issue.name, "query": issue.query,
                    "stance_target": issue.stance_target, "active": bool(issue.active),
                    "category": issue.category,
                    "posts_collected": count}
            if include_engagement:
                item["engagement_24h"] = recent[0]
            if reference:
                item["reference"] = {"kind": reference.kind, "url": reference.source_url,
                                     "event_start": reference.event_start, "event_end": reference.event_end,
                                     "published_at": _iso_utc(reference.published_at),
                                     "note": reference.note}
            out.append(item)
        return {"topics": out}


class TopicIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    query: str = Field(min_length=3, description="keyword boolean utk MI API, cth: '\"Komdigi\" AND \"blokir\"'")
    stance_target: str = "Pemerintah"
    category: Literal["political", "general"] | None = None
    active: bool = True


@app.post("/api/topics", status_code=201)
def topics_create(request: Request, body: TopicIn):
    """Tambah topik baru — collector mulai memantau otomatis di siklus berikutnya."""
    session = get_session()
    try:
        require_roles(request, session, ("superadmin", "admin"))
        if session.query(Issue).filter_by(name=body.name).one_or_none():
            raise HTTPException(409, f"topik '{body.name}' sudah ada")
        iss = Issue(name=body.name, query=body.query,
                    stance_target=body.stance_target, active=int(body.active), category=body.category)
        session.add(iss)
        session.commit()
        bust_cache()
        return {"id": iss.id, "name": iss.name, "query": iss.query,
                "stance_target": iss.stance_target, "active": bool(iss.active), "category": iss.category}
    finally:
        session.close()


@app.put("/api/topics/{topic_id}")
def topics_update(topic_id: int, request: Request, body: TopicIn):
    """Ubah topik (nama/keyword/sumbu stance/aktif). Perubahan keyword efektif di poll berikutnya."""
    session = get_session()
    try:
        require_roles(request, session, ("superadmin", "admin"))
        iss = session.get(Issue, topic_id)
        if iss is None:
            raise HTTPException(404, f"topik tidak ditemukan: {topic_id}")
        dup = session.query(Issue).filter(Issue.name == body.name, Issue.id != topic_id).one_or_none()
        if dup:
            raise HTTPException(409, f"topik '{body.name}' sudah ada")
        iss.name, iss.query = body.name, body.query
        iss.stance_target, iss.active = body.stance_target, int(body.active)
        if "category" in body.model_fields_set:
            iss.category = body.category
        session.commit()
        bust_cache()
        return {"id": iss.id, "name": iss.name, "query": iss.query,
                "stance_target": iss.stance_target, "active": bool(iss.active), "category": iss.category}
    finally:
        session.close()


@app.delete("/api/topics/{topic_id}")
def topics_delete(topic_id: int, request: Request):
    """Hapus topik. 0 post → hapus permanen; ada post → deactivate (data historis tetap,
    collector berhenti memantau). Respons menjelaskan aksi yang diambil."""
    session = get_session()
    try:
        require_roles(request, session, ("superadmin", "admin"))
        iss = session.get(Issue, topic_id)
        if iss is None:
            raise HTTPException(404, f"topik tidak ditemukan: {topic_id}")
        n_posts = session.query(Post).filter(Post.issue_id == topic_id).count()
        if n_posts == 0:
            session.delete(iss)
            action = "deleted"
        else:
            iss.active = 0
            action = "deactivated"
        session.commit()
        bust_cache()
        return {"id": topic_id, "name": iss.name, "action": action, "posts_kept": n_posts}
    finally:
        session.close()


@app.post("/api/identity/auto_link")
def identity_auto_link(request: Request):
    """§9b auto-link: handle sama di ≥2 platform (keduanya ada postnya) → digabung
    dengan confidence 0.7. Akun ber-merge manual dilindungi."""
    from .identity import auto_link_accounts
    session = get_session()
    try:
        require_roles(request, session, ADMIN_ROLES)
        result = auto_link_accounts(session)
        bust_cache()
        return result
    finally:
        session.close()


class MergeIn(BaseModel):
    account_ids: list[str] = Field(min_length=2, description="id akun (handle|platform) yang digabung jadi satu orang")


@app.post("/api/identity/merge")
def identity_merge(request: Request, body: MergeIn):
    """§9b merge manual — basis 'manual', selalu menang atas auto-link."""
    from .identity import merge_accounts
    session = get_session()
    try:
        require_roles(request, session, ADMIN_ROLES)
        result = merge_accounts(session, body.account_ids)
        bust_cache()
        return result
    finally:
        session.close()


class UnmergeIn(BaseModel):
    account_ids: list[str] = Field(min_length=1)


@app.post("/api/identity/unmerge")
def identity_unmerge(request: Request, body: UnmergeIn):
    """Lepaskan akun dari person (kembali jadi node akun terpisah)."""
    from .identity import unmerge_accounts
    session = get_session()
    try:
        require_roles(request, session, ADMIN_ROLES)
        n = unmerge_accounts(session, body.account_ids)
        bust_cache()
        return {"unmerged": n}
    finally:
        session.close()


@app.get("/api/camps/config")
def camps_config_get():
    """Baca konfigurasi kubu (camps.json) — untuk form CRUD kubu di UI.
    Source of truth = file; DB hanya turunannya (di-reimport tiap siklus)."""
    p = Path(os.environ.get("CAMPS_CONFIG_FILE", os.path.expanduser("~/osint-dashboard/camps.json")))
    if not p.exists():
        raise HTTPException(404, f"config tidak ditemukan: {p}")
    return _json.loads(p.read_text())


@app.put("/api/camps/config")
def camps_config_put(request: Request, body: dict = Body(...)):
    """Tulis konfigurasi kubu (full array camps) → backup file lama → re-import ke DB
    → bust cache. Validasi minimal: camps harus array, tiap camp butuh id + label.
    Field opsional: type, anchors, seed_accounts, content_keywords (semua key lain ikut tersimpan)."""
    _s = get_session()
    try:
        require_roles(request, _s, ("superadmin", "admin"))
    finally:
        _s.close()
    camps = body.get("camps")
    if not isinstance(camps, list) or not camps:
        raise HTTPException(422, "'camps' harus array dan tidak boleh kosong")
    seen = set()
    for c in camps:
        if not isinstance(c, dict) or not c.get("id") or not c.get("label"):
            raise HTTPException(422, "tiap camp butuh 'id' dan 'label'")
        if c["id"] in seen:
            raise HTTPException(422, f"id kubu duplikat: {c['id']}")
        seen.add(c["id"])
    p = Path(os.environ.get("CAMPS_CONFIG_FILE", os.path.expanduser("~/osint-dashboard/camps.json")))
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        shutil.copy2(p, p.with_suffix(".json.bak"))  # backup sebelum timpa
    p.write_text(_json.dumps(body, ensure_ascii=False, indent=2))
    from .collector import import_camps
    session = get_session()
    try:
        summary = import_camps(session, path=str(p))
    finally:
        session.close()
    bust_cache()
    return {"saved": str(p), "backup": str(p.with_suffix(".json.bak")), "import": summary}


@app.get("/api/buzzer_map")
def buzzer_map(limit: int = Query(10, ge=1, le=100), offset: int = Query(0, ge=0)):
    """Matriks, ringkasan nasional, kandidat, dan satu halaman akun."""
    return compute_buzzer_map(limit, offset)


@app.get("/api/actor_map")
def actor_map_ep(
    request: Request,
    role: str = Query("all", pattern="^(all|originator|creator|amplifier)$"),
    pole: str = Query("all", pattern="^(all|oposisi|pro_pemerintah|antar_faksi|belum_terarah)$"),
    camp: str = Query("all"),
    relation: str = Query("any", pattern="^(any|support|attack)$"),
    issue: str | None = None,
    platform: str | None = None,
    q: str | None = None,
    limit: int = Query(40, ge=1, le=150),
    offset: int = Query(0, ge=0),
):
    """Peta komprehensif aktor pengangkat isu politik, posisi oposisi/pro-pemerintah, serta pihak yang didukung & diserang."""
    from .actor_map import query_actor_map
    with get_session() as session:
        require_roles(request, session, VALID_ROLES)
    return query_actor_map(
        role=role, pole=pole, camp=camp, relation=relation,
        issue=issue, platform=platform, q=q, limit=limit, offset=offset,
    )


@app.get("/api/issue_actors")
def issue_actors_ep(
    request: Request,
    issue: str = Query(..., min_length=1),
    camp: str = "all",
    tone: str | None = Query(None, pattern="^(negative|positive|neutral)$"),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    from .issue_actors import issue_actor_page

    with get_session() as session:
        require_roles(request, session, VALID_ROLES)
        topic = session.query(Issue).filter_by(name=issue).one_or_none()
        if topic is None:
            raise HTTPException(404, "Isu tidak ditemukan")
        return issue_actor_page(session, topic, camp, tone, limit, offset)


def _iso_utc(dt):
    """ISO string eksplisit UTC (suffix +00:00) — SQLite mengembalikan naive datetime,
    tanpa ini consumer bisa membacanya sebagai waktu lokal (salah 7 jam di WIB)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


@app.post("/api/trends/sync")
def trends_sync_ep(request: Request):
    """Sinkronkan isu politik Indonesia dari media online dan percakapan sosial."""
    from .trend_sync import sync_trending_topics
    session = get_session()
    try:
        require_roles(request, session, ADMIN_ROLES)
        res = sync_trending_topics(session)
        bust_cache()
        return res
    finally:
        session.close()


@app.get("/api/trends")
def trends(hours: int = Query(24, ge=1, le=720), limit: int = Query(12, ge=1, le=30)):
    """Deteksi tema/hashtag/frasa yang sedang ramai (trending) pada jendela 24 jam atau 7 hari,
    dibandingkan periode sebelumnya — operator bisa langsung mempromosikan tren menjadi Topik Pantauan."""
    import re as _re
    from .context_matcher import clean_post_text

    now_utc = datetime.now(timezone.utc)
    since = now_utc - timedelta(hours=hours)
    prev_since = since - timedelta(hours=hours)

    STOPWORDS = {
        "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan", "pada", "adalah",
        "tidak", "tak", "bukan", "juga", "sudah", "akan", "bisa", "ada", "atau", "kalau",
        "kalo", "karena", "karna", "tapi", "tetapi", "namun", "oleh", "sebagai", "dalam",
        "saat", "ketika", "lebih", "sangat", "hanya", "cuma", "masih", "belum", "harus",
        "mau", "ingin", "agar", "supaya", "jadi", "menjadi", "seperti", "bahwa", "bagi",
        "para", "semua", "setiap", "banyak", "sedikit", "lain", "nya", "kita", "kami",
        "mereka", "saya", "aku", "kamu", "anda", "dia", "beliau", "orang", "kalau", "buat",
        "lagi", "terus", "aja", "saja", "kok", "sih", "nih", "deh", "dong", "kan", "loh",
        "yah", "yaa", "iya", "gak", "ga", "nggak", "enggak", "tdk", "yg", "dg", "dgn", "utk",
        "dr", "jd", "jg", "krn", "tp", "sm", "sama", "apa", "siapa", "mana", "kenapa", "gimana",
        "bagaimana", "kapan", "berapa", "hari", "tahun", "bulan", "minggu", "waktu", "baru",
        "lama", "besar", "kecil", "baik", "buruk", "benar", "salah", "satu", "dua", "tiga",
        "indonesia", "berita", "info", "viral", "fyp", "foryou", "foryoupage", "trending",
        "tiktok", "twitter", "instagram", "threads", "video", "foto", "share", "like", "comment",
        "follow", "subscribe", "link", "bio", "cek", "lihat", "baca", "selengkapnya", "breaking",
        "news", "update", "terbaru", "hariini", "the", "and", "for", "with", "that", "this", "from",
    }
    TAG_RE = _re.compile(r"#([A-Za-z][A-Za-z0-9_]{2,32})")
    WORD_RE = _re.compile(r"[a-zA-Z]{3,24}")

    session = get_session()
    try:
        active_issues = session.query(Issue).filter_by(active=1).all()
        monitored_blobs = [f"{iss.name} {iss.query}".lower() for iss in active_issues]

        cur_posts = session.query(Post.content_text, Post.sentiment, Post.engagement).filter(
            Post.created_at >= since, Post.content_text.isnot(None)
        ).all()
        prev_posts = session.query(Post.content_text).filter(
            Post.created_at >= prev_since, Post.created_at < since, Post.content_text.isnot(None)
        ).all()

        cur_tag: Counter = Counter()
        cur_tag_neg: Counter = Counter()
        cur_tag_eng: defaultdict[str, float] = defaultdict(float)
        cur_bi: Counter = Counter()
        cur_bi_neg: Counter = Counter()
        cur_bi_eng: defaultdict[str, float] = defaultdict(float)

        for text, sent, eng in cur_posts:
            cleaned = clean_post_text(text)
            is_neg = (sent or "").lower() == "negative"
            e_val = float(eng or 0)
            seen_tags = set()
            for t in TAG_RE.findall(cleaned):
                tl = t.lower()
                if tl in STOPWORDS or tl in seen_tags:
                    continue
                seen_tags.add(tl)
                cur_tag[tl] += 1
                if is_neg:
                    cur_tag_neg[tl] += 1
                cur_tag_eng[tl] += e_val

            words = [w.lower() for w in WORD_RE.findall(_re.sub(r"[@#]\w+", " ", cleaned))]
            words = [w for w in words if w not in STOPWORDS]
            seen_bi = set()
            for a, b in zip(words, words[1:]):
                if a == b:
                    continue
                bg = f"{a} {b}"
                if bg in seen_bi:
                    continue
                seen_bi.add(bg)
                cur_bi[bg] += 1
                if is_neg:
                    cur_bi_neg[bg] += 1
                cur_bi_eng[bg] += e_val

        prev_tag: Counter = Counter()
        prev_bi: Counter = Counter()
        for (text,) in prev_posts:
            cleaned = clean_post_text(text)
            for t in set(x.lower() for x in TAG_RE.findall(cleaned)):
                if t not in STOPWORDS:
                    prev_tag[t] += 1
            words = [w.lower() for w in WORD_RE.findall(_re.sub(r"[@#]\w+", " ", cleaned)) if w not in STOPWORDS]
            for bg in set(f"{a} {b}" for a, b in zip(words, words[1:]) if a != b):
                prev_bi[bg] += 1

        candidates = []
        min_count = 3 if hours <= 24 else 6
        for tag, cnt in cur_tag.most_common(40):
            if cnt < min_count:
                continue
            pv = prev_tag.get(tag, 0)
            growth = round(((cnt - pv) / pv) * 100, 1) if pv > 0 else None
            score = cnt * (1.6 if pv == 0 else min(3.0, 1.0 + max(0, (cnt - pv) / max(pv, 1))))
            candidates.append({
                "term": f"#{tag}",
                "kind": "hashtag",
                "posts": cnt,
                "prev_posts": pv,
                "growth_pct": growth,
                "is_new": pv == 0,
                "negative_share": round(cur_tag_neg[tag] / cnt, 3),
                "engagement": round(cur_tag_eng[tag], 1),
                "already_monitored": any(tag in blob for blob in monitored_blobs),
                "suggested_query": f'"#{tag}" OR "{tag}"',
                "_score": score,
            })

        for bg, cnt in cur_bi.most_common(50):
            if cnt < max(min_count + 2, 5):
                continue
            pv = prev_bi.get(bg, 0)
            growth = round(((cnt - pv) / pv) * 100, 1) if pv > 0 else None
            score = cnt * 0.9 * (1.5 if pv == 0 else min(2.5, 1.0 + max(0, (cnt - pv) / max(pv, 1))))
            candidates.append({
                "term": bg,
                "kind": "phrase",
                "posts": cnt,
                "prev_posts": pv,
                "growth_pct": growth,
                "is_new": pv == 0,
                "negative_share": round(cur_bi_neg[bg] / cnt, 3),
                "engagement": round(cur_bi_eng[bg], 1),
                "already_monitored": any(bg in blob for blob in monitored_blobs),
                "suggested_query": f'"{bg}"',
                "_score": score,
            })

        candidates.sort(key=lambda x: (-x["_score"], -x["posts"]))
        out = [{k: v for k, v in c.items() if k != "_score"} for c in candidates[:limit]]
        return {"hours": hours, "total_scanned_posts": len(cur_posts), "trends": out}
    finally:
        session.close()


@app.get("/api/situation")
def situation(hours: int = 24):
    """Panel 'Situasi Ruang Siber': ringkasan per isu (volume, tren, sentimen, amplifikator top)."""
    now_utc = datetime.now(timezone.utc)
    since = now_utc - timedelta(hours=hours)
    prev_since = since - timedelta(hours=hours)
    session = get_session()
    try:
        latest_collected = session.query(func.max(Post.collected_at)).filter(Post.issue_id.isnot(None)).scalar()
        out = []
        for iss in session.query(Issue).filter_by(active=1).all():
            posts = session.query(Post).filter(Post.issue_id == iss.id, Post.created_at >= since).all()
            if not posts:
                continue
            prev_count = session.query(func.count(Post.id)).filter(
                Post.issue_id == iss.id,
                Post.created_at >= prev_since,
                Post.created_at < since,
            ).scalar() or 0
            sent = Counter((p.sentiment or "").lower() for p in posts)
            plat = Counter(p.platform for p in posts)
            per_acc = defaultdict(lambda: [0, 0.0])  # account_id -> [n_posts, sum_engagement]
            for p in posts:
                per_acc[p.account_id][0] += 1
                per_acc[p.account_id][1] += p.engagement or 0
            top = sorted(per_acc.items(), key=lambda kv: kv[1][1], reverse=True)[:5]
            accs = {a.id: a for a in session.query(Account).filter(
                Account.id.in_([k for k, _ in top])).all()} if top else {}
            total = len(posts)
            pos_n = sent.get("positive", 0)
            neu_n = sent.get("neutral", 0)
            neg_n = sent.get("negative", 0)
            pos_share = round(pos_n / total, 3) if total else 0
            neg_share = round(neg_n / total, 3) if total else 0
            trend_pct = round(((total - prev_count) / prev_count) * 100, 1) if prev_count > 0 else 0.0
            out.append({
                "issue": iss.name, "issue_id": iss.id,
                "posts": total,
                "trend_pct": trend_pct,
                "sentiment": {"positive": pos_n, "neutral": neu_n, "negative": neg_n},
                "positive_share": pos_share,
                "negative_share": neg_share,
                "stance_pro": pos_share,
                "stance_kontra": neg_share,
                "platform_distribution": dict(plat.most_common()),
                "top_amplifiers": [
                    {"id": k, "label": accs[k].handle if k in accs else k,
                     "posts": v[0], "engagement": round(v[1], 1)} for k, v in top],
            })
        out.sort(key=lambda x: x["posts"], reverse=True)
        return {"hours": hours, "generated_at": int(datetime.now(timezone.utc).timestamp() * 1000),
                "latest_collected_at": _iso_utc(latest_collected),
                "collector": app.state.last_cycle,
                "last_successful_cycle": app.state.last_successful_cycle,
                "issues": out}
    finally:
        session.close()


@app.get("/api/issue_participants")
def issue_participants_ep(
    request: Request,
    issue: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=20),
    focus: str | None = None,
    named_only: bool = False,
    hide_media: bool = False,
    amplifier_offset: int = Query(0, ge=0),
    amplifier_kind: str | None = Query(None, pattern="^(original|repost_only)$"),
    include_signals: bool = False,
    signal_offset: int = Query(0, ge=0),
    include_links: bool = False,
):
    from .issue_participants import issue_participants

    with get_session() as session:
        require_roles(request, session, VALID_ROLES)
        topic = session.query(Issue).filter_by(name=issue).one_or_none()
        if topic is None:
            raise HTTPException(404, "Isu tidak ditemukan")
        return issue_participants(
            session, topic, limit, focus, amplifier_offset, amplifier_kind, named_only, include_signals, signal_offset,
            include_links, hide_media=hide_media,
        )


@app.get("/api/accounts")
def accounts_list(
    q: str | None = Query(None, description="cari handle atau display_name"),
    camp: str = Query("all", description="all | unassigned | <camp_id>"),
    platform: str | None = Query(None, description="filter platform"),
    sort: str = Query("posts", description="posts | engagement | recent | handle"),
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Direktori akun untuk identifikasi, pengelompokan kubu, dan pendalaman."""
    session = get_session()
    try:
        camps_rows = session.query(Camp).order_by(Camp.hue_index).all()
        camps_out = [
            {
                "id": cp.id, "label": cp.label, "type": cp.camp_type,
                "hue_index": cp.hue_index, "content_keywords": cp.content_keywords or [],
            }
            for cp in camps_rows
        ]
        # Agregat post per akun
        post_agg = {
            row[0]: {"posts_count": int(row[1] or 0), "engagement_total": round(float(row[2] or 0), 1), "last_post": row[3]}
            for row in session.query(
                Post.account_id,
                func.count(Post.id),
                func.sum(Post.engagement),
                func.max(Post.created_at),
            ).group_by(Post.account_id).all()
        }
        # Atribusi kubu per akun
        rank = {"manual": 0, "seed": 1, "computed": 2}
        ac_by_acc: dict[str, list[dict]] = defaultdict(list)
        camp_counts: Counter = Counter()
        for ac in session.query(AccountCamp).all():
            ac_by_acc[ac.account_id].append({
                "camp": ac.camp_id, "score": ac.score, "basis": ac.basis,
                "evidence": ac.evidence or [],
            })
        for aid, lst in ac_by_acc.items():
            lst.sort(key=lambda x: (rank.get(x["basis"], 3), -(x["score"] or 0)))
            if lst:
                camp_counts[lst[0]["camp"]] += 1

        # The directory is account-wide. Issue notes belong to issue views.
        ov_by_acc: dict[str, StanceOverride] = {}
        for ov in session.query(StanceOverride).filter(
            StanceOverride.issue_id.is_(None), StanceOverride.stance_score.isnot(None),
        ).order_by(case((StanceOverride.basis == "manual", 0), else_=1),
                   StanceOverride.updated_at.desc().nulls_last(), StanceOverride.id.desc()):
            ov_by_acc.setdefault(ov.account_id, ov)

        all_accs = [a for a in session.query(Account).all() if not is_non_political_bot(a.handle or a.id)]
        total_accounts = len(all_accs)
        grouped_count = sum(1 for a in all_accs if a.id in ac_by_acc)
        unassigned_count = total_accounts - grouped_count

        # Filter
        q_low = (q or "").strip().lower()
        plat_low = (platform or "").strip().lower()
        filtered = []
        for a in all_accs:
            if q_low and q_low not in (a.handle or "").lower() and q_low not in (a.display_name or "").lower():
                continue
            if plat_low and (a.platform or "").lower() != plat_low:
                continue
            ac_list = ac_by_acc.get(a.id, [])
            if camp == "unassigned" and ac_list:
                continue
            if camp not in ("all", "unassigned") and not any(x["camp"] == camp for x in ac_list):
                continue
            pa = post_agg.get(a.id, {"posts_count": 0, "engagement_total": 0.0, "last_post": None})
            filtered.append((a, ac_list, pa))

        # Sort
        if sort == "engagement":
            filtered.sort(key=lambda t: (-t[2]["engagement_total"], -t[2]["posts_count"], (t[0].handle or "").lower()))
        elif sort == "recent":
            min_dt = datetime.min.replace(tzinfo=timezone.utc)
            def _dt(x):
                d = x[2]["last_post"] or x[0].last_seen
                if d is None:
                    return min_dt
                return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
            filtered.sort(key=lambda t: _dt(t), reverse=True)
        elif sort == "handle":
            filtered.sort(key=lambda t: (t[0].handle or "").lower())
        else:
            filtered.sort(key=lambda t: (-t[2]["posts_count"], -t[2]["engagement_total"], (t[0].handle or "").lower()))

        total_filtered = len(filtered)
        page = filtered[offset: offset + limit]

        # Hitung lean_estimate hanya untuk halaman aktif (hemat CPU)
        from .lean import estimate_lean
        items = []
        for a, ac_list, pa in page:
            ov = ov_by_acc.get(a.id)
            lean = None
            if pa["posts_count"] > 0:
                try:
                    lean = estimate_lean(session, a.id)
                except Exception:
                    lean = None
            items.append({
                "id": a.id,
                "handle": a.handle,
                "label": a.handle or a.id,
                "display_name": a.display_name,
                "platform": a.platform,
                "tier": a.tier,
                "profile_image": a.profile_image,
                "posts_count": pa["posts_count"],
                "engagement_total": pa["engagement_total"],
                "first_seen": _iso_utc(a.first_seen),
                "last_seen": _iso_utc(pa["last_post"] or a.last_seen),
                "camp": ac_list[0]["camp"] if ac_list else None,
                "camps": ac_list,
                "stance_score": ov.stance_score if ov else None,
                "stance_basis": ov.basis if ov else "insufficient",
                "lean_estimate": lean,
            })

        return {
            "total": total_filtered,
            "limit": limit,
            "offset": offset,
            "summary": {
                "total_accounts": total_accounts,
                "grouped_count": grouped_count,
                "unassigned_count": unassigned_count,
                "camp_counts": dict(camp_counts),
            },
            "camps": camps_out,
            "accounts": items,
        }
    finally:
        session.close()


@app.get("/api/accounts/{account_id}/posts")
def account_posts(
    request: Request,
    account_id: str,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    sentiment: str | None = Query(None, description="positive | neutral | negative"),
    issue: str | None = None,
    kind: str | None = Query(None, pattern="^(original|quote|repost|reply|unknown)$"),
    order: str = Query("recent", pattern="^(recent|oldest|engagement)$"),
    camp_only: int = Query(0, description="1 = hanya post yang memuat keyword kubu"),
):
    """Riwayat postingan akun + deteksi keyword kubu & konteks reply untuk pendalaman track record."""
    from .context_matcher import analyze_post_camps, evidence_fingerprint
    from .issue_participants import post_kind_expression
    session = get_session()
    try:
        require_roles(request, session, VALID_ROLES)
        acc = session.get(Account, account_id)
        if acc is None:
            raise HTTPException(404, f"account not found: {account_id}")
        camps = session.query(Camp).order_by(Camp.hue_index).all()
        issues_by_id = {iss.id: iss.name for iss in session.query(Issue).all()}

        # Peta handle -> camp_id (untuk membaca konteks jika post adalah reply ke akun berkubu)
        handle_camp_map: dict[str, str] = {}
        for ac in session.query(AccountCamp).filter(AccountCamp.basis.in_(("manual", "seed"))).all():
            h = ac.account_id.split("|", 1)[0].lower()
            handle_camp_map[h] = ac.camp_id

        q = session.query(Post, post_kind_expression()).filter(Post.account_id == account_id)
        if issue is not None:
            topic = session.query(Issue).filter_by(name=issue).one_or_none()
            if topic is None:
                raise HTTPException(404, "Isu tidak ditemukan")
            q = q.filter(Post.issue_id == topic.id)
        sorts = {
            "engagement": (Post.engagement.desc().nulls_last(), Post.created_at.asc().nulls_last()),
            "oldest": (Post.created_at.asc().nulls_last(),),
            "recent": (Post.created_at.desc().nulls_last(),),
        }
        posts = q.options(load_only(
            Post.content_text, Post.post_type, Post.platform, Post.url, Post.created_at,
            Post.sentiment, Post.engagement, Post.likes, Post.comments, Post.shares, Post.issue_id,
        )).order_by(*sorts[order], Post.id).yield_per(200)

        annotated = []
        by_camp: dict[str, dict] = defaultdict(lambda: {"support": 0, "attack": 0, "neutral": 0, "posts": 0})
        by_issue: Counter = Counter()
        authored_targets: dict[str, Counter] = defaultdict(Counter)
        authored_texts: set[str] = set()
        matched_total = 0

        total = total_filtered = 0
        for p, post_kind in posts:
            total += 1
            text = p.content_text or ""
            sent_low = (p.sentiment or "").lower()
            matched_camps, reply_targets = analyze_post_camps(
                text, p.sentiment, p.post_type, camps, handle_camp_map
            )
            if issue is not None and post_kind in ("original", "reply") and matched_camps:
                key = evidence_fingerprint(text)
                if key not in authored_texts:
                    authored_texts.add(key)
                    for target in matched_camps:
                        if target["via"] == "reply_target":
                            continue
                        counts = authored_targets[target["camp_id"]]
                        counts["mentions"] += 1
                        if "membela" in target["directions"]:
                            counts["support"] += 1
                        if "menyerang" in target["directions"]:
                            counts["criticism"] += 1
                        if target["direction"] == "campuran":
                            counts["mixed"] += 1
            for mc in matched_camps:
                cid = mc["camp_id"]
                by_camp[cid]["posts"] += 1
                if "menyerang" in mc["directions"]:
                    by_camp[cid]["attack"] += 1
                if "membela" in mc["directions"]:
                    by_camp[cid]["support"] += 1
                if not mc["directions"]:
                    by_camp[cid]["neutral"] += 1

            iss_name = issues_by_id.get(p.issue_id) if p.issue_id else None
            if iss_name:
                by_issue[iss_name] += 1
            if matched_camps:
                matched_total += 1

            if kind and post_kind != kind:
                continue
            if sentiment and sent_low != sentiment.lower():
                continue
            if camp_only and not matched_camps:
                continue

            position = total_filtered
            total_filtered += 1
            if position < offset or len(annotated) >= limit:
                continue

            annotated.append({
                "id": p.id,
                "content_text": text,
                "post_type": p.post_type,
                "kind": post_kind,
                "reply_targets": reply_targets,
                "platform": p.platform,
                "url": p.url,
                "created_at": _iso_utc(p.created_at),
                "sentiment": p.sentiment,
                "engagement": p.engagement or 0,
                "likes": p.likes or 0,
                "comments": p.comments or 0,
                "shares": p.shares or 0,
                "issue_name": iss_name,
                "matched_camps": matched_camps,
            })

        # Fallback: jika mode global (issue=None) dan post langsung 0, rekonstruksi twit viral yang di-RT akun lain (`RT @handle: ...`)
        if issue is None and total == 0 and acc.handle and (acc.platform or "").lower() == "twitter":
            import re as _re
            prefix = f"rt @{acc.handle.casefold()}:"
            rt_prefix = _re.compile(r"^\s*RT\s+@([\w.]+):\s*", _re.I)
            rt_rows = session.query(
                Post.content_text, Post.created_at, Post.sentiment, Post.issue_id, Post.url,
            ).filter(func.lower(func.ltrim(Post.content_text)).startswith(prefix, autoescape=True),
                     post_kind_expression() == "repost").order_by(Post.created_at.desc(), Post.id).limit(600).all()
            grouped_rt: dict[str, dict] = {}
            for r_txt, r_dt, r_sent, r_iid, r_url in rt_rows:
                source = rt_prefix.match(r_txt or "")
                if not source or source.group(1).casefold() != acc.handle.casefold():
                    continue
                body = r_txt[source.end():].strip()
                if not body:
                    continue
                sig = body[:120].lower()
                if sig not in grouped_rt:
                    grouped_rt[sig] = {
                        "body": body, "count": 1, "created_at": r_dt, "sentiment": r_sent,
                        "issue_id": r_iid, "url": r_url,
                    }
                else:
                    grouped_rt[sig]["count"] += 1
            for idx, info in enumerate(sorted(grouped_rt.values(), key=lambda x: -x["count"])):
                total += 1
                matched_camps, reply_targets = analyze_post_camps(
                    info["body"], info["sentiment"], "retweet", camps, handle_camp_map
                )
                if matched_camps:
                    matched_total += 1
                iss_name = issues_by_id.get(info["issue_id"]) if info["issue_id"] else None
                if iss_name:
                    by_issue[iss_name] += 1
                if kind or (sentiment and (info["sentiment"] or "").lower() != sentiment.lower()):
                    continue
                if camp_only and not matched_camps:
                    continue
                position = total_filtered
                total_filtered += 1
                if position >= offset and len(annotated) < limit:
                    annotated.append({
                        "id": f"viral-rt-{idx}",
                        "content_text": info["body"],
                        "post_type": "viral_origin",
                        "kind": "reconstructed",
                        "reply_targets": reply_targets,
                        "platform": acc.platform,
                        "url": info["url"],
                        "created_at": _iso_utc(info["created_at"]),
                        "sentiment": info["sentiment"],
                        "engagement": info["count"],
                        "likes": 0,
                        "comments": 0,
                        "shares": info["count"],
                        "rt_captured": info["count"],
                        "issue_name": iss_name,
                        "matched_camps": matched_camps,
                    })

        return {
            "account_id": account_id,
            "total": total_filtered,
            "summary": {
                "total_posts": total,
                "matched_posts": matched_total,
                "by_camp": dict(by_camp),
                "authored_targets": dict(authored_targets),
                "by_issue": dict(by_issue.most_common(10)),
            },
            "posts": annotated,
        }
    finally:
        session.close()


class AccountCampIn(BaseModel):
    camp_id: str
    score: float = Field(default=1.0, ge=0.0, le=1.0)
    note: str | None = None
    replace_camp_id: str | None = None


@app.post("/api/accounts/{account_id}/camp")
def set_account_camp(request: Request, account_id: str, body: AccountCampIn):
    """Tetapkan kelompok/kubu akun secara manual (basis='manual', prioritas tertinggi)."""
    from .camp_scoring import classification_lock

    with classification_lock, get_session() as session:
        require_roles(request, session, VALID_ROLES)
        if session.get(Account, account_id) is None:
            raise HTTPException(404, f"account not found: {account_id}")
        cp = session.get(Camp, body.camp_id)
        if cp is None:
            raise HTTPException(404, f"camp not found: {body.camp_id}")
        if body.replace_camp_id and body.replace_camp_id != body.camp_id:
            session.query(AccountCamp).filter_by(account_id=account_id, camp_id=body.replace_camp_id).delete()
        ac = session.query(AccountCamp).filter_by(
            account_id=account_id, camp_id=body.camp_id
        ).one_or_none()
        if ac is None:
            ac = AccountCamp(account_id=account_id, camp_id=body.camp_id)
            session.add(ac)
        ac.score = body.score
        ac.basis = "manual"
        ac.evidence = [{"type": "manual_note", "note": body.note}] if body.note else []
        session.commit()
        bust_cache()
        return {
            "account_id": account_id,
            "camp_id": body.camp_id,
            "camp_label": cp.label,
            "score": ac.score,
            "basis": ac.basis,
        }


@app.delete("/api/accounts/{account_id}/camp/{camp_id}")
def delete_account_camp(request: Request, account_id: str, camp_id: str):
    """Hapus atribusi kubu tertentu dari akun."""
    session = get_session()
    try:
        require_roles(request, session, VALID_ROLES)
        n = session.query(AccountCamp).filter_by(
            account_id=account_id, camp_id=camp_id
        ).delete()
        session.commit()
        bust_cache()
        return {"account_id": account_id, "camp_id": camp_id, "removed": n}
    finally:
        session.close()


@app.get("/api/retrieved_support")
def retrieved_support(request: Request):
    from .models import RetrievedSupport
    with get_session() as session:
        require_roles(request, session, VALID_ROLES)
        rows = session.query(RetrievedSupport, Camp.label).join(Camp).all()
        names = dict(session.query(Issue.id, Issue.name).all())
        assignments = {(aid, cid): basis for aid, cid, basis in session.query(
            AccountCamp.account_id, AccountCamp.camp_id, AccountCamp.basis,
        ).join(RetrievedSupport, (AccountCamp.account_id == RetrievedSupport.account_id)
               & (AccountCamp.camp_id == RetrievedSupport.camp_id))}
        result = [{"account": row.account_id, "target": label, **row.evidence,
                   "assignment_basis": assignments.get((row.account_id, row.camp_id))}
                  for row, label in rows]
        for item in result:
            item["quotes"] = [dict(q, issue_name=names.get(q.get("issue_id"))) for q in item["quotes"]]
        return sorted(result, key=lambda item: (-item["support"], item["account"], item["target"]))


@app.post("/api/camps/recompute")
def recompute_camps_ep(request: Request):
    """Hitung ulang afiliasi dari bukti unggahan yang ditulis akun."""
    from .camp_scoring import compute_camp_scores
    session = get_session()
    try:
        require_roles(request, session, ADMIN_ROLES)
        res = compute_camp_scores(session)
        bust_cache()
        return res
    finally:
        session.close()


@app.get("/api/accounts/{account_id}/dossier")
def dossier(request: Request, account_id: str, days: int = 30, issue: str | None = None):
    from .issue_participants import account_issue_activity

    since = datetime.now(timezone.utc) - timedelta(days=days)
    session = get_session()
    try:
        require_roles(request, session, VALID_ROLES)
        acc = session.get(Account, account_id)
        if acc is None:
            return {"error": "not_found"}
        post_query = session.query(Post).options(load_only(
            Post.created_at, Post.content_text, Post.engagement, Post.sentiment, Post.url, Post.issue_id,
        )).filter(Post.account_id == account_id)
        scoped = issue is not None
        if scoped:
            topic = session.query(Issue).filter_by(name=issue).one_or_none()
            if topic is None:
                raise HTTPException(404, "Isu tidak ditemukan")
            post_query = post_query.filter(Post.issue_id == topic.id)
        posts = post_query.filter(Post.created_at >= since).all() if not scoped else []
        issue_ids = {topic.id} if scoped else {p.issue_id for p in posts if p.issue_id}
        overrides = session.query(StanceOverride).filter(
            StanceOverride.account_id == account_id, StanceOverride.stance_score.isnot(None),
        )
        scope = StanceOverride.issue_id.is_(None)
        if scoped:
            scope = scope | (StanceOverride.issue_id == topic.id)
        ov = overrides.filter(scope).order_by(
            StanceOverride.issue_id.is_(None), case((StanceOverride.basis == "manual", 0), else_=1),
            StanceOverride.updated_at.desc().nulls_last(), StanceOverride.id.desc(),
        ).first()
        stance_source = f"{ov.source_doc or 'baseline'} · \"{ov.source_quote}\"" if ov and ov.source_quote else None
        stance_note = ov.axis_note if ov else None
        lean = None
        try:
            from .lean import estimate_lean
            lean = estimate_lean(session, account_id, topic.id if scoped else None)
        except Exception:
            lean = None  # estimator gagal ≠ dossier gagal

        # --- Statistik hidup dari seluruh post akun (bukan cuma window) ---
        all_posts = post_query.filter(Post.content_text.isnot(None)).order_by(Post.created_at.asc().nulls_last()).all()
        eng = [p.engagement or 0 for p in all_posts if p.engagement]
        sent = Counter(p.sentiment for p in all_posts if p.sentiment)
        hashtags: Counter = Counter()
        mentions_out: Counter = Counter()
        import re as _re
        for p in all_posts:
            hashtags.update(h.lower() for h in _re.findall(r"#(\w{2,30})", p.content_text or ""))
            mentions_out.update(m.lower() for m in _re.findall(r"@(\w{2,30})", p.content_text or ""))
        recorded_dates = [p.created_at for p in all_posts if p.created_at is not None]
        stats = {
            "posts_total": len(all_posts),
            "first_post": _iso_utc(recorded_dates[0]) if recorded_dates else None,
            "last_post": _iso_utc(recorded_dates[-1]) if recorded_dates else None,
            "engagement_avg": round(sum(eng) / len(eng), 1) if eng else 0,
            "engagement_max": max(eng) if eng else 0,
            "sentiment_mix": dict(sent),
            "top_hashtags": [h for h, _ in hashtags.most_common(5)],
            "top_mentions": [m for m, _ in mentions_out.most_common(5)],
        }
        # blok 5 Kartu Profil 2.0: 3 post engagement tertinggi (pernyataan representatif)
        top_statements = [
            {"text": (p.content_text or "")[:140] + ("…" if len(p.content_text or "") > 140 else ""),
             "url": p.url, "date": _iso_utc(p.created_at),
             "engagement": p.engagement}
            for p in sorted(all_posts, key=lambda x: -(x.engagement or 0))[:3] if p.url
        ]
        reported = None if scoped else session.get(AccountProfile, account_id)
        ac_list = session.query(AccountCamp).filter_by(account_id=account_id).all()
        rank = {"manual": 0, "seed": 1, "computed": 2}
        camps_list = [
            {"camp": a.camp_id, "score": a.score, "basis": a.basis}
            for a in sorted(ac_list, key=lambda a: (rank.get(a.basis, 3), -(a.score or 0)))
        ]
        return {
            "id": acc.id, **account_identity(acc.handle, acc.display_name), "platform": acc.platform,
            "profile_image": acc.profile_image, "tier": acc.tier,
            "posts": len(all_posts) if scoped else len(posts), "sentiment": dict(sent),
            "camp": camps_list[0]["camp"] if camps_list else None,
            "camps": camps_list,
            "stance_score": ov.stance_score if ov else None,
            "stance_target": ov.stance_target if ov else "Pemerintah",
            "stance_basis": ov.basis if ov else "insufficient",
            "stance_scope": ("issue" if ov.issue_id is not None else "global") if ov else None,
            "stance_source": stance_source,
            "stance_note": stance_note,
            "lean_estimate": lean,
            "stats": {**stats, "top_statements": top_statements},
            "reported_profile": ({"data": reported.data, "source": reported.source,
                                  "basis": reported.basis} if reported else None),
            "issues": sorted(issue_ids),
            "issue_activity": account_issue_activity(session, account_id),
            "first_seen": stats["first_post"] if scoped else acc.first_seen,
            "last_seen": stats["last_post"] if scoped else acc.last_seen,
        }
    finally:
        session.close()


class StanceIn(BaseModel):
    stance_score: float = Field(ge=-1, le=1, description="pro/kontra pemerintah, -1..1")
    stance_target: str = "Pemerintah"
    issue: str | None = None  # nama isu (issues.name); null = stance global akun


PROFILE_MAX_PER_HOUR = int(os.environ.get("PROFILE_MAX_PER_HOUR", "12"))
_profile_calls: list[float] = []  # timestamp profiling terakhir (pagaran kuota MI API)


@app.post("/api/accounts/{account_id}/profile")
def profile_account_ep(request: Request, account_id: str, days: int = Query(30, ge=1, le=90)):
    """Profiling on-demand: tarik post historis akun dari MI API (Latest Posts --username,
    sinkron, ±15-45s), simpan global, lalu hitung lean_estimate atas korpus yang baru.
    Dipagari PROFILE_MAX_PER_HOUR (default 12/jam) — respons 429 kalau habis."""
    from .collector import profile_account as _collect
    session = get_session()
    try:
        require_roles(request, session, ADMIN_ROLES)
        now = time.time()
        _profile_calls[:] = [t for t in _profile_calls if now - t < 3600]
        if len(_profile_calls) >= PROFILE_MAX_PER_HOUR:
            raise HTTPException(429, detail="Kuota profiling per jam habis")
        acc = session.get(Account, account_id)
        if acc is None:
            raise HTTPException(404, f"account not found: {account_id}")
        _profile_calls.append(now)
        result = _collect(session, acc.handle, days=days)
        bust_cache()
        lean = None
        try:
            from .lean import estimate_lean
            lean = estimate_lean(session, account_id)
        except Exception:
            pass
        return {"profile": result, "lean_estimate": lean,
                "quota_remaining": PROFILE_MAX_PER_HOUR - len(_profile_calls)}
    finally:
        session.close()


@app.post("/api/accounts/{account_id}/stance")
def set_stance(request: Request, account_id: str, body: StanceIn):
    """Koreksi manual stance dari UI dossier. Selalu basis='manual' — menimpa agregat saat recompute."""
    session = get_session()
    try:
        require_roles(request, session, VALID_ROLES)
        if session.get(Account, account_id) is None:
            raise HTTPException(404, f"account not found: {account_id}")
        issue_id = None
        if body.issue:
            iss = session.query(Issue).filter(Issue.name == body.issue).one_or_none()
            if iss is None:
                raise HTTPException(404, f"issue not found: {body.issue}")
            issue_id = iss.id
        ov = session.query(StanceOverride).filter_by(
            account_id=account_id, issue_id=issue_id).one_or_none()
        if ov is None:
            ov = StanceOverride(account_id=account_id, issue_id=issue_id)
            session.add(ov)
        ov.stance_score = body.stance_score
        ov.stance_target = body.stance_target
        ov.basis = "manual"
        session.commit()
        bust_cache()  # graph cached harus recompute agar override tampak
        return {"id": account_id, "issue": body.issue, "stance_score": body.stance_score,
                "stance_target": body.stance_target, "basis": "manual"}
    finally:
        session.close()


@app.delete("/api/accounts/{account_id}/stance")
def clear_stance(request: Request, account_id: str, issue: str | None = None):
    """Hapus override → akun kembali ke agregat/insufficient saat recompute."""
    session = get_session()
    try:
        require_roles(request, session, VALID_ROLES)
        issue_id = None
        if issue:
            iss = session.query(Issue).filter(Issue.name == issue).one_or_none()
            if iss is None:
                raise HTTPException(404, f"issue not found: {issue}")
            issue_id = iss.id
        n = session.query(StanceOverride).filter_by(
            account_id=account_id, issue_id=issue_id).delete()
        session.commit()
        bust_cache()
        return {"id": account_id, "issue": issue, "removed": n}
    finally:
        session.close()


# --- Avatar proxy (texture foto profil utk viewer 3D; CDN platform rewel CORS) ---

AVATAR_ALLOW_SUFFIXES = (
    "pbs.twimg.com", "ton.twimg.com", "abs.twimg.com",  # Twitter/X (abs = avatar default)
    ".fbcdn.net", ".cdninstagram.com",           # Instagram/Facebook/Threads
    "yt3.googleusercontent.com", "yt3.ggpht.com",  # YouTube
    ".tiktokcdn.com", ".tiktokcdn-us.com", ".muscdn.com",  # TikTok
)
AVATAR_MAX_BYTES = 5 * 1024 * 1024
AVATAR_NEG_TTL_S = 3600  # avatar gagal di-cache negative sesaat — jangan di-retry tiap frame
AVATAR_CACHE_DIR = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) / "avatar_cache"


def _avatar_allowed(url: str) -> bool:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        return False
    host = p.hostname.lower()
    return any(host == d or host.endswith(d) for d in AVATAR_ALLOW_SUFFIXES)


@app.get("/api/avatar")
def avatar(url: str = Query(..., description="URL foto profil (hanya domain platform allowlist)")):
    """Proxy foto profil: allowlist domain + cache disk (sha256(url)) — FE lazy-load via ini."""
    if not _avatar_allowed(url):
        raise HTTPException(403, "domain tidak di-allowlist")
    digest = hashlib.sha256(url.encode()).hexdigest()[:32]
    cache_img = AVATAR_CACHE_DIR / f"{digest}.img"
    cache_ct = AVATAR_CACHE_DIR / f"{digest}.ct"
    cache_neg = AVATAR_CACHE_DIR / f"{digest}.neg"
    AVATAR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # Negative cache: avatar yang sudah hilang upstream jangan di-fetch ulang tiap request
    if cache_neg.exists() and time.time() - cache_neg.stat().st_mtime < AVATAR_NEG_TTL_S:
        raise HTTPException(int(cache_neg.read_text() or "404"), "avatar tidak tersedia (cached)")
    if cache_img.exists() and cache_ct.exists():
        return Response(content=cache_img.read_bytes(),
                        media_type=cache_ct.read_text() or "image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})
    try:
        with httpx.Client(follow_redirects=True, timeout=15) as client:
            with client.stream("GET", url) as resp:
                if resp.status_code in (404, 410):
                    cache_neg.write_text(str(resp.status_code))  # hilang upstream → negative cache
                    raise HTTPException(resp.status_code, "avatar tidak tersedia")
                resp.raise_for_status()
                if not _avatar_allowed(str(resp.url)):
                    raise HTTPException(403, "redirect keluar dari allowlist")
                ct = resp.headers.get("content-type", "image/jpeg")
                if not ct.startswith("image/"):
                    raise HTTPException(415, "bukan gambar")
                data = resp.read()
        if len(data) > AVATAR_MAX_BYTES:
            raise HTTPException(413, "gambar terlalu besar")
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"gagal fetch avatar: {exc}") from exc
    cache_img.write_bytes(data)
    cache_ct.write_text(ct.split(";")[0].strip())
    return Response(content=data, media_type=ct.split(";")[0].strip(),
                    headers={"Cache-Control": "public, max-age=86400"})
