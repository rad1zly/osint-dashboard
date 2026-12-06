"""Multi-axis OSINT Actor Mapping Engine:
Memetakan aktor pengangkat isu politik (KOL viral vs kreator vs amplifikator RT),
posisi terhadap pemerintah (Oposisi vs Pro-Pemerintah vs Dinamika Antar-Faksi),
serta pihak/kubu yang didukung maupun diserang secara nyata dari korpus DB + jejaring SNA.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import re
from threading import Lock
import time

from sqlalchemy import case, func

from .account_identity import account_identity
from .bot_filter import extract_handle, is_non_political_bot
from .context_matcher import clean_post_text, evidence_fingerprint, has_author_voice, target_stance_evidence
from .issue_participants import post_kind_expression
from .models import Account, AccountCamp, Camp, Interaction, Issue, Post, StanceOverride, get_session
from .rag_classifier import is_news_media_account

_ACTOR_MAP_CACHE: dict[str, tuple[float, dict]] = {}
_ACTOR_MAP_LOCK = Lock()
CACHE_TTL_S = 300

NON_POLITICAL_ISSUE_RE = re.compile(
    r"(?:\bbadak\s+jawa\b|\bkasus\s+ispa\b|\bkekeringan\b|\bkarhutla\b|\bhektar\s+kebakaran\b|"
    r"\bkabut\s+asap\b|\blongsor\b|\bbanjir\b|\bgta\s*6\b|\bliburan\b|\bxxi\b|\byamaha\b|"
    r"\bweling\b|\bkecelakaan\b|\bkapal\b)",
    re.I,
)
POLITICAL_ISSUE_RE = re.compile(
    r"(?:\bpresiden\b|\bprabowo\b|\bgibran\b|\bjokowi\b|\bdpr\b|\bkpk\b|\bkapolri\b|\bmbg\b|"
    r"\bkomdigi\b|\bdasco\b|\bdemo\b|\bunjuk\s+rasa\b|\bmakar\b|\bsadap\b|\bruu\b|\buu\b|"
    r"\btarif\b|\bpp\s+tunas\b|\bburuh\b|\bmay\s+day\b|\bdensus\b|\bpapua\b|\baceh\b|"
    r"\bsubsidi\b|\bbsu\b|\bmenteri\b|\bpemerintah\b|\bkebijakan\b|\bpartai\b|\bpemilu\b|\bbssn\b)",
    re.I,
)

RT_PREFIX_RE = re.compile(r"^\s*RT\s+@([\w.]{2,40}):\s*(.+)", re.S | re.I)

# Official / well-known political reference handles for network co-amplification
KNOWN_CAMP_HANDLES: dict[str, tuple[str, str]] = {
    "prabowo": ("prabowo", "pro_pemerintah"),
    "gerindra": ("gerindra", "pro_pemerintah"),
    "habiburokhman": ("gerindra", "pro_pemerintah"),
    "sufmidasco": ("gerindra", "pro_pemerintah"),
    "ridwankamil": ("golkar", "pro_pemerintah"),
    "gibran_tweet": ("gibran", "pro_pemerintah"),
    "jokowi": ("solo", "antar_faksi"),
    "kaesangp": ("psi", "antar_faksi"),
    "psi_id": ("psi", "antar_faksi"),
    "zul_hasan": ("pan", "pro_pemerintah"),
    "amanatnasional": ("pan", "pro_pemerintah"),
    "aniesbaswedan": ("anies", "oposisi"),
    "ganjarpranowo": ("ganjar", "oposisi"),
    "pdiperjuangan": ("pdip", "oposisi"),
}

SPAM_PROMO_RE = re.compile(
    r"(?:follow\s+on\s+kick|thank\s+you\s+so\s+much\s+for\s+watching|claim\s+[\w\s']+\s+book\s+for\s+free|"
    r"earn\s+up\s+to\s+\d+\s+million|open\s+bantuan\s+free|jual\s+akun|link\s+di\s+bio\s+shopee)",
    re.I,
)


def is_political_issue(name: str | None, query: str | None = None, category: str | None = None) -> bool:
    if category in ("political", "general"):
        return category == "political"
    name = name or ""
    if POLITICAL_ISSUE_RE.search(name):
        return True
    return not NON_POLITICAL_ISSUE_RE.search(name) and bool(POLITICAL_ISSUE_RE.search(query or ""))

def invalidate_actor_map() -> None:
    with _ACTOR_MAP_LOCK:
        _ACTOR_MAP_CACHE.clear()


def _build_snapshot() -> dict:
    with _ACTOR_MAP_LOCK:
        return _cached_snapshot()


def _cached_snapshot() -> dict:
    hit = _ACTOR_MAP_CACHE.get("snapshot")
    if hit and time.time() - hit[0] < CACHE_TTL_S:
        return hit[1]

    session = get_session()
    try:
        camps = session.query(Camp).order_by(Camp.hue_index).all()
        camps_by_id = {c.id: c for c in camps}
        media_camp_ids = {c.id for c in camps if c.camp_type == "media"}
        political_targets = {
            c.id: c.content_keywords or []
            for c in camps
            if c.camp_type != "media" and c.content_keywords
        }
        camp_quick_re: dict[str, re.Pattern] = {}
        all_kw_parts: list[str] = []
        for cid, kws in political_targets.items():
            parts = [r"\s+".join(re.escape(w) for w in kw.strip().split()) for kw in kws if kw and len(kw.strip()) >= 2]
            if parts:
                camp_quick_re[cid] = re.compile(rf"(?<![\w])(?:{'|'.join(parts)})(?![\w])", re.I)
                all_kw_parts.extend(parts)
        any_camp_kw_re = re.compile(rf"(?<![\w])(?:{'|'.join(sorted(set(all_kw_parts), key=len, reverse=True))})(?![\w])", re.I) if all_kw_parts else None

        issues_all = {i.id: i for i in session.query(Issue).all()}
        pol_issue_ids = {iid for iid, iss in issues_all.items() if is_political_issue(iss.name, iss.query, iss.category)}

        # Accounts metadata
        acc_meta: dict[str, dict] = {}
        handle_to_twitter_id: dict[str, str] = {}
        for aid, handle, dname, plat, tier, pimg in session.query(
            Account.id, Account.handle, Account.display_name, Account.platform, Account.tier, Account.profile_image,
        ).yield_per(2000):
            ident = account_identity(handle, dname)
            acc_meta[aid] = {
                "handle": handle,
                "display_name": dname,
                "label": ident["label"],
                "public_handle": ident["public_handle"],
                "has_name": ident["has_name"],
                "platform": plat or "unknown",
                "tier": tier,
                "profile_image": pimg,
            }
            if (plat or "").lower() == "twitter" and handle:
                handle_to_twitter_id[handle.lower()] = aid

        # Camp assignments & Stance overrides
        basis_rank = {"manual": 0, "seed": 1, "computed": 2}
        ac_by_acc: dict[str, list[AccountCamp]] = defaultdict(list)
        for ac in session.query(AccountCamp).all():
            ac_by_acc[ac.account_id].append(ac)
        for lst in ac_by_acc.values():
            lst.sort(key=lambda x: (basis_rank.get(x.basis, 3), -(x.score or 0)))

        global_stance = {}
        for override in session.query(StanceOverride).filter(
            StanceOverride.issue_id.is_(None), StanceOverride.stance_score.isnot(None),
        ).order_by(case((StanceOverride.basis == "manual", 0), else_=1),
                   StanceOverride.updated_at.desc().nulls_last(), StanceOverride.id.desc()):
            global_stance.setdefault(override.account_id, override)

        # Pre-identify media accounts
        media_accounts: set[str] = set()
        for aid, m in acc_meta.items():
            if m["tier"] == "media":
                media_accounts.add(aid)
            elif any(ac.camp_id in media_camp_ids for ac in ac_by_acc.get(aid, ())):
                media_accounts.add(aid)
            elif is_news_media_account(m["handle"] or m["label"]):
                media_accounts.add(aid)

        # Per-account raw accumulators
        stats: dict[str, dict] = defaultdict(lambda: {
            "own_posts": 0,
            "profile_posts": 0,
            "rt_out_posts": 0,
            "engagement": 0.0,
            "issues": Counter(),
            "gov_pro": 0,
            "gov_contra": 0,
            "gov_pro_issues": set(),
            "gov_contra_issues": set(),
            "faksi_anti_solo_issues": set(),
            "supports": Counter(),
            "attacks": Counter(),
            "quotes": [],
            "sample_texts": [],
            "spam_hits": 0,
        })

        # Viral tweets reconstructed from `RT @handle: <body>`
        reposted_origins: dict[str, set[int]] = defaultdict(set)

        def analyze_authored_text(aid: str, body: str, url: str | None, issue_id: int | None) -> None:
            st = stats[aid]
            cleaned = clean_post_text(body)
            if not cleaned:
                return
            if SPAM_PROMO_RE.search(cleaned):
                st["spam_hits"] += 1
                return
            if len(st["sample_texts"]) < 8:
                st["sample_texts"].append(cleaned)
            if not any_camp_kw_re or not any_camp_kw_re.search(cleaned) or not has_author_voice(body):
                return

            targets = {cid: political_targets[cid] for cid, regex in camp_quick_re.items() if regex.search(cleaned)}
            evidence = target_stance_evidence(body, targets)
            supports = {cid for cid, directions in evidence.items() if "membela" in directions}
            attacks = {cid for cid, directions in evidence.items() if "menyerang" in directions}
            st["supports"].update(supports)
            st["attacks"].update(attacks)
            if (supports - attacks) & {"prabowo", "gibran", "gerindra"}:
                st["gov_pro"] += 1
                if issue_id is not None:
                    st["gov_pro_issues"].add(issue_id)
            if (attacks - supports) & {"prabowo", "gerindra", "pan"}:
                st["gov_contra"] += 1
                if issue_id is not None:
                    st["gov_contra_issues"].add(issue_id)
            if issue_id is not None and "prabowo" in supports - attacks and "solo" in attacks - supports:
                st["faksi_anti_solo_issues"].add(issue_id)

            if evidence and len(st["quotes"]) < 3:
                phrase = next(phrase for directions in evidence.values() for phrase in directions.values())
                snippet = phrase[:180].replace("\n", " ").strip()
                if snippet and not any(q["text"] == snippet for q in st["quotes"]):
                    st["quotes"].append({"text": snippet, "url": url})

        # Stream all posts once
        seen_text_per_acc: dict[str, set[str]] = defaultdict(set)
        activity_by_account = defaultdict(Counter)
        for aid, iid, kind, text, eng, url in session.query(
            Post.account_id, Post.issue_id, post_kind_expression(), Post.content_text,
            Post.engagement, Post.url,
        ).order_by(Post.issue_id.is_(None), Post.id).yield_per(2000):
            if not aid or is_non_political_bot(aid):
                continue
            if iid in issues_all:
                activity_by_account[aid][(iid, kind)] += 1
            if iid is not None and iid not in pol_issue_ids:
                continue

            raw_text = text or ""
            rt_match = RT_PREFIX_RE.match(raw_text)

            if kind == "repost":
                if iid is not None:
                    stats[aid]["rt_out_posts"] += 1
                if rt_match and iid is not None:
                    orig_h = rt_match.group(1)
                    orig_aid = handle_to_twitter_id.get(orig_h.lower(), f"{orig_h}|twitter")
                    if not is_non_political_bot(orig_aid) and orig_aid not in media_accounts:
                        reposted_origins[orig_aid].add(iid)
                continue

            if kind not in ("original", "reply") or aid in media_accounts:
                continue

            st = stats[aid]
            if iid is not None:
                st["own_posts"] += 1
                st["issues"][iid] += 1
            else:
                st["profile_posts"] += 1
            st["engagement"] += float(eng or 0)

            signature = evidence_fingerprint(raw_text)
            if signature and signature not in seen_text_per_acc[aid]:
                seen_text_per_acc[aid].add(signature)
                analyze_authored_text(aid, raw_text, url, iid)

        # Preserve inferred reach without presenting a repost as the author's text.
        for aid, issue_ids in reposted_origins.items():
            for iid in issue_ids:
                stats[aid]["issues"][iid] += 0

        # Post-check media style on sample_texts so unmarked media portals don't leak
        for aid in list(stats.keys()):
            m = acc_meta.get(aid)
            h = (m["handle"] if m else aid.split("|")[0]) or ""
            if is_news_media_account(h, stats[aid]["sample_texts"]):
                media_accounts.add(aid)

        # Interaction network (political issues + global post_view)
        rt_in: Counter = Counter()
        mention_in: Counter = Counter()
        rt_out_targets: dict[str, Counter] = defaultdict(Counter)
        inbound_issues: dict[str, set[int]] = defaultdict(set)

        for src, tgt, kind, weight, iid in session.query(
            Interaction.source_account_id,
            Interaction.target_account_id,
            Interaction.type,
            Interaction.weight,
            Interaction.issue_id,
        ).yield_per(3000):
            if iid is not None and iid not in pol_issue_ids:
                continue
            w = int(weight or 1)
            if kind == "rt":
                rt_in[tgt] += w
                rt_out_targets[src][tgt] += w
                if iid is not None:
                    inbound_issues[tgt].add(iid)
            elif kind in ("mention", "reply"):
                mention_in[tgt] += w
                if iid is not None:
                    inbound_issues[tgt].add(iid)

        # Pass 1: Determine direct stance pole & camp tendencies for originators/creators/seeds
        actor_pole: dict[str, tuple[str, str, float]] = {}  # aid -> (pole, basis, confidence)
        actor_primary_camp: dict[str, str] = {}

        all_candidate_ids = (set(stats.keys()) | set(rt_in.keys()) | set(rt_out_targets.keys())) - media_accounts
        for aid in all_candidate_ids:
            if is_non_political_bot(aid):
                continue
            ac_list = [a for a in ac_by_acc.get(aid, ()) if a.camp_id not in media_camp_ids]
            if ac_list:
                actor_primary_camp[aid] = ac_list[0].camp_id

            h_low = extract_handle(aid)
            if h_low in KNOWN_CAMP_HANDLES:
                cid, pole = KNOWN_CAMP_HANDLES[h_low]
                actor_primary_camp.setdefault(aid, cid)
                actor_pole[aid] = (pole, "known_actor", 0.95)
                continue

            # The map describes account-wide stance. Issue notes stay in the issue dossier.
            override = global_stance.get(aid)
            if override is not None:
                score = override.stance_score
                if score <= -0.2:
                    actor_pole[aid] = ("oposisi", override.basis, round(min(1.0, abs(score)), 2))
                    continue
                if score >= 0.2:
                    actor_pole[aid] = ("pro_pemerintah", override.basis, round(min(1.0, score), 2))
                    continue

            # Seed/manual camp
            if ac_list and ac_list[0].basis in ("manual", "seed"):
                cid = ac_list[0].camp_id
                st = stats.get(aid)
                if cid in ("prabowo", "gerindra", "gibran", "golkar", "pan", "bahlil", "erick", "andara", "pkb", "demokrat"):
                    pole = "antar_faksi" if (st and len(st["faksi_anti_solo_issues"]) >= 2) else "pro_pemerintah"
                    actor_pole[aid] = (pole, ac_list[0].basis, 0.92)
                    continue
                elif cid in ("anies", "ganjar", "pdip", "pks"):
                    actor_pole[aid] = ("oposisi", ac_list[0].basis, 0.90)
                    continue

            st = stats.get(aid)
            if not st:
                continue

            gp, gc = st["gov_pro"], st["gov_contra"]
            anti_solo = len(st["faksi_anti_solo_issues"])
            pro_issues, contra_issues = st["gov_pro_issues"], st["gov_contra_issues"]
            if anti_solo >= 2 and gp >= gc:
                actor_pole[aid] = ("pro_pemerintah", "content_faksi", round(min(0.90, 0.58 + 0.08 * (gp + anti_solo)), 2))
            elif len(contra_issues) >= 2 and gc >= gp * 1.5:
                actor_pole[aid] = ("oposisi", "content", round(min(0.92, 0.55 + 0.07 * gc), 2))
            elif len(pro_issues) >= 2 and gp >= gc * 1.5:
                actor_pole[aid] = ("pro_pemerintah", "content", round(min(0.92, 0.55 + 0.07 * gp), 2))
            elif pro_issues and contra_issues and len(pro_issues | contra_issues) >= 2:
                actor_pole[aid] = ("antar_faksi", "content_mixed", 0.60)

        # Pass 2: Co-Amplification Stance & Camp Propagation for Retweeters / Amplifiers
        network_amplifies_info: dict[str, list[dict]] = {}
        network_poles = {}
        for aid, targets in rt_out_targets.items():
            if aid in media_accounts or is_non_political_bot(aid):
                continue
            total_rt = sum(targets.values())
            if total_rt < 5:
                continue

            pole_weights: Counter = Counter()
            top_non_media_targets = []

            for tgt_id, w in targets.most_common(20):
                if tgt_id in media_accounts or is_news_media_account(extract_handle(tgt_id)):
                    continue
                tgt_h = acc_meta.get(tgt_id, {}).get("label") or extract_handle(tgt_id)
                tgt_pole = actor_pole.get(tgt_id)
                tgt_camp = actor_primary_camp.get(tgt_id)
                if len(top_non_media_targets) < 4:
                    top_non_media_targets.append({
                        "id": tgt_id,
                        "handle": tgt_h,
                        "weight": w,
                        "pole": tgt_pole[0] if tgt_pole else None,
                        "camp": tgt_camp,
                    })
                if tgt_pole:
                    pole_weights[tgt_pole[0]] += w
            if top_non_media_targets:
                network_amplifies_info[aid] = top_non_media_targets

            pol_rt_sum = sum(pole_weights.values())
            if pol_rt_sum >= 3:
                best_pole, best_w = pole_weights.most_common(1)[0]
                if best_w / pol_rt_sum >= 0.65:
                    network_poles[aid] = best_pole

        # Build final ranked actor records
        actors: list[dict] = []
        for aid in all_candidate_ids:
            if aid in media_accounts or is_non_political_bot(aid):
                continue
            m = acc_meta.get(aid)
            if not m or not m["has_name"]:
                continue

            st = stats.get(aid)
            own = (st["own_posts"] if st else 0)
            prof = (st["profile_posts"] if st else 0)
            if st and st["spam_hits"] > 0 and st["spam_hits"] >= (own + prof):
                continue

            in_rt = rt_in.get(aid, 0)
            in_men = mention_in.get(aid, 0)
            out_rt = sum(rt_out_targets[aid].values()) if aid in rt_out_targets else (st["rt_out_posts"] if st else 0)
            eng = round(st["engagement"], 1) if st else 0.0

            issue_set = set(st["issues"].keys()) if st else set()
            issue_set |= inbound_issues.get(aid, set())
            activity = activity_by_account.get(aid, {})
            issue_set.update(iid for iid, _ in activity if iid in pol_issue_ids)
            n_issues = len(issue_set)

            # Filter out tiny noise accounts (1 post, 0 RTs, low engagement, no stance/camp)
            ac_list = [a for a in ac_by_acc.get(aid, ()) if a.camp_id not in media_camp_ids]
            pole_info = actor_pole.get(aid)
            significant = (
                in_rt >= 25
                or eng >= 600
                or (own + prof) >= 3
                or out_rt >= 8
                or aid in network_poles
                or bool(ac_list)
                or (pole_info is not None and (in_rt >= 10 or (own + prof) >= 2 or out_rt >= 5))
            )
            if not significant:
                continue

            # Determine role
            if in_rt >= 40 or (eng >= 5000 and (own + prof) >= 2):
                role = "originator"
            elif (own + prof) >= 3 and (own + prof) >= out_rt:
                role = "creator"
            elif out_rt >= 5:
                role = "amplifier"
            else:
                role = "creator" if (own + prof) >= 1 else "originator"

            supports_out = []
            attacks_out = []
            pole_val = pole_info[0] if pole_info else "belum_terarah"
            if st:
                all_touched_camps = set(st["supports"].keys()) | set(st["attacks"].keys())
                net_sup = []
                net_att = []
                for cid in all_touched_camps:
                    if cid not in camps_by_id:
                        continue
                    s_h = st["supports"].get(cid, 0)
                    a_h = st["attacks"].get(cid, 0)
                    if s_h > a_h * 1.35 and (s_h >= 2 or (s_h == 1 and a_h == 0 and not (pole_val == "oposisi" and cid in ("prabowo", "gerindra", "gibran")))):
                        net_sup.append((s_h - a_h, s_h, cid))
                    elif a_h > s_h * 1.35:
                        net_att.append((a_h - s_h, a_h, cid))
                net_sup.sort(reverse=True)
                net_att.sort(reverse=True)
                for _, cnt, cid in net_sup[:3]:
                    supports_out.append({
                        "camp": cid,
                        "label": camps_by_id[cid].label,
                        "hits": cnt,
                        "basis": "content",
                        "score": None,
                    })
                for _, cnt, cid in net_att[:3]:
                    attacks_out.append({
                        "camp": cid,
                        "label": camps_by_id[cid].label,
                        "hits": cnt,
                    })

            issue_activity = []
            all_issue_ids = issue_set | {iid for iid, _ in activity}
            for iid in all_issue_ids:
                counts = {kind: activity.get((iid, kind), 0) for kind in ("original", "reply", "repost", "quote", "unknown")}
                issue_activity.append({
                    "name": issues_all[iid].name,
                    "political": iid in pol_issue_ids,
                    "activity": counts,
                    "network_only": not any(counts.values()),
                })
            issue_activity.sort(key=lambda item: (
                -item["activity"]["original"], -sum(item["activity"].values()), item["name"].casefold(),
            ))

            influence_score = (
                in_rt * 18.0
                + in_men * 4.0
                + min(eng, 250_000) * 0.08
                + (1500.0 if eng > 250_000 else 0.0)
                + own * 35.0
                + prof * 12.0
                + out_rt * 14.0
                + n_issues * 45.0
            )

            actors.append({
                "id": aid,
                "label": m["label"],
                "public_handle": m["public_handle"],
                "platform": m["platform"],
                "profile_image": m["profile_image"],
                "tier": m["tier"],
                "role": role,
                "issues_count": n_issues,
                "top_issues": [item["name"] for item in issue_activity if item["political"]],
                "issue_activity": issue_activity,
                "own_posts": own,
                "profile_posts": prof,
                "rt_in": in_rt,
                "mention_in": in_men,
                "rt_out": out_rt,
                "engagement": eng,
                "stance_pole": pole_info[0] if pole_info else "belum_terarah",
                "stance_basis": pole_info[1] if pole_info else None,
                "stance_confidence": pole_info[2] if pole_info else None,
                "faksi_anti_solo": bool(st and len(st["faksi_anti_solo_issues"]) >= 2),
                "camp": ac_list[0].camp_id if ac_list else None,
                "camp_basis": ac_list[0].basis if ac_list else None,
                "assignments": [{"camp": row.camp_id, "score": row.score, "basis": row.basis,
                                 "evidence": row.evidence or []} for row in ac_list],
                "network_pole": network_poles.get(aid),
                "supports": supports_out[:3],
                "attacks": attacks_out[:3],
                "amplifies": network_amplifies_info.get(aid, []),
                "quotes": (st["quotes"][:2] if st else []),
                "_influence": round(influence_score, 1),
            })

        actors.sort(key=lambda a: (-a["_influence"], -a["rt_in"], -a["engagement"], a["id"]))

        # Faction rollup: per camp -> top supporters & top attackers
        camp_rollup: dict[str, dict] = {}
        for cp in camps:
            if cp.camp_type == "media":
                continue
            sup_actors = [a for a in actors if any(s["camp"] == cp.id for s in a["supports"])]
            att_actors = [a for a in actors if any(s["camp"] == cp.id for s in a["attacks"])]
            if sup_actors or att_actors:
                camp_rollup[cp.id] = {
                    "camp_id": cp.id,
                    "label": cp.label,
                    "type": cp.camp_type,
                    "hue_index": cp.hue_index,
                    "supporters_count": len(sup_actors),
                    "attackers_count": len(att_actors),
                    "top_supporters": [{"id": a["id"], "label": a["label"], "platform": a["platform"], "role": a["role"]} for a in sup_actors[:5]],
                    "top_attackers": [{"id": a["id"], "label": a["label"], "platform": a["platform"], "role": a["role"]} for a in att_actors[:5]],
                }

        factions_list = sorted(
            camp_rollup.values(),
            key=lambda c: (-(c["supporters_count"] + c["attackers_count"]), c["hue_index"]),
        )

        pole_counts = Counter(a["stance_pole"] for a in actors)
        role_counts = Counter(a["role"] for a in actors)

        payload = {
            "generated_at": int(datetime.now(timezone.utc).timestamp() * 1000),
            "political_issues": [issues_all[iid].name for iid in sorted(pol_issue_ids) if iid in issues_all],
            "summary": {
                "total_mapped_actors": len(actors),
                "originators_count": role_counts["originator"],
                "creators_count": role_counts["creator"],
                "amplifiers_count": role_counts["amplifier"],
                "oposisi_count": pole_counts["oposisi"],
                "pro_pemerintah_count": pole_counts["pro_pemerintah"],
                "antar_faksi_count": sum(1 for a in actors if a["faksi_anti_solo"] or a["stance_pole"] == "antar_faksi"),
                "unaligned_count": pole_counts["belum_terarah"],
                "media_excluded_count": len(media_accounts),
            },
            "camps": [{"id": c.id, "label": c.label, "type": c.camp_type, "hue_index": c.hue_index} for c in camps],
            "factions": factions_list,
            "_actors": actors,
        }
        _ACTOR_MAP_CACHE["snapshot"] = (time.time(), payload)
        return payload
    finally:
        session.close()


def query_actor_map(
    *,
    role: str = "all",
    pole: str = "all",
    camp: str = "all",
    relation: str = "any",
    issue: str | None = None,
    platform: str | None = None,
    q: str | None = None,
    limit: int = 40,
    offset: int = 0,
) -> dict:
    snap = _build_snapshot()
    rows = snap["_actors"]
    q_low = (q or "").strip().lower()
    plat_low = (platform or "").strip().lower()

    filtered = []
    for a in rows:
        if role != "all" and a["role"] != role:
            continue
        if pole == "antar_faksi":
            if not (a["faksi_anti_solo"] or a["stance_pole"] == "antar_faksi"):
                continue
        elif pole != "all" and a["stance_pole"] != pole:
            continue
        if camp != "all":
            in_sup = any(s["camp"] == camp for s in a["supports"])
            in_att = any(s["camp"] == camp for s in a["attacks"])
            if relation == "support" and not in_sup:
                continue
            elif relation == "attack" and not in_att:
                continue
            elif relation == "any" and not (in_sup or in_att):
                continue
        if issue and not any(item["name"] == issue for item in a["issue_activity"]):
            continue
        if plat_low and a["platform"].lower() != plat_low:
            continue
        if q_low and q_low not in a["label"].lower() and q_low not in a["id"].lower():
            continue
        filtered.append(a)

    page = [
        {k: v for k, v in a.items() if not k.startswith("_")}
        for a in filtered[offset: offset + limit]
    ]
    return {
        "generated_at": snap["generated_at"],
        "summary": snap["summary"],
        "political_issues": snap["political_issues"],
        "camps": snap["camps"],
        "factions": snap["factions"],
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "actors": page,
    }
