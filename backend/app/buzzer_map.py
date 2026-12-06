"""Build and cache the national map aggregates and participant ordering."""
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

import networkx as nx
from sqlalchemy import func

from .bot_filter import extract_handle, is_non_political_bot
from .context_matcher import evidence_fingerprint, has_author_voice, target_stance_evidence
from .graph_service import EDGE_TYPE_WEIGHT
from .issue_actors import SENTIMENTS, UNASSIGNED, author_sentiment_rows
from .issue_participants import post_kind_expression
from .models import Account, AccountCamp, Camp, Interaction, Issue, Post, StanceOverride, get_session
from .rag_classifier import is_news_media_account

_CACHE: dict[str, tuple] = {}
CACHE_TTL_S = 300
TOP_MULTI_ISSUE_LIMIT = 10
KNOWN_MEDIA_HANDLES = {"radioelshinta", "radioelshinta90fm"}
MIN_CLUSTER_FOR_CANDIDATE = 20  # klaster lebih kecil dari ini tidak diusulkan jadi kubu baru


def compute_buzzer_map(limit: int = 10, offset: int = 0) -> dict:
    snapshot, ordered_ids, account_stats = _buzzer_snapshot()
    ids = ordered_ids[offset:offset + limit]
    with get_session() as session:
        labels = dict(session.query(Account.id, Account.handle).filter(Account.id.in_(ids)).all())
    accounts = [
        {"id": aid, "label": labels.get(aid) or aid.rsplit("|", 1)[0], **account_stats(aid)}
        for aid in ids
    ]
    return {**snapshot, "accounts": accounts, "limit": limit, "offset": offset}


def _buzzer_snapshot():
    """Bangun snapshot Peta Buzzer Nasional (cache 300s): matriks kubu×isu, daftar akun
    (camp/issues_count/stance_vector/degree/cluster_id), dan kandidat kubu baru.

    Kandidat = klaster Louvain ≥ MIN_CLUSTER_FOR_CANDIDATE yang mayoritas anggotanya
    belum berkubu; tiap kandidat bawa hub, radialitas (distinct feeder / total interaksi
    MENTAH — jangan bobot komputasi), dan distribusi seed stance-nya.
    """
    hit = _CACHE.get("map")
    if hit and time.time() - hit[0] < CACHE_TTL_S:
        return hit[1:]

    session = get_session()
    try:
        # --- Graf global berbobot (sama param Louvain dg komputasi graph: seed 42) ---
        G = nx.DiGraph()
        degree = Counter()
        edges = session.query(
            Interaction.source_account_id, Interaction.target_account_id, Interaction.type, Interaction.weight,
        ).yield_per(2000)
        for source, target, kind, weight in edges:
            weight = weight or 1
            degree[source] += weight
            degree[target] += weight
            w = EDGE_TYPE_WEIGHT.get(kind, 0.5) * weight
            if G.has_edge(source, target):
                G[source][target]["weight"] += w
            else:
                G.add_edge(source, target, weight=w)
        UG = G.to_undirected()
        comms = [c for c in nx.community.louvain_communities(UG, weight="weight", seed=42) if len(c) >= MIN_CLUSTER_FOR_CANDIDATE]
        comms.sort(key=len, reverse=True)
        node2cluster = {n: ci for ci, c in enumerate(comms, 1) for n in c}

        from .actor_map import is_political_issue
        all_issue_objs = session.query(Issue).all()
        issues = {i.id: i.name for i in all_issue_objs}
        pol_issue_ids = {i.id for i in all_issue_objs if is_political_issue(i.name, i.query, i.category)}
        issue_counts = session.query(
            Post.account_id, func.count(func.distinct(Post.issue_id)).label("count"),
        ).filter(Post.issue_id.in_(pol_issue_ids)).group_by(Post.account_id).subquery()
        issues_count = Counter()
        cross_issue_accounts = {}
        for aid, n, handle, display_name, tier in session.query(
            issue_counts.c.account_id, issue_counts.c.count, Account.handle, Account.display_name, Account.tier,
        ).outerjoin(Account, Account.id == issue_counts.c.account_id):
            issues_count[aid] = n
            if n >= 2:
                cross_issue_accounts[aid] = (handle, display_name, tier)
        # --- kubu & stance per akun ---
        camps_by_acc: dict[str, list] = defaultdict(list)
        for ac in session.query(AccountCamp).all():
            camps_by_acc[ac.account_id].append(ac)
        rank = {"manual": 0, "seed": 1, "computed": 2}
        stance_vec: dict[str, dict[str, float]] = defaultdict(dict)
        stance_rows = session.query(StanceOverride).all()
        for so in stance_rows:
            if so.stance_score is None:
                continue
            nm = issues.get(so.issue_id, "global") if so.issue_id else "global"
            stance_vec[so.account_id][nm] = so.stance_score

        def best_camp(aid: str):
            acs = camps_by_acc.get(aid) or []
            return min(acs, key=lambda a: (rank.get(a.basis, 3), -(a.score or 0), a.camp_id)) if acs else None

        all_ids = set(G.nodes) | {aid for (aid,) in session.query(Post.account_id).distinct() if aid}
        ordered_ids = sorted(all_ids, key=lambda aid: (-issues_count[aid], -degree[aid], aid))

        def account_stats(aid: str) -> dict:
            bc = best_camp(aid)
            return {
                "camp": bc.camp_id if bc else None,
                "camp_score": bc.score if bc else None,
                "camp_basis": bc.basis if bc else None,
                "camp_evidence": bc.evidence if bc else None,
                "issues_count": issues_count.get(aid, 0),
                "stance_vector": stance_vec.get(aid, {}),
                "degree": degree.get(aid, 0),
                "cluster_id": node2cluster.get(aid),
            }

        # --- matriks kubu × isu: rata-rata stance member kubu di tiap isu ---
        camp_list = session.query(Camp).order_by(Camp.hue_index).all()
        media_camps = {camp.id for camp in camp_list if camp.camp_type == "media"}
        cross_issue_rankings = {"media": [], "other": []}
        unknown_identity = automated = rankable = 0
        for aid in ordered_ids:
            if issues_count[aid] < 2:
                break
            handle, display_name, tier = cross_issue_accounts[aid]
            if is_non_political_bot(aid) or is_non_political_bot(handle):
                automated += 1
                continue
            label = next((
                value.strip() for value in (handle, display_name)
                if value and any(char.isalpha() for char in value)
            ), None)
            if label is None:
                unknown_identity += 1
                continue

            rankable += 1
            if all(len(entries) == TOP_MULTI_ISSUE_LIMIT for entries in cross_issue_rankings.values()):
                continue
            if tier == "media":
                media_basis = "tier"
            elif extract_handle(handle) in KNOWN_MEDIA_HANDLES:
                media_basis = "known_media"
            elif any(ac.camp_id in media_camps for ac in camps_by_acc.get(aid, ())):
                media_basis = "media_camp"
            elif is_news_media_account(label):
                media_basis = "handle_pattern"
            else:
                media_basis = None

            group = cross_issue_rankings["media" if media_basis else "other"]
            if len(group) < TOP_MULTI_ISSUE_LIMIT:
                best = best_camp(aid)
                group.append({
                    "id": aid, "label": label, "issues_count": issues_count[aid], "degree": degree[aid],
                    "camp": best.camp_id if best else None, "media_basis": media_basis,
                })

        visible_actors = {row["id"]: row for row in cross_issue_rankings["other"]}
        targets = {camp.id: camp.content_keywords for camp in camp_list
                   if camp.camp_type in ("patron", "party") and camp.content_keywords}
        if visible_actors:
            activity = defaultdict(Counter)
            signals = defaultdict(Counter)
            sources = {}
            seen = set()
            for aid, body, kind, url in session.query(
                Post.account_id, Post.content_text, post_kind_expression(), Post.url,
            ).filter(Post.account_id.in_(visible_actors)).order_by(Post.created_at.desc(), Post.id).yield_per(200):
                activity[aid][kind] += 1
                if kind not in ("original", "reply") or not body or not has_author_voice(body):
                    continue
                for target, evidence in target_stance_evidence(body, targets).items():
                    direction = "campuran" if len(evidence) > 1 else next(iter(evidence))
                    signature = tuple(sorted(evidence_fingerprint(phrase) for phrase in evidence.values()))
                    key = (aid, target, direction, signature)
                    if key not in seen:
                        seen.add(key)
                        signals[aid][(target, direction)] += 1
                        if url:
                            sources.setdefault((aid, target, direction), url)
            for aid, row in visible_actors.items():
                counts = activity[aid]
                row["own_posts"] = counts["original"] + counts["reply"]
                row["redistributed_posts"] = counts["repost"] + counts["quote"]
                row["content_signals"] = [
                    {"target": target, "direction": direction, "posts": count,
                     "source_url": sources.get((aid, target, direction))}
                    for (target, direction), count in signals[aid].most_common(3)
                ]

        issue_stances = {
            (row.account_id, row.issue_id): row.stance_score
            for row in stance_rows if row.issue_id is not None and row.stance_score is not None
        }
        cells = defaultdict(Counter)
        for author in author_sentiment_rows(session).yield_per(1500):
            assigned = best_camp(author.account_id)
            for cohort in ("all", assigned.camp_id if assigned else UNASSIGNED):
                cell = cells[cohort, author.issue_id]
                cell["n"] += 1
                cell["posts"] += author.posts
                for tone in SENTIMENTS:
                    cell[tone] += getattr(author, tone) > 0
                if not any(getattr(author, tone) for tone in SENTIMENTS):
                    cell["unknown"] += 1
                stance = issue_stances.get((author.account_id, author.issue_id))
                if stance is not None:
                    cell["stance_n"] += 1
                    cell["stance_sum"] += stance

        matrix = [{
            "camp": cohort, "issue": issues[issue_id], "n": cell["n"], "posts": cell["posts"],
            **{tone: cell[tone] for tone in (*SENTIMENTS, "unknown")},
            "avg_stance": round(cell["stance_sum"] / cell["stance_n"], 3) if cell["stance_n"] else None,
            "stance_n": cell["stance_n"],
        } for (cohort, issue_id), cell in cells.items() if issue_id in issues]

        # --- kandidat kubu baru: klaster besar tanpa anggota berkubu ---
        candidates = []
        for ci, community in enumerate(comms, 1):
            named = sum(1 for member in community if best_camp(member))
            if named < max(2, len(community) // 10):
                hub = min(community, key=lambda aid: (-UG.degree(aid, weight="weight"), aid))
                candidates.append((ci, community, hub))

        hubs = [hub for _, _, hub in candidates]
        hub_labels = dict(session.query(Account.id, Account.handle).filter(Account.id.in_(hubs)).all())
        inbound = {
            aid: (total, distinct) for aid, total, distinct in session.query(
                Interaction.target_account_id, func.count(Interaction.id),
                func.count(func.distinct(Interaction.source_account_id)),
            ).filter(Interaction.target_account_id.in_(hubs)).group_by(Interaction.target_account_id)
        }
        seed_stances = defaultdict(Counter)
        for so in stance_rows:
            if so.basis == "seed" and (cluster := node2cluster.get(so.account_id)) is not None:
                seed_stances[cluster]["pro" if (so.stance_score or 0) >= 0 else "kontra"] += 1

        unassigned = []
        for ci, community, hub in candidates:
            total, distinct = inbound.get(hub, (0, 0))
            unassigned.append({
                "cluster_id": ci, "size": len(community), "hub": hub_labels.get(hub) or hub,
                "hub_account_id": hub,
                "coordination_signal": round(distinct / total, 2) if total >= 30 else None,
                "seeded_stance": dict(seed_stances[ci]),
            })

        result = {
            "generated_at": int(datetime.now(timezone.utc).timestamp() * 1000),
            "camps": [{"id": cp.id, "label": cp.label, "type": cp.camp_type, "hue_index": cp.hue_index}
                      for cp in camp_list],
            "issues": list(issues.values()),
            "matrix": matrix,
            "summary": {
                "total_accounts": len(all_ids),
                "assigned_accounts": sum(best_camp(aid) is not None for aid in all_ids),
                "multi_issue_accounts": sum(n >= 2 for n in issues_count.values()),
                "rankable_multi_issue_accounts": rankable,
                "automated_multi_issue_accounts": automated,
                "unresolved_multi_issue_accounts": unknown_identity,
            },
            "top_multi_issue": cross_issue_rankings,
            "unassigned_candidates": unassigned,
        }
        _CACHE["map"] = (time.time(), result, ordered_ids, account_stats)
        return result, ordered_ids, account_stats
    finally:
        session.close()


def invalidate_buzzer_map() -> None:
    _CACHE.pop("map", None)
