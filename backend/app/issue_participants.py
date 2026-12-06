"""Rank participants from posts attached to a single monitored issue."""
from collections import Counter, defaultdict
from datetime import timezone

from sqlalchemy import case, func
from sqlalchemy.orm import aliased

from .account_identity import account_identity, has_readable_identity
from .bot_filter import is_non_political_bot
from .context_matcher import evidence_fingerprint, has_author_voice, target_stance_evidence
from .models import Account, AccountCamp, Camp, Interaction, Issue, Post

POST_KINDS = ("original", "quote", "repost", "reply", "unknown")
ORIGINAL_TYPES = (
    "post", "tweet", "video", "photo", "image", "carousel", "externalurl", "mediacontainermediaset",
)


def post_kind_expression():
    kind = func.lower(func.trim(Post.post_type))
    return case(
        (kind.in_(("quote", "quoted", "quote_tweet")), "quote"),
        (kind.in_(("reply", "comment")), "reply"),
        (kind.in_(("retweet", "repost", "reshare")), "repost"),
        (func.lower(func.ltrim(Post.content_text)).like("rt @%"), "repost"),
        (kind.in_(ORIGINAL_TYPES), "original"),
        else_="unknown",
    )


def account_issue_activity(session, account_id: str) -> list[dict]:
    kind = post_kind_expression()
    by_issue = defaultdict(Counter)
    for name, post_kind, count in session.query(Issue.name, kind, func.count(Post.id)).join(
        Post, Post.issue_id == Issue.id,
    ).filter(Post.account_id == account_id).group_by(Issue.name, kind):
        by_issue[name][post_kind] = count
    for (name,) in session.query(Issue.name).join(Interaction, Interaction.issue_id == Issue.id).filter(
        Interaction.target_account_id == account_id, Interaction.type.in_(("rt", "mention", "reply")),
    ).distinct():
        by_issue.setdefault(name, Counter())
    ordered = sorted(by_issue.items(), key=lambda item: (-item[1]["original"], -sum(item[1].values()), item[0].casefold()))
    return [{"name": name, "activity": dict(counts), "network_only": not counts} for name, counts in ordered]


def issue_participants(
    session, issue: Issue, limit: int, focus: str | None,
    amplifier_offset: int = 0, amplifier_kind: str | None = None, named_only: bool = False,
    include_signals: bool = False, signal_offset: int = 0, include_links: bool = False,
    hide_media: bool = False,
) -> dict:
    issue_posts = session.query(
        Post.account_id, Post.created_at, Post.engagement, Post.shares,
        post_kind_expression().label("kind"),
    ).filter(Post.issue_id == issue.id).cte("issue_posts")
    p = issue_posts.c
    kind_metrics = []
    for kind in POST_KINDS:
        kind_metrics.extend([
            func.sum(case((p.kind == kind, 1), else_=0)).label(f"{kind}_posts"),
            func.sum(case((p.kind == kind, func.coalesce(p.engagement, 0)), else_=0)).label(f"{kind}_engagement"),
        ])
    rollup = session.query(
        p.account_id,
        func.count().label("posts_count"),
        func.min(p.created_at).label("first_seen"),
        func.min(case((p.kind == "original", p.created_at))).label("first_original_at"),
        func.max(p.created_at).label("last_seen"),
        func.coalesce(func.sum(p.engagement), 0).label("engagement_total"),
        func.coalesce(func.sum(p.shares), 0).label("shares"),
        *kind_metrics,
    ).group_by(p.account_id).cte("issue_accounts")
    all_accounts = session.query(rollup, Account.handle, Account.display_name, Account.platform, Account.profile_image, Account.tier) \
        .join(Account, Account.id == rollup.c.account_id)
    query = all_accounts.filter(has_readable_identity(session, Account.handle, Account.display_name)) if named_only else all_accounts
    if hide_media:
        media_camp_accs = session.query(AccountCamp.account_id).join(Camp).filter(Camp.camp_type == "media")
        query = query.filter(Account.id.not_in(media_camp_accs), (Account.tier.is_(None) | (Account.tier != "media")))
    c = rollup.c
    shares_and_reposts = c.repost_posts + c.quote_posts + c.shares
    amplifiers = query.filter((c.engagement_total > 0) | (shares_and_reposts > 0))
    if amplifier_kind == "original":
        amplifiers = amplifiers.filter(c.original_posts > 0)
    elif amplifier_kind == "repost_only":
        amplifiers = amplifiers.filter(c.repost_posts == c.posts_count)
    amplifier_page = amplifiers.order_by(
        shares_and_reposts.desc(), c.engagement_total.desc(), c.account_id,
    ).offset(amplifier_offset).limit(limit + 1).all()
    rankings = {
        "early": query.filter(c.first_seen.isnot(None)).order_by(c.first_seen, c.account_id).limit(min(limit, 5)).all(),
        "amplifiers": amplifier_page[:limit],
        "engagement": query.filter(c.engagement_total > 0)
            .order_by(c.engagement_total.desc(), c.posts_count.desc(), c.account_id).limit(limit).all(),
        "original": query.filter(c.original_posts > 0)
            .order_by(c.original_engagement.desc(), c.original_posts.desc(), c.account_id).limit(limit).all(),
    }
    camp_catalog = session.query(Camp).order_by(Camp.hue_index).all()
    account_signals = {}
    signals_page = None
    if include_signals:
        from .rag_classifier import is_news_media_account

        targets = {camp.id: camp.content_keywords for camp in camp_catalog
                   if camp.camp_type in ("patron", "party") and camp.content_keywords}
        media_ids = session.query(AccountCamp.account_id).join(Camp).filter(Camp.camp_type == "media")
        eligible = query.with_entities(c.account_id).filter(c.account_id.not_in(media_ids)).subquery()
        statements = session.query(Post.account_id, Post.content_text).join(
            eligible, Post.account_id == eligible.c.account_id,
        ).filter(Post.issue_id == issue.id, post_kind_expression().in_(("original", "reply")))
        signals = defaultdict(Counter)
        seen = set()
        for aid, text in statements.yield_per(200):
            if not text or is_non_political_bot(aid) or not has_author_voice(text):
                continue
            if is_news_media_account(aid.split("|", 1)[0]):
                continue
            for target, evidence in target_stance_evidence(text, targets).items():
                direction = "campuran" if len(evidence) > 1 else next(iter(evidence))
                key = (aid, target, direction, tuple(sorted(evidence_fingerprint(q) for q in evidence.values())))
                if key not in seen:
                    seen.add(key)
                    signals[aid][(target, direction)] += 1
        account_signals = {
            aid: [{"target": target, "direction": direction, "posts": count}
                  for (target, direction), count in counts.most_common(3)]
            for aid, counts in signals.items()
        }
        rows = query.filter(c.account_id.in_(signals)).all() if signals else []
        rows.sort(key=lambda row: (-sum(signals[row.account_id].values()), -row.engagement_total, row.account_id))
        rankings["opinion"] = rows[signal_offset:signal_offset + limit]
        signals_page = {"offset": signal_offset, "limit": limit, "total": len(rows),
                        "has_next": signal_offset + limit < len(rows)}
    participants = {}
    for category, rows in rankings.items():
        offset = {"amplifiers": amplifier_offset, "opinion": signal_offset}.get(category, 0)
        start = offset + 1
        for position, row in enumerate(rows, start):
            participants.setdefault(row.account_id, {"row": row, "roles": {}})["roles"][category] = position

    if focus and focus not in participants:
        row = all_accounts.filter(c.account_id == focus).one_or_none()
        if row:
            participants[focus] = {"row": row, "roles": {}}

    camp_order = {"manual": 0, "seed": 1, "computed": 2}
    account_camps = defaultdict(list)
    if participants:
        for ac in session.query(AccountCamp).filter(AccountCamp.account_id.in_(participants)):
            account_camps[ac.account_id].append({
                "camp": ac.camp_id, "basis": ac.basis, "score": ac.score, "evidence": ac.evidence or [],
            })
    accounts = []
    for aid, participant in participants.items():
        data = dict(participant["row"]._mapping)
        for key in ("first_seen", "last_seen", "first_original_at"):
            if data[key] is not None:
                data[key] = data[key].replace(tzinfo=timezone.utc)
        assignments = sorted(account_camps[aid], key=lambda cp: (camp_order.get(cp["basis"], 3), -(cp["score"] or 0)))
        breakdown = {
            kind: {"posts": data.pop(f"{kind}_posts"), "engagement": data.pop(f"{kind}_engagement")}
            for kind in POST_KINDS
        }
        data.update(
            **account_identity(data["handle"], data["display_name"]),
            id=aid, camps=assignments, camp=assignments[0]["camp"] if assignments else None,
            roles=participant["roles"], activity=breakdown,
            content_signals=account_signals.get(aid, []),
            reposts=breakdown["repost"]["posts"] + breakdown["quote"]["posts"],
        )
        accounts.append(data)

    links = []
    linked_accounts = {}
    if include_links and participants:
        link_weight = func.sum(func.coalesce(Interaction.weight, 1))
        src, dst = aliased(Account), aliased(Account)
        participants_in_issue = session.query(rollup.c.account_id)
        overlap = (case((src.id.in_(participants), 1), else_=0) + case((dst.id.in_(participants), 1), else_=0))
        interactions = session.query(src.id, src.handle, src.display_name, dst.id, dst.handle, dst.display_name,
                                     link_weight).select_from(Interaction).join(
            src, src.id == Interaction.source_account_id,
        ).join(dst, dst.id == Interaction.target_account_id).filter(
            Interaction.issue_id == issue.id, src.id != dst.id,
            src.id.in_(participants_in_issue), dst.id.in_(participants_in_issue),
        )
        if named_only:
            interactions = interactions.filter(has_readable_identity(session, src.handle, src.display_name),
                                               has_readable_identity(session, dst.handle, dst.display_name))
        interactions = interactions.group_by(src.id, src.handle, src.display_name, dst.id, dst.handle, dst.display_name)
        for source, sh, sn, target, th, tn, weight in interactions.order_by(
            overlap.desc(), link_weight.desc(), src.id, dst.id,
        ).limit(40):
            if is_non_political_bot(source) or is_non_political_bot(target):
                continue
            additions = {aid: {"id": aid, **account_identity(handle, display)}
                         for aid, handle, display in ((source, sh, sn), (target, th, tn))
                         if aid not in participants and aid not in linked_accounts}
            if len(linked_accounts) + len(additions) > 6:
                continue
            linked_accounts.update(additions)
            links.append({"source": source, "target": target, "weight": weight})
            if len(links) == 10:
                break

    # Top viral originators (accounts most retweeted/mentioned within this issue, even if original post predates window)
    rt_inbound_rows = session.query(
        Interaction.target_account_id,
        func.sum(case((Interaction.type == "rt", Interaction.weight), else_=0)).label("rt_in"),
        func.sum(case((Interaction.type != "rt", Interaction.weight), else_=0)).label("men_in"),
        Account.handle,
        Account.display_name,
        Account.platform,
        Account.profile_image,
        Account.tier,
    ).join(Account, Account.id == Interaction.target_account_id).filter(
        Interaction.issue_id == issue.id,
    )
    if named_only:
        rt_inbound_rows = rt_inbound_rows.filter(has_readable_identity(session, Account.handle, Account.display_name))
    if hide_media:
        media_camp_accs_rt = session.query(AccountCamp.account_id).join(Camp).filter(Camp.camp_type == "media")
        rt_inbound_rows = rt_inbound_rows.filter(
            Account.id.not_in(media_camp_accs_rt),
            (Account.tier.is_(None) | (Account.tier != "media")),
        )
    originators = []
    from .rag_classifier import is_news_media_account as _is_media
    for tid, r_in, m_in, th, tdn, tplat, timg, ttier in rt_inbound_rows.group_by(
        Interaction.target_account_id, Account.handle, Account.display_name, Account.platform, Account.profile_image, Account.tier,
    ).order_by(func.sum(Interaction.weight).desc()).limit(limit * 2):
        if is_non_political_bot(tid):
            continue
        if hide_media and _is_media(th):
            continue
        ident = account_identity(th, tdn)
        originators.append({
            "id": tid,
            **ident,
            "handle": th,
            "display_name": tdn,
            "platform": tplat,
            "profile_image": timg,
            "tier": ttier,
            "rt_in": int(r_in or 0),
            "mention_in": int(m_in or 0),
            "is_media": bool(ttier == "media" or _is_media(th)),
        })
        if len(originators) >= limit:
            break

    return {
        "issue": {"id": issue.id, "name": issue.name},
        "accounts": accounts,
        "originators": originators,
        **({"links": links, "linked_accounts": list(linked_accounts.values())} if include_links else {}),
        "amplifiers_page": {"offset": amplifier_offset, "limit": limit, "has_next": len(amplifier_page) > limit},
        "signals_page": signals_page,
        "rankings": {category: [row.account_id for row in rows] for category, rows in rankings.items()},
        "camps": [
            {"id": cp.id, "label": cp.label, "type": cp.camp_type, "hue_index": cp.hue_index}
            for cp in camp_catalog
        ],
    }
