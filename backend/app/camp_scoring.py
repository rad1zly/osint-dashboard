"""Refresh computed affiliations from authored posts and preserve manual and seed labels."""
from collections import defaultdict
from threading import Lock

from sqlalchemy.exc import IntegrityError

from .graph_service import invalidate_cache
from .models import Account, AccountCamp, Camp, Interaction
from .rag_classifier import run_rag_classification

classification_lock = Lock()


def discard_unverified_computed_assignments(session) -> None:
    """Remove old political results until they can be recomputed under current rules."""
    assignments = session.query(AccountCamp).join(Camp).filter(
        AccountCamp.basis == "computed", Camp.camp_type != "media",
    )
    for assignment in assignments.yield_per(500):
        if not any(
            isinstance(item, dict) and item.get("method") == "local_tfidf_rag"
            and (item.get("supporting_issues", 0) >= 2 or item.get("distinct_days", 0) >= 3)
            for item in assignment.evidence or ()
        ):
            session.delete(assignment)
    session.commit()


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

    from .history_topics import refresh_history_topics
    history = refresh_history_topics(session)
    classification = run_rag_classification(session, protected_ids=protected)
    assigned_content = classification.get("assigned", 0)

    # Replace computed assignments only after the CPU-intensive scoring is complete.
    session.query(AccountCamp).filter(AccountCamp.basis == "computed").delete(synchronize_session=False)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return {"assigned": 0, "error": "Atribusi berubah selama klasifikasi"}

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
        "history_topics": history,
        "assigned": assigned_content,
        "assigned_network": 0,
        "assigned_content": assigned_content,
        "rag_high": classification.get("assigned_high", 0),
        "rag_medium": classification.get("assigned_medium", 0),
        "skipped_single_post": classification.get("skipped_single_post", 0),
        "kb_docs_total": classification.get("kb_docs_total", 0),
        "coordination_signal_set": sum(1 for cp in camps if cp.coordination_signal is not None),
    }
