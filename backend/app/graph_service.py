"""Graph layer: networkx → JSON nodes/edges sesuai kontrak front-end.

Cache hasil komputasi per kunci (issue, from, to); di-invalidate tiap collector masukin data
(just chore: panggil invalidate_cache() setelah collect). Louvain/betweenness gak dihitung
ulang per request.
"""
import time
from datetime import datetime, timedelta, timezone

from collections import defaultdict

import networkx as nx
from sqlalchemy import and_, case, func, or_

from .account_identity import account_identity
from .models import Account, Camp, AccountCamp, Interaction, Post, StanceOverride, get_session

_CACHE: dict[tuple, tuple[float, dict]] = {}
CACHE_TTL_S = 300  # fallback TTL; invalidasi aktif tetap lewat invalidate_cache()
# Bobot tipe edge (keputusan P2: reply terbukti langka 0,4% — jangan disetarakan rt).
EDGE_TYPE_WEIGHT = {"rt": 1.0, "mention": 0.7, "reply": 0.3, "cooccur": 0.2}


def invalidate_cache() -> None:
    _CACHE.clear()


def _parse_ms(val: str | None, default: datetime) -> datetime:
    if not val:
        return default
    return datetime.fromtimestamp(int(val) / 1000, tz=timezone.utc)



def _epoch_ms(value: datetime | None) -> int | None:
    return int(value.replace(tzinfo=timezone.utc).timestamp() * 1000) if value else None

def build_graph(issue: str | None, from_ms: str | None, to_ms: str | None,
                include_seeds: bool = False,
                platforms: list[str] | None = None,
                merge_platforms: bool = False) -> dict:
    """Bangun payload {nodes, edges} sesuai kontrak FE (cache per kunci).

    Node = SEMUA akun yang aktif di window (posting ATAU jadi endpoint edge), opsional +
    akun ber-baseline nonaktif (include_seeds). Edge = interaksi window (per-isu juga
    menyertakan edge global post_view yang target-nya aktif). Stance mengikuti rantai
    prioritas catatan isu lalu catatan global, dengan koreksi manual diutamakan
    dalam tiap lingkup. Sentimen unggahan tersedia terpisah. Louvain + betweenness
    memakai bobot tipe edge; payload `weight` tetap jumlah interaksi mentah.
    """
    now = datetime.now(timezone.utc)
    t_from = _parse_ms(from_ms, now - timedelta(days=7))
    t_to = _parse_ms(to_ms, now)
    # Kuantisasi default window ke jam: kalau tidak, `now` beda beberapa detik antar
    # request membuat kunci cache tak pernah sama → recompute terus (cache tak pernah hit).
    t_from = t_from.replace(minute=0, second=0, microsecond=0)
    t_to = t_to.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    key = (issue, int(t_from.timestamp()), int(t_to.timestamp()), include_seeds,
           tuple(sorted(platforms)) if platforms else (), merge_platforms)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL_S:
        return hit[1]

    session = get_session()
    try:
        q = session.query(Post).filter(Post.created_at >= t_from, Post.created_at <= t_to)
        if platforms:
            q = q.filter(Post.platform.in_(platforms))
        if issue:
            from .models import Issue
            iss = session.query(Issue).filter(Issue.name == issue).one_or_none()
            if iss is None:
                return {"nodes": [], "edges": []}
            q = q.filter(Post.issue_id == iss.id)
        sentiments = defaultdict(list)
        for aid, sentiment in q.with_entities(Post.account_id, Post.sentiment):
            sentiments[aid].append(sentiment)
        post_accs = set(sentiments)

        edges_q = session.query(Interaction).filter(
            Interaction.first_seen <= t_to, Interaction.last_seen >= t_from)
        if issue:
            # Edge isu + edge global (post_view inbound, issue_id NULL) yang target-nya
            # aktif di isu ini — lapisan amplifikasi ikut tampil di view per isu.
            edges_q = edges_q.filter(or_(
                Interaction.issue_id == iss.id,
                and_(Interaction.issue_id.is_(None), Interaction.target_account_id.in_(post_accs)),
            ))
        nodes, edges = [], []
        G = nx.Graph()
        DG = nx.DiGraph()
        edge_list = edges_q.all()
        for e in edge_list:
            if e.source_account_id not in post_accs and e.target_account_id not in post_accs:
                continue
            edges.append({
                "source": e.source_account_id, "target": e.target_account_id,
                "type": e.type, "weight": e.weight,
                "first_seen": _epoch_ms(e.first_seen),
                "last_seen": _epoch_ms(e.last_seen),
            })
            if G.has_edge(e.source_account_id, e.target_account_id):
                G[e.source_account_id][e.target_account_id]["weight"] += e.weight * EDGE_TYPE_WEIGHT.get(e.type, 0.5)
            else:
                G.add_edge(e.source_account_id, e.target_account_id, weight=e.weight * EDGE_TYPE_WEIGHT.get(e.type, 0.5))
            DG.add_edge(e.source_account_id, e.target_account_id)

        communities: dict[str, int] = {}
        if len(G) > 0:
            try:
                for i, comm in enumerate(nx.community.louvain_communities(G, weight="weight", seed=42)):
                    for n in comm:
                        communities[n] = i
            except Exception:
                pass
        bet = nx.betweenness_centrality(G, weight="weight") if len(G) <= 3000 else {}

        overrides = {}
        for override in session.query(StanceOverride).filter(StanceOverride.stance_score.isnot(None)).order_by(
            case((StanceOverride.basis == "manual", 0), else_=1),
            StanceOverride.updated_at.desc().nulls_last(), StanceOverride.id.desc(),
        ):
            overrides.setdefault((override.account_id, override.issue_id), override)
        camps_by_acc: dict[str, list] = defaultdict(list)
        for ac in session.query(AccountCamp).all():
            camps_by_acc[ac.account_id].append(ac)
        basis_rank = {"manual": 0, "seed": 1, "computed": 2}
        # Node dibuat untuk SEMUA akun yang muncul di rentang ini — yang posting DAN yang
        # cuma jadi target mention/RT (dangling edges) — bukan hanya yang posting.
        edge_acc_ids = {e.source_account_id for e in edge_list} | {e.target_account_id for e in edge_list}
        all_ids = post_accs | edge_acc_ids
        camp_ids = {aid for aid, acs in camps_by_acc.items()
                    if any(ac.basis in ("manual", "seed") for ac in acs)}
        if include_seeds:
            # Akun ber-baseline stance/kubu ikut jadi node walau nonaktif di window —
            # "akun yang diketahui arahnya tapi sedang diam" bernilai utk pemantauan.
            ov_accs = {aid for aid, iid in overrides if iid in (None, iss.id if issue else None)}
            all_ids |= ov_accs | camp_ids
        known = {a.id: a for a in session.query(Account).filter(Account.id.in_(all_ids)).all()} if all_ids else {}
        # §9a filter platform: node & edge di luar platform terpilih dibuang —
        # (filter pada query post saja TIDAK cukup: edge & seed membocorkan platform lain)
        if platforms:
            plat_ok = {aid for aid in all_ids
                       if known.get(aid) is not None
                       and (known[aid].platform or "").lower() in platforms}
            edge_list = [e for e in edge_list
                         if e.source_account_id in plat_ok and e.target_account_id in plat_ok]
            all_ids = {aid for aid in all_ids
                       if known.get(aid) is not None
                       and (known[aid].platform or "").lower() in platforms}
        # issues_count per akun (§7 Peta Buzzer: akun lintas-isu = sinyal antar-gerakan)
        ic_rows = session.query(Post.account_id, func.count(func.distinct(Post.issue_id))) \
            .filter(Post.account_id.in_(all_ids), Post.issue_id.isnot(None)) \
            .group_by(Post.account_id).all() if all_ids else []
        issues_count = dict(ic_rows)
        for aid in all_ids:
            acc = known.get(aid)
            handle, _, platform = aid.rpartition("|")
            # Penanda eksplisit utk FE: node hanya ada karena include_seeds (tanpa aktivitas)
            seed_only = include_seeds and aid not in post_accs and aid not in edge_acc_ids
            ov = overrides.get((aid, iss.id) if issue else (aid, None)) or overrides.get((aid, None))
            post_sentiments = sentiments.get(aid)
            stance_source = None
            if ov and ov.source_quote:
                stance_source = f"{ov.source_doc or 'baseline'} · \"{ov.source_quote}\""
            stance_note = ov.axis_note if ov else None
            # Atribusi kubu: prioritas manual > seed > computed, lalu skor tertinggi
            ac_list = camps_by_acc.get(aid) or []
            if ac_list:
                best_ac = min(ac_list, key=lambda a: (basis_rank.get(a.basis, 3), -(a.score or 0)))
                camp_fields = {"camp": best_ac.camp_id, "camp_score": best_ac.score,
                               "camp_basis": best_ac.basis, "camp_evidence": best_ac.evidence}
                # §8a: multi-kubu berskor — "terindikasi mendukung X, Y" bisa lebih dari satu
                camp_fields["camps"] = [
                    {"camp": a.camp_id, "score": a.score, "basis": a.basis}
                    for a in sorted(ac_list, key=lambda a: (basis_rank.get(a.basis, 3), -(a.score or 0)))
                ]
            else:
                camp_fields = {"camp": None, "camp_score": None, "camp_basis": None,
                               "camp_evidence": None, "camps": []}
            nodes.append({
                "id": aid,
                **account_identity(acc.handle if acc else handle, acc.display_name if acc else None),
                "platform": acc.platform if acc else (platform or "unknown"),
                "profile_image": acc.profile_image if acc else None,
                "tier": acc.tier if acc else None,
                "stance_score": ov.stance_score if ov else None,
                "stance_target": ov.stance_target if ov else None,
                "stance_basis": ov.basis if ov else "insufficient",
                "stance_scope": ("issue" if ov.issue_id is not None else "global") if ov else None,
                "stance_source": stance_source,
                "stance_note": stance_note,
                "seed_only": seed_only,
                **camp_fields,
                "issues_count": issues_count.get(aid, 0),
                "community": communities.get(aid),
                "degree": DG.degree(aid) if aid in DG else 0,
                "betweenness": round(bet.get(aid, 0.0), 5),
                "sentiment_avg": round(_sentiment_score(post_sentiments), 3) if post_sentiments else None,
                "first_seen": _epoch_ms(acc.first_seen) if acc else None,
                "last_seen": _epoch_ms(acc.last_seen) if acc else None,
            })
        if merge_platforms:
            # §9b: gabung akun lintas platform sesuai identity_links (union-find).
            # Node = satu orang; edge antar-orang diagregasi (weight dijumlah, self-loop dibuang).
            from .identity import person_map
            pmap = person_map(session)
            agg: dict[tuple, dict] = {}
            order: list[tuple] = []
            for e in edges:
                s_id = pmap.get(e["source"], e["source"])
                t_id = pmap.get(e["target"], e["target"])
                if s_id == t_id:
                    continue  # interaksi intra-person (satu orang dua akun) dibuang
                k = tuple(sorted((s_id, t_id)))
                if k not in agg:
                    ne = dict(e)
                    ne["source"], ne["target"] = s_id, t_id
                    agg[k] = ne
                    order.append(k)
                else:
                    ne = agg[k]
                    ne["weight"] = (ne["weight"] or 0) + (e["weight"] or 0)
                    for fld in ("first_seen", "last_seen"):
                        if e[fld] and ne[fld]:
                            ne[fld] = min(ne[fld], e[fld]) if fld == "first_seen" else max(ne[fld], e[fld])
            edges = [agg[k] for k in order]

            by_person: dict[str, list] = defaultdict(list)
            for n in nodes:
                by_person[pmap.get(n["id"], n["id"])].append(n)
            merged_nodes = []
            for pid, ns in by_person.items():
                primary = max(ns, key=lambda n: n["degree"])
                base = dict(primary)
                base["id"] = pid
                base["degree"] = sum(n["degree"] for n in ns)
                base["betweenness"] = max(n["betweenness"] for n in ns)
                base["issues_count"] = max(n["issues_count"] for n in ns)
                base["platform"] = sorted({n["platform"] for n in ns if n["platform"]})  # array
                camp_union: dict[str, float] = {}
                for n in ns:
                    for c in n.get("camps", []):
                        camp_union[c["camp"]] = max(camp_union.get(c["camp"], 0), c["score"])
                base["camps"] = [{"camp": k, "score": v} for k, v in camp_union.items()]
                base["merged_accounts"] = [
                    {"handle": n["label"], "platform": n["platform"]} for n in ns]
                merged_nodes.append(base)
            nodes = merged_nodes

        result = {"nodes": nodes, "edges": edges, "generated_at": int(now.timestamp() * 1000)}
        _CACHE[key] = (time.time(), result)
        return result
    finally:
        session.close()


def _sentiment_score(sents: list[str | None]) -> float:
    """Konversi label sentimen unggahan ke skor rata-rata -1..1."""
    if not sents:
        return 0.0
    val = {"positive": 1.0, "neutral": 0.0, "negative": -1.0}
    scores = [val.get(s, 0.0) for s in sents if s]
    return sum(scores) / len(scores) if scores else 0.0
