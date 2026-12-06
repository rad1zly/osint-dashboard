"""Collector worker: poll MI API per isu (time-sliced, karena --page broken), dedupe on id,
ekstraksi edge (rt/mention/reply), auto re-login saat 401/403 (token MI cepat invalid).

Jalankan:  python -m app.collector --once      (sekali poll)
           python -m app.collector --loop 3600 (loop tiap 3600 detik)
"""
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .account_identity import readable_name
from .models import Account, Camp, AccountCamp, AccountProfile, Interaction, Issue, IssueReference, Post, StanceOverride, get_session, init_db
from .graph_service import invalidate_cache

MI_DIR = os.environ.get("MI_SKILL_DIR", os.path.expanduser("~/.hermes/skills/research/media-intelligence"))
PV_DIR = os.environ.get("PV_SKILL_DIR", os.path.expanduser("~/.hermes/skills/research/profiling"))
SEED_PATH = os.environ.get("SEED_WATCHLIST", os.path.expanduser("~/osint-dashboard/seed_watchlist.json"))
WINDOW_HOURS = int(os.environ.get("COLLECT_WINDOW_HOURS", "6"))  # slice per 6 jam (pagination API broken)
WIB = timezone(timedelta(hours=7))

RE_RT = re.compile(r"^RT @([\w.]+):", re.S)
RE_REPLY = re.compile(r"^Replying to @([\w.]+)", re.S)
RE_MENTION = re.compile(r"@([\w.]{2,30})")


def _ms(dt: datetime) -> int:
    """Datetime UTC → Unix ms (format --date-start MI API)."""
    return int(dt.timestamp() * 1000)


def _parse_created(ts) -> datetime:
    """Unix ms MI API → datetime UTC."""
    return datetime.fromtimestamp(float(ts) / 1000, tz=timezone.utc)


def run_mi(query_name: str, *, process_timeout: float = 180, **params) -> dict:
    """Panggil query.py sebagai subprocess (query.py = pemilik logika auth; jangan request manual)."""
    cmd = ["python3", str(Path(MI_DIR) / "query.py"), "-q", query_name]
    for key, value in params.items():
        if value is None:
            continue
        flag = key.replace("_", "-")  # date_start → --date-start
        if isinstance(value, (list, tuple)):
            cmd += [f"--{flag}"] + [str(v) for v in value]
        else:
            cmd += [f"--{flag}", str(value)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=process_timeout)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"status": "Error", "message": proc.stdout[-500:] + proc.stderr[-500:]}


def run_mi_retry(query_name: str, *, process_timeout: float = 180, **params) -> dict:
    """403 'Invalid session' muncul walau token belum kadaluarsa → re-login --force lalu retry sekali."""
    data = run_mi(query_name, process_timeout=process_timeout, **params)
    if data.get("status") != "Success" and ("401" in str(data.get("status")) or "403" in str(data.get("message")) or "Invalid session" in str(data.get("message"))):
        subprocess.run(["python3", str(Path(MI_DIR) / "login.py"), "--force"],
                       capture_output=True, text=True, timeout=min(120, process_timeout))
        data = run_mi(query_name, process_timeout=process_timeout, **params)
    return data


class CollectionQueryError(RuntimeError):
    pass


def latest_posts_window(search: str, start: datetime, end: datetime, size: int = 100, order: str = "DESC") -> list[dict]:
    """Ambil satu jendela postingan. Hasil kosong dan kegagalan sumber berbeda."""
    data = run_mi_retry("Latest Posts", search=search, date_start=_ms(start), date_end=_ms(end),
                        size=size, order=order)
    if data.get("status") != "Success":
        msg = str(data.get("message", ""))
        if "EMPTY_RESULT_SET" in msg or "DATA_NOT_FOUND" in msg:
            return []  # window tanpa post — bukan error, jangan banjir log
        raise CollectionQueryError("Media Intelligence gagal mengambil postingan")
    rows = data.get("data", [])
    if not rows:
        return []
    header = rows[0]
    return [dict(zip(header, r)) for r in rows[1:]]


def collect_issue(session, issue: Issue, since_hours: int, cycle: dict | None = None) -> int:
    """Poll satu isu dalam slice 6 jam. Return jumlah post baru yang masuk."""
    now = datetime.now(timezone.utc)
    oldest = max(now - timedelta(hours=since_hours), now - timedelta(days=30))
    inserted = 0
    win_start = oldest
    while win_start < now:
        win_end = min(win_start + timedelta(hours=WINDOW_HOURS), now)
        try:
            posts = latest_posts_window(issue.query, win_start, win_end)
            added = sum(upsert_post(session, rec, issue_id=issue.id) for rec in posts)
            session.commit()
            inserted += added
            if cycle is not None:
                cycle["successful_windows"] += 1
        except Exception as exc:
            session.rollback()
            if cycle is None:
                raise
            reason = str(exc) if isinstance(exc, CollectionQueryError) else type(exc).__name__
            cycle["errors"].append(f"{issue.name} ({win_start.isoformat()}): {reason}")
        finally:
            session.info.clear()
        win_start = win_end
    return inserted


def _account_id(handle: str, platform: str) -> str:
    """ID akun kanonik: "{handle}|{platform}" — entity resolution menyusul di fase lanjut."""
    return f"{handle}|{platform}"


def ensure_account(session, acc_id: str, handle: str | None = None,
                   platform: str | None = None, profile_image: str | None = None) -> Account:
    """Ambil/buat Account — HARUS cek session.new juga: dengan autoflush=False,
    session.get() tidak melihat object pending yang belum di-flush (bug UNIQUE dupe)."""
    acc = session.get(Account, acc_id)
    if acc is None:
        for obj in session.new:
            if isinstance(obj, Account) and obj.id == acc_id:
                acc = obj
                break
    if acc is None:
        acc = Account(id=acc_id, handle=handle, platform=platform, profile_image=profile_image)
        session.add(acc)
    elif profile_image and not acc.profile_image:
        acc.profile_image = profile_image
    return acc


def upsert_post(session, rec: dict, issue_id: int | None = None, *, record_edges: bool = True) -> int:
    """Simpan post baru dan interaksinya, atau segarkan metrik post yang sudah ada."""

    if rec.get("id") in (None, ""):
        return 0
    pid = str(rec["id"])
    # Registry in-session: autoflush=False membuat session.get tak melihat post pending
    # dalam batch yang sama → duplikat INSERT → UNIQUE gagal di commit (pola edge registry).
    reg = session.info.setdefault("post_registry", {})
    existing = reg.get(pid) or session.get(Post, pid)
    display_name = next((name for key in ("displayName", "display_name", "authorDisplayName")
                         if (name := readable_name(rec.get(key)))), None)
    if existing is not None:
        if display_name:
            account = session.get(Account, existing.account_id)
            if account and not account.display_name:
                account.display_name = display_name
        if issue_id is not None and (existing.issue_id is None or existing.history_topic is not None):
            existing.history_topic = None
            existing.issue_id = issue_id
            if (existing.raw or {}).get("_account_evidence"):
                extract_edges(session, existing.account_id, existing.content_text or "", existing.post_type,
                              issue_id, existing.created_at)
        for column, field, convert in (
            ("engagement", "engagement", float),
            ("likes", "likeCount", int),
            ("comments", "commentCount", int),
            ("shares", "shareCount", int),
            ("views", "view", float),
        ):
            if rec.get(field) not in (None, ""):
                setattr(existing, column, convert(rec[field]))
        return 0
    handle = rec.get("name")
    platform = rec.get("platform") or "unknown"
    acc_id = _account_id(handle, platform)
    acc = ensure_account(session, acc_id, handle=handle, platform=platform,
                         profile_image=rec.get("profileImage"))
    if display_name and not acc.display_name:
        acc.display_name = display_name
    post = Post(
        id=pid, account_id=acc_id, issue_id=issue_id, content_text=rec.get("contentText"),
        post_type=rec.get("type"), platform=platform, url=rec.get("url"),
        created_at=_parse_created(rec["createdAt"]) if rec.get("createdAt") else None,
        likes=int(rec.get("likeCount") or 0), comments=int(rec.get("commentCount") or 0),
        shares=int(rec.get("shareCount") or 0), views=float(rec.get("view") or 0),
        engagement=float(rec.get("engagement") or 0), sentiment=rec.get("sentiment"),
        emotion=rec.get("emotion"), raw=rec,
    )
    session.add(post)
    reg[pid] = post
    if record_edges:
        extract_edges(session, acc_id, rec.get("contentText") or "", rec.get("type"), issue_id, post.created_at)
    return 1


def bump_edge(session, source: str, target: str, etype: str, issue_id, when: datetime | None) -> None:
    """Tambah/bump edge interaksi (unique per source×target×type×issue). issue_id NULL = global."""
    if source == target:
        return
    # Akun target sering cuma muncul sebagai mention/RT (tidak pernah posting) —
    # tetap buat baris Account stub supaya build_graph bisa membuatkan node-nya.
    handle, _, platform = target.rpartition("|")
    ensure_account(session, target, handle=handle or target, platform=platform or "unknown")
    # Registry in-session: dengan autoflush=False, session.query() tidak melihat edge
    # pending di batch yang sama → dobel INSERT → UNIQUE gagal di flush (bug kembaran
    # UNIQUE accounts). Kunci = (source, target, type, issue).
    reg = session.info.setdefault("edge_registry", {})
    k = (source, target, etype, issue_id)
    edge = reg.get(k)
    if edge is None:
        edge = session.query(Interaction).filter_by(
            source_account_id=source, target_account_id=target, type=etype, issue_id=issue_id).one_or_none()
    if edge is None:
        edge = Interaction(source_account_id=source, target_account_id=target,
                           type=etype, issue_id=issue_id, first_seen=when)
        session.add(edge)
    reg[k] = edge
    edge.weight = (edge.weight or 0) + 1
    if when:
        event = when.replace(tzinfo=timezone.utc)
        if edge.first_seen is None or event < edge.first_seen.replace(tzinfo=timezone.utc):
            edge.first_seen = when
        if edge.last_seen is None or event > edge.last_seen.replace(tzinfo=timezone.utc):
            edge.last_seen = when
        else:
            # Prevent the SQLAlchemy onupdate default from replacing an unchanged event time.
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(edge, "last_seen")


def extract_edges(session, author_id: str, text: str, post_type: str | None, issue_id=None, when: datetime | None = None) -> None:
    """Ekstraksi edge dari satu post, semantik per tipe:
    retweet → rt ke sumber prefiks 'RT @' SAJA (teks RT = konten asli orang lain,
    jangan dobel-hitung sebagai mention); reply → target = @handle PERTAMA di teks
    (MI tak sertakan prefiks 'Replying to'); post biasa → mention ke semua @handle."""
    platform = author_id.rsplit("|", 1)[-1]
    if post_type == "retweet":
        m = RE_RT.match(text or "")
        if m:
            bump_edge(session, author_id, _account_id(m.group(1), platform), "rt", issue_id, when)
        return
    if post_type == "reply":
        hs = RE_MENTION.findall(text or "")
        if hs:
            bump_edge(session, author_id, _account_id(hs[0], platform), "reply", issue_id, when)
        return
    for h in set(RE_MENTION.findall(text or "")):
        if len(h) >= 2:
            bump_edge(session, author_id, _account_id(h, platform), "mention", issue_id, when)


def rebuild_interactions(session) -> int:
    """Bangun ulang SELURUH tabel interactions dari post (data derived — aman dihapus).
    Dipakai setelah perbaikan semantik ekstraksi atau salah atribusi akun."""
    session.query(Interaction).delete(synchronize_session=False)
    session.info.get("edge_registry", {}).clear()
    n = 0
    for p in session.query(Post).all():
        before = len(session.info.get("edge_registry", {}))
        extract_edges(session, p.account_id, p.content_text or "", p.post_type, p.issue_id, p.created_at)
        n += len(session.info["edge_registry"]) - before
    session.commit()
    invalidate_cache()
    return n


def seed_watchlist(session, path: str | None = None) -> None:
    """Impor seed_watchlist.json (isu + tier akun) → tabel issues & accounts.tier."""
    import json as _json
    path = path or os.environ.get("SEED_WATCHLIST", os.path.expanduser("~/osint-dashboard/seed_watchlist.json"))
    data = _json.loads(Path(path).read_text())
    for item in data.get("issues", []):
        if session.query(Issue).filter_by(name=item["name"]).one_or_none() is None:
            session.add(Issue(name=item["name"], query=item["query"]))
    tier_map = {}
    for tier, handles in data.get("accounts", {}).items():
        for h in handles:
            tier_map[h.lower()] = tier
    for acc in session.query(Account).all():
        tier = tier_map.get((acc.handle or "").lower())
        if tier:
            acc.tier = tier
    session.commit()


def import_stance_seeds(session, path: str | None = None) -> dict:
    """Impor file stance seed (baseline laporan pendalaman / pemetaan deck) → stance_overrides
    basis='seed'. Default: SEMUA file `stance_seeds*.json` di root proyek.

    Aturan prioritas: `manual` > `seed` > `aggregate`. Seed TIDAK PERNAH menimpa baris
    berbasis `manual`; seed lama boleh diperbarui saat re-impor.
    """
    import json as _json
    import glob as _glob
    if path:
        paths = [path]
    else:
        # Semua file seed stance di root proyek (stance_seeds.json + varian pemetaan, dll)
        base = os.path.expanduser("~/osint-dashboard")
        paths = sorted(_glob.glob(os.path.join(base, "stance_seeds*.json")))
        if not paths:
            paths = [os.path.join(base, "stance_seeds.json")]
    inserted = updated = skipped = 0
    for p in paths:
        for seed in _json.loads(Path(p).read_text()).get("seeds", []):
            acc = session.query(Account).filter_by(
                handle=seed["account_handle"], platform=seed.get("platform", "twitter")).one_or_none()
            if acc is None:
                print(f"[seed] akun tidak ada di DB, lewati: {seed['account_handle']}", file=sys.stderr)
                skipped += 1
                continue
            iss = session.query(Issue).filter_by(name=seed["issue"]).one_or_none()
            if iss is None:
                print(f"[seed] isu tidak dikenal, lewati: {seed['issue']}", file=sys.stderr)
                skipped += 1
                continue
            ov = session.query(StanceOverride).filter_by(account_id=acc.id, issue_id=iss.id).one_or_none()
            if ov is not None and ov.basis == "manual":
                skipped += 1  # koreksi user selalu menang — seed tidak boleh menimpa
                continue
            if ov is None:
                ov = StanceOverride(account_id=acc.id, issue_id=iss.id)
                session.add(ov)
                inserted += 1
            else:
                updated += 1
            ov.stance_score = float(seed["stance_score"])
            ov.stance_target = seed.get("stance_target", "Pemerintah")
            ov.basis = "seed"
            ov.source_quote = seed.get("source_quote")
            ov.source_doc = seed.get("source_doc")
            ov.axis_note = seed.get("_axis_note")
    session.commit()
    invalidate_cache()
    return {"inserted": inserted, "updated": updated, "skipped": skipped}


def collect_post_view(session, handle: str, since_hours: int, max_pages: int = 1) -> dict:
    """Edge INBOUND untuk satu akun pantauan (siapa yang RT/mention/reply dia) via post_view.py.

    Disimpan sebagai Interaction issue_id=NULL (global) + Post issue_id=NULL — tampil di semua
    view isu sebagai lapisan amplifikasi. Return ringkasan {rt, mention, reply, posts}.
    """
    import tempfile
    counts = {"rt": 0, "mention": 0, "reply": 0, "posts": 0}
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        out_path = tf.name
    try:
        cmd = ["python3", str(Path(PV_DIR) / "post_view.py"), "--mention", handle,
               "--hours", str(since_hours), "--json-out", out_path]
        for page in range(1, max_pages + 1):
            if page > 1:
                cmd += ["--page", str(page)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            try:
                data = json.loads(Path(out_path).read_text())
            except json.JSONDecodeError:
                print(f"[post_view] JSON gagal utk @{handle}: {proc.stdout[-200:]}", file=sys.stderr)
                break
            posts = data.get("posts", [])
            if not posts:
                break
            for rec in posts:
                counts["posts"] += _ingest_inbound_post(session, handle, rec)
            if len(posts) < 100:  # halaman terakhir
                break
    finally:
        Path(out_path).unlink(missing_ok=True)
    session.commit()
    for k in ("rt", "mention", "reply"):
        counts[k] = session.query(Interaction).filter_by(
            target_account_id=_account_id(handle, "twitter"), type=k, issue_id=None).count()
    return counts


def _ingest_inbound_post(session, target_handle: str, rec: dict) -> int:
    """Satu post inbound (orang lain yang RT/mention target) → edge source→target global."""
    if rec.get("id") in (None, ""):
        return 0
    pid = str(rec["id"])
    reg = session.info.setdefault("post_registry", {})
    if not pid or pid in reg or session.get(Post, pid) is not None:
        return 0
    handle = rec.get("name")
    platform = rec.get("platform") or "twitter"
    src_id = _account_id(handle, platform)
    tgt_id = _account_id(target_handle, platform)
    ensure_account(session, src_id, handle=handle, platform=platform,
                   profile_image=rec.get("profileImage"))
    ensure_account(session, tgt_id, handle=target_handle, platform=platform)
    text = rec.get("contentText") or ""
    created = _parse_created(rec["createdAt"]) if rec.get("createdAt") else None
    session.add(Post(id=pid, account_id=src_id, issue_id=None, content_text=text,
                     post_type=rec.get("type"), platform=platform, url=rec.get("url"),
                     created_at=created, likes=int(rec.get("likeCount") or 0),
                     comments=int(rec.get("commentCount") or 0), shares=int(rec.get("shareCount") or 0),
                     engagement=float(rec.get("engagement") or 0), sentiment=rec.get("sentiment"),
                     emotion=rec.get("emotion"), raw=rec))
    reg[pid] = True
    if text.startswith(f"RT @{target_handle}:") or rec.get("type") == "retweet":
        etype = "rt"
    elif RE_REPLY.match(text) or rec.get("type") == "reply":
        etype = "reply"
    else:
        etype = "mention"
    bump_edge(session, src_id, tgt_id, etype, None, created)
    return 1


def run_tier1_views(session, since_hours: int, max_pages: int = 1) -> None:
    """P2 item 3: poll post_view untuk semua akun tier1_amplifier di seed watchlist."""
    import json as _json
    data = _json.loads(Path(SEED_PATH).read_text())
    handles = data.get("accounts", {}).get("tier1_amplifier", [])
    print(f"[post_view] {len(handles)} akun tier1, window {since_hours}h, max {max_pages} hal/akun", flush=True)
    for i, h in enumerate(handles, 1):
        try:
            c = collect_post_view(session, h, since_hours, max_pages)
            print(f"[post_view] ({i}/{len(handles)}) @{h}: {c}", flush=True)
        except Exception as exc:
            session.rollback()
            print(f"[post_view] GAGAL @{h}: {str(exc)[:150]}", file=sys.stderr, flush=True)


def import_camps(session, path: str | None = None) -> dict:
    """Impor camps*.json (Peta Kubu) → tabel camps + atribusi seed_accounts basis='seed'.

    Idempoten; jangkar disimpan tapi belum memicu skor computed (fase 2, butuh approval Pak).
    Akun seed yang belum ada di DB di-skip dan auto-nempel saat re-import tiap siklus.
    """
    import json as _json
    import glob as _glob
    if path:
        paths = [path]
    else:
        base = os.path.expanduser("~/osint-dashboard")
        paths = sorted(_glob.glob(os.path.join(base, "camps*.json")))
    inserted_camps = updated_camps = assigned = skipped = 0
    manual_accounts = {aid for aid, in session.query(AccountCamp.account_id).filter_by(basis="manual")}
    seen_ids: set[str] = set()
    seen_seeds: dict[str, set] = defaultdict(set)
    for p in paths:
        for i, c in enumerate(_json.loads(Path(p).read_text()).get("camps", [])):
            seen_ids.add(c["id"])
            for h in c.get("seed_accounts", []):
                seen_seeds[c["id"]].add(h.split("|")[0].lower())
            camp = session.get(Camp, c["id"])
            if camp is None:
                camp = Camp(id=c["id"])
                session.add(camp)
                inserted_camps += 1
            else:
                updated_camps += 1
            camp.label = c.get("label", c["id"])
            camp.camp_type = c.get("type", "patron")
            camp.anchors = c.get("anchors", [])
            camp.hue_index = i
            camp.content_keywords = c.get("content_keywords", [])
            # Seed kubu dipetakan per HANDLE lintas platform: varian tiktok/instagram
            # nama-sama adalah kanal aktor yang sama (entity resolution menyusul).
            # (Stance seed tetap match platform eksplisit — kutipannya spesifik akun.)
            for handle_full in c.get("seed_accounts", []):
                # Normalisasi: seed boleh "handle|platform" atau "handle" —
                # pencarian selalu per-handle lintas platform (varian = kanal aktor sama)
                handle = handle_full.split("|")[0]
                accs = session.query(Account).filter_by(handle=handle).all()
                if not accs:
                    print(f"[camps] seed akun tidak ada di DB, lewati: {handle}", file=sys.stderr)
                    skipped += 1
                    continue
                for acc in accs:
                    if acc.id in manual_accounts:
                        continue
                    ac = session.query(AccountCamp).filter_by(
                        account_id=acc.id, camp_id=camp.id).one_or_none()
                    if ac is None:
                        ac = AccountCamp(account_id=acc.id, camp_id=camp.id)
                        session.add(ac)
                    ac.score = 1.0
                    ac.basis = "seed"
                    assigned += 1
    # Seed yang ditarik dari konfigurasi (mis. evaluasi ulang jangkar) → atribusi seed-nya dihapus
    for cp in session.query(Camp).all():
        keep_handles = seen_seeds.get(cp.id, set())
        stale_rows = [a for a in session.query(AccountCamp).filter_by(camp_id=cp.id, basis="seed").all()
                      if (a.account_id.rsplit("|", 1)[0].lower() not in keep_handles)]
        for a in stale_rows:
            session.delete(a)
        if stale_rows:
            print(f"[camps] seed ditarik dari {cp.id}: {[a.account_id for a in stale_rows]}", file=sys.stderr)
            skipped += len(stale_rows)
    # Kubu yang tidak ada lagi di konfigurasi (mis. digabung v1→v2) dibuang beserta atribusinya
    stale = [cp.id for cp in session.query(Camp).all() if cp.id not in seen_ids]
    for cid in stale:
        session.query(AccountCamp).filter_by(camp_id=cid).delete()
        session.query(Camp).filter_by(id=cid).delete()
    if stale:
        print(f"[camps] kubu basi dihapus: {stale}", file=sys.stderr)
    session.commit()
    invalidate_cache()
    return {"camps_inserted": inserted_camps, "camps_updated": updated_camps,
            "accounts_assigned": assigned, "skipped": skipped, "removed_stale": stale}


def profile_account(session, handle: str, days: int = 30, size: int = 100) -> dict:
    """Profiling on-demand: tarik post HISTORIS akun (Latest Posts --username) sekali jalan,
    simpan global (issue NULL) → korpus untuk Estimasi Condong & dossier. Bukan poll rutin.
    Platform SELALU twitter (indeks MI --username) — jangan warisi platform baris nama serupa
    di platform lain (tiktok/instagram bisa beda orang!)."""
    acc = session.query(Account).filter_by(handle=handle, platform="twitter").one_or_none()
    start = datetime.now(timezone.utc) - timedelta(days=days)
    data = run_mi_retry("Latest Posts", username=handle, date_start=_ms(start),
                        date_end=_ms(datetime.now(timezone.utc)), size=size, order="DESC")
    rows = data.get("data") or []
    inserted = 0
    if rows and data.get("status") == "Success":
        header = rows[0]
        for rec in (dict(zip(header, r)) for r in rows[1:]):
            inserted += upsert_post(session, rec, issue_id=None)
    session.commit()
    return {"handle": handle, "fetched": (len(rows) - 1) if rows else 0, "inserted": inserted,
            "status": data.get("status")}


def import_account_profiles(session, path: str | None = None) -> dict:
    """Impor account_profiles*.json (kartu profil manual dari deck) → account_profiles.

    Akun yang belum ada di DB di-skip (auto-nempel saat re-import tiap siklus collector).
    """
    import json as _json
    import glob as _glob
    if path:
        paths = [path]
    else:
        base = os.path.expanduser("~/osint-dashboard")
        paths = sorted(_glob.glob(os.path.join(base, "account_profiles*.json")))
    inserted = updated = skipped = 0
    for p in paths:
        for pr in _json.loads(Path(p).read_text()).get("profiles", []):
            acc = session.query(Account).filter_by(
                handle=pr["account_handle"], platform=pr.get("platform", "twitter")).one_or_none()
            if acc is None:
                print(f"[profiles] akun tidak ada di DB, lewati: {pr['account_handle']}", file=sys.stderr)
                skipped += 1
                continue
            blob = {k: v for k, v in pr.items() if not k.startswith("_") and k not in ("account_handle", "platform")}
            prof = session.get(AccountProfile, acc.id)
            if prof is None:
                prof = AccountProfile(account_id=acc.id)
                session.add(prof)
                inserted += 1
            else:
                updated += 1
            prof.data = blob
            prof.source = pr.get("source")
            prof.basis = "reported"
    session.commit()
    return {"inserted": inserted, "updated": updated, "skipped": skipped}


def run_collect_cycle(since_hours: int | None = None) -> dict:
    """Satu siklus lengkap: seed watchlist + stance/camps/profiles importer + poll semua
    topik aktif. Dipakai CLI --once/--loop DAN scheduler in-process di service (main.py).
    Return ringkasan per isu, status jendela, dan klasifikasi setelah ada post baru."""
    since = since_hours or int(os.environ.get("COLLECT_SINCE_HOURS", "24"))
    session = get_session()
    stats: dict = {"issues": {}, "baru_total": 0, "errors": [], "successful_windows": 0}
    try:
        seed_watchlist(session)
        if os.environ.get("AUTO_TREND_SYNC", "1") == "1":
            try:
                from .trend_sync import sync_trending_topics
                ts = sync_trending_topics(session)
                if ts.get("added") or ts.get("retired"):
                    print(f"[collector] auto-trend sync: +{len(ts.get('added', []))} -{len(ts.get('retired', []))}", flush=True)
            except Exception as exc:
                session.rollback()
                print(f"[collector] auto-trend sync dilewati: {exc}", file=sys.stderr, flush=True)
        # Importer tiap siklus: seed/profile/camp yang hari ini belum ada di DB
        # otomatis nempel begitu collector menangkap mereka.
        import_stance_seeds(session)
        import_camps(session)
        import_account_profiles(session)
        issues = session.query(Issue).outerjoin(IssueReference, IssueReference.issue_id == Issue.id).filter(
            Issue.active == 1
        ).order_by(IssueReference.kind.is_distinct_from("trending"), IssueReference.kind.is_(None), Issue.id).all()
        for issue in issues:
            n = collect_issue(session, issue, since_hours=since, cycle=stats)
            stats["issues"][issue.name] = n
            stats["baru_total"] += n
            print(f"[collector] issue='{issue.name}' post baru={n}", flush=True)
        stats["collection_succeeded"] = bool(stats["successful_windows"]) and not stats["errors"]
        from .account_evidence import refresh_account_evidence
        try:
            stats["account_evidence"] = refresh_account_evidence(session)
        except Exception as exc:
            session.rollback()
            stats["account_evidence"] = {"error": type(exc).__name__}
        if stats["baru_total"] or stats["account_evidence"].get("checked"):
            try:
                from .camp_scoring import compute_camp_scores
                result = compute_camp_scores(session)
                if result.get("error"):
                    stats["classification_error"] = result["error"]
                else:
                    stats["classification"] = result
            except Exception as exc:
                session.rollback()
                stats["classification_error"] = type(exc).__name__
    finally:
        session.close()
        invalidate_cache()
    return stats


def main() -> None:
    """CLI entrypoint. Urutan argumen pertama menentukan mode:
    --import-camps / --import-stance / --tier1-views [jam] / --profile-account <handle>
    / --once (default) / --loop [detik]."""
    init_db()
    if "--refresh-evidence" in sys.argv:
        from .account_evidence import refresh_account_evidence
        from .camp_scoring import compute_camp_scores
        with get_session() as session:
            account_ids = sys.argv[sys.argv.index("--refresh-evidence") + 1:] or None
            print("[account evidence]", refresh_account_evidence(session, account_ids=account_ids), flush=True)
            print("[classification]", compute_camp_scores(session), flush=True)
        return
    if "--profile-account" in sys.argv:
        idx = sys.argv.index("--profile-account")
        handle = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else None
        if not handle:
            print("pakai: --profile-account <handle>", file=sys.stderr)
            return
        session = get_session()
        try:
            print("[profile]", profile_account(session, handle))
        finally:
            session.close()
        return
    if "--import-camps" in sys.argv:
        idx = sys.argv.index("--import-camps")
        path = sys.argv[idx + 1] if len(sys.argv) > idx + 1 and not sys.argv[idx + 1].startswith("--") else None
        session = get_session()
        try:
            print("[camps]", import_camps(session, path))
        finally:
            session.close()
        return
    if "--tier1-views" in sys.argv:
        idx = sys.argv.index("--tier1-views")
        hours = int(sys.argv[idx + 1]) if len(sys.argv) > idx + 1 and sys.argv[idx + 1].isdigit() else 168
        session = get_session()
        try:
            run_tier1_views(session, since_hours=hours)
        finally:
            session.close()
        return
    if "--import-stance" in sys.argv:
        idx = sys.argv.index("--import-stance")
        path = sys.argv[idx + 1] if len(sys.argv) > idx + 1 and not sys.argv[idx + 1].startswith("--") else None
        session = get_session()
        try:
            print("[seed]", import_stance_seeds(session, path))
            print("[profiles]", import_account_profiles(session))
        finally:
            session.close()
        return
    once = "--loop" not in sys.argv
    interval = 3600
    if "--loop" in sys.argv:
        interval = int(sys.argv[sys.argv.index("--loop") + 1]) if len(sys.argv) > sys.argv.index("--loop") + 1 else 3600
    while True:
        run_collect_cycle()
        if once:
            break
        time.sleep(interval)


if __name__ == "__main__":
    main()
