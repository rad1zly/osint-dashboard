"""Refresh computed affiliations from authored posts and preserve manual and seed labels."""
from collections import Counter, defaultdict
from threading import Lock

from sqlalchemy.exc import IntegrityError

from .bot_filter import extract_handle, is_non_political_bot
from .graph_service import invalidate_cache
from .models import Account, AccountCamp, Camp, Interaction
from .rag_classifier import is_news_media_account, run_rag_classification

classification_lock = Lock()

KNOWN_ANCHOR_HANDLES = {
    "prabowo": "prabowo",
    "gerindra": "gerindra",
    "habiburokhman": "gerindra",
    "sufmidasco": "gerindra",
    "ridwankamil": "golkar",
    "gibran_tweet": "gibran",
    "aniesbaswedan": "anies",
    "ganjarpranowo": "ganjar",
    "pdiperjuangan": "pdip",
    "bemsi_official": "akademisi_kampus",
}


def _propagate_network_camps(session, camps: list[Camp], protected_ids: set[str]) -> int:
    """Propagasi afiliasi jejaring SNA (sinyal RT inbound/outbound konsisten >= 5 RT, kemurnian >= 70%)."""
    valid_camp_ids = {c.id for c in camps if c.camp_type != "media"}
    if not valid_camp_ids:
        return 0

    existing_assigned = {aid for (aid,) in session.query(AccountCamp.account_id).all()}
    ref_camp_by_acc: dict[str, str] = {}
    for ac in session.query(AccountCamp).all():
        if ac.camp_id in valid_camp_ids and (ac.basis in ("manual", "seed") or (ac.score or 0) >= 0.72):
            ref_camp_by_acc[ac.account_id] = ac.camp_id

    for h, cid in KNOWN_ANCHOR_HANDLES.items():
        if cid in valid_camp_ids:
            ref_camp_by_acc.setdefault(f"{h}|twitter", cid)

    rt_edges_by_src: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for src, tgt, w in session.query(
        Interaction.source_account_id, Interaction.target_account_id, Interaction.weight,
    ).filter(Interaction.type == "rt").all():
        if not src or src in protected_ids or src in existing_assigned:
            continue
        rt_edges_by_src[src].append((tgt, int(w or 1)))

    assigned_net = 0
    for src, edges in rt_edges_by_src.items():
        h = extract_handle(src)
        if not h or h.isdigit() or is_non_political_bot(src) or is_news_media_account(h):
            continue
        total_rt = sum(w for _, w in edges)
        if total_rt < 5:
            continue
        camp_weights: Counter = Counter()
        camp_evidence: dict[str, list[dict]] = defaultdict(list)
        for tgt, w in sorted(edges, key=lambda x: -x[1]):
            cid = ref_camp_by_acc.get(tgt)
            if cid:
                camp_weights[cid] += w
                if len(camp_evidence[cid]) < 3:
                    camp_evidence[cid].append({"source": src, "target": tgt, "type": "rt", "weight": w})
        pol_total = sum(camp_weights.values())
        if pol_total < 5:
            continue
        best_cid, best_w = camp_weights.most_common(1)[0]
        purity = best_w / pol_total
        strong_anchor = best_w >= 8 and purity >= 0.45
        if (purity >= 0.65 or strong_anchor) and (best_w / total_rt) >= 0.25:
            score = round(min(0.86, 0.52 + 0.22 * purity + min(0.12, best_w * 0.01)), 2)
            session.add(AccountCamp(
                account_id=src,
                camp_id=best_cid,
                score=score,
                basis="computed",
                evidence=camp_evidence[best_cid],
            ))
            assigned_net += 1
    return assigned_net


def compute_camp_scores(session) -> dict:
    with classification_lock:
        return _compute_camp_scores(session)


def _compute_camp_scores(session) -> dict:
    camps = session.query(Camp).order_by(Camp.hue_index).all()
    protected = {aid for (aid,) in session.query(AccountCamp.account_id)
                 .filter(AccountCamp.basis.in_(("manual", "seed")))}
    for camp in camps:
        for anchor in camp.anchors or ():
            aid = anchor["account_id"] if isinstance(anchor, dict) else anchor
            if session.get(Account, aid):
                protected.add(aid)

    classification = run_rag_classification(session, protected_ids=protected)
    assigned_content = classification.get("assigned", 0)

    # Replace computed assignments only after the CPU-intensive scoring is complete.
    session.query(AccountCamp).filter(AccountCamp.basis == "computed").delete(synchronize_session=False)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return {"assigned": 0, "error": "Atribusi berubah selama klasifikasi"}

    assigned_network = _propagate_network_camps(session, camps, protected)
    if assigned_network:
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            return {"assigned": 0, "error": "Atribusi jejaring berubah selama klasifikasi"}

    # coordination_signal per kubu: radialitas terbaik anggotanya (single batch GROUP BY query)
    import sqlalchemy as sa
    all_member_rows = session.query(AccountCamp.camp_id, AccountCamp.account_id).all()
    members_by_camp: dict[str, list[str]] = defaultdict(list)
    all_member_ids: set[str] = set()
    for cid, aid in all_member_rows:
        members_by_camp[cid].append(aid)
        all_member_ids.add(aid)
    inbound_stats: dict[str, tuple[int, int]] = {}
    if all_member_ids:
        for tgt, tot_in, dist_in in session.query(
            Interaction.target_account_id,
            sa.func.count(Interaction.id),
            sa.func.count(sa.func.distinct(Interaction.source_account_id)),
        ).filter(Interaction.target_account_id.in_(all_member_ids)).group_by(Interaction.target_account_id).all():
            inbound_stats[tgt] = (int(tot_in or 0), int(dist_in or 0))
    for cp in camps:
        best_rad = None
        for m in members_by_camp.get(cp.id, ()):
            total_in, distinct_in = inbound_stats.get(m, (0, 0))
            if total_in >= 30:
                r = distinct_in / total_in
                best_rad = r if best_rad is None else max(best_rad, r)
        cp.coordination_signal = round(best_rad, 2) if best_rad is not None else None

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return {"assigned": 0, "error": "integrity (skor computed berubah saat commit)"}
    invalidate_cache()
    return {
        "assigned": assigned_content + assigned_network,
        "assigned_network": assigned_network,
        "assigned_content": assigned_content,
        "rag_high": classification.get("assigned_high", 0),
        "rag_medium": classification.get("assigned_medium", 0),
        "skipped_single_post": classification.get("skipped_single_post", 0),
        "kb_docs_total": classification.get("kb_docs_total", 0),
        "coordination_signal_set": sum(1 for cp in camps if cp.coordination_signal is not None),
    }

