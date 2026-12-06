"""§9b ENTITY RESOLUTION v1 — satu orang, banyak akun-platform.

- Auto-link: handle sama (case-insensitive) di ≥2 platform yang keduanya punya post di DB
  → person group dengan confidence 0.7 ('auto'). Tidak pernah menimpa merge manual.
- Merge manual: Pak memilih beberapa akun di dossier → satu person ('manual', confidence 1.0).
- Unmerge: lepaskan akun dari person (kembali jadi node sendiri).
- person_map() = union-find atas seluruh link, dipakai build_graph saat merge_platforms=1.
"""
from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import func

from .models import Account, IdentityLink, Post


def auto_link_accounts(session) -> dict:
    """Handle sama di ≥2 platform (keduanya punya ≥1 post) → IdentityLink basis 'auto'.
    Akun dengan merge manual dilindungi. Return jumlah group baru yang dibuat."""
    post_counts = dict(
        session.query(Post.account_id, func.count(Post.id)).group_by(Post.account_id).all()
    )
    by_handle: dict[str, dict[str, str]] = defaultdict(dict)
    for a in session.query(Account).all():
        if post_counts.get(a.id, 0) > 0 and a.handle:
            by_handle[a.handle.lower()][a.platform or "unknown"] = a.id

    manual_accounts = {l.account_id for l in session.query(IdentityLink).filter_by(basis="manual").all()}
    existing = {(l.account_id, l.person_id) for l in session.query(IdentityLink).all()}
    groups_new = 0
    for handle, platforms in by_handle.items():
        if len(platforms) < 2:
            continue
        acc_ids = list(platforms.values())
        if any(a in manual_accounts for a in acc_ids):
            continue  # merge manual menang — auto-link tidak menyentuh grup ini
        person_id = f"person:{handle}"
        for aid in acc_ids:
            if (aid, person_id) in existing:
                continue
            session.add(IdentityLink(account_id=aid, person_id=person_id,
                                     basis="auto", confidence=0.7))
            existing.add((aid, person_id))
        groups_new += 1
    session.commit()
    return {"auto_groups": groups_new}


def merge_accounts(session, account_ids: list[str]) -> dict:
    """Merge manual (basis 'manual', confidence 1.0 — selalu menang atas auto-link).
    Person_id dipilih dari person manual yang sudah ada bila ada, kalau tidak:
    id akun pertama (stabil antar sesi)."""
    if len(account_ids) < 2:
        raise HTTPException(422, "butuh minimal 2 akun untuk merge")
    acc_set = set(account_ids)
    links = session.query(IdentityLink).filter(IdentityLink.account_id.in_(acc_set)).all()
    person_id = next((l.person_id for l in links if l.basis == "manual"
                      and l.person_id in acc_set), None)
    if person_id is None:
        person_id = next((l.person_id for l in links if l.account_id in acc_set), None)
    if person_id is None:
        person_id = sorted(acc_set)[0]  # akun pertama jadi id orang — stabil
    assigned = 0
    for aid in acc_set:
        row = session.get(IdentityLink, aid)
        if row is None:
            row = IdentityLink(account_id=aid)
            session.add(row)
        row.person_id = person_id
        row.basis = "manual"
        row.confidence = 1.0
        assigned += 1
    session.commit()
    invalidate()
    return {"person_id": person_id, "merged_accounts": assigned}


def unmerge_accounts(session, account_ids: list[str]) -> int:
    """Lepaskan akun dari person manapun → kembali jadi node akun sendiri."""
    n = session.query(IdentityLink).filter(
        IdentityLink.account_id.in_(set(account_ids))).delete(synchronize_session=False)
    session.commit()
    invalidate()
    return n


def person_map(session) -> dict:
    """{account_id: person_id} — union-find atas seluruh IdentityLink.
    Akun tanpa link = person dirinya sendiri (tidak masuk hasil, caller fallback)."""
    assignments = {}
    groups: dict[str, set] = defaultdict(set)
    for l in session.query(IdentityLink).all():
        groups[l.person_id].add(l.account_id)
    for pid, members in groups.items():
        for m in members:
            assignments[m] = pid
    return assignments


def invalidate() -> None:
    """Bust graph+buzzer cache — dipanggil setelah perubahan identity."""
    from .graph_service import invalidate_cache
    invalidate_cache()
    try:
        from .buzzer_map import invalidate_buzzer_map
        invalidate_buzzer_map()
    except ImportError:
        pass
