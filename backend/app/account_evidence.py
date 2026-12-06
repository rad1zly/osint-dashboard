"""Collect bounded, attributable text evidence for active issue participants."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import logging
import re
import subprocess
from time import monotonic

from sqlalchemy import func

from .bot_filter import is_non_political_bot
from .context_matcher import evidence_fingerprint, has_author_voice, target_stance_evidence
from .issue_participants import ORIGINAL_TYPES, post_kind_expression
from .models import Account, AccountCamp, AccountEvidenceCheck, Camp, Issue, Post
from .rag_classifier import is_news_media_account


logger = logging.getLogger(__name__)
PROFILE_PLATFORMS = ("twitter", "tiktok", "instagram", "facebook", "youtube", "threads")
PROFILE_WINDOWS = ((0, 21), (21, 45), (45, 75))


def _eligible_account(account: Account) -> bool:
    return bool(account.platform in PROFILE_PLATFORMS and account.handle
                and re.fullmatch(r"[\w.][\w. -]{1,79}", account.handle)
                and not account.handle.isdecimal() and not is_non_political_bot(account.id)
                and not is_news_media_account(account.handle)
                and account.tier != "media")


def _participants_due(session, now, limit, targets):
    activity = session.query(Post.issue_id, Post.account_id, func.sum(Post.engagement).label("engagement")).join(
        Issue, Issue.id == Post.issue_id,
    ).filter(Issue.active == 1, Post.created_at >= now - timedelta(days=14),
             post_kind_expression().in_(("original", "reply"))).group_by(Post.issue_id, Post.account_id).having(
        func.sum(Post.engagement) > 0,
    ).subquery()
    ranked = session.query(
        activity.c.account_id, activity.c.engagement,
        func.row_number().over(partition_by=activity.c.issue_id,
                               order_by=(activity.c.engagement.desc(), activity.c.account_id)).label("rank"),
    ).subquery()
    scores = session.query(ranked.c.account_id, func.min(ranked.c.rank).label("rank"),
                           func.sum(ranked.c.engagement).label("engagement")).filter(ranked.c.rank <= 20).group_by(
        ranked.c.account_id,
    ).subquery()
    protected = session.query(AccountCamp.account_id).join(Camp).filter(
        AccountCamp.basis.in_(("manual", "seed")) | (Camp.camp_type == "media"),
    )
    candidates = session.query(Account).join(scores, scores.c.account_id == Account.id).outerjoin(
        AccountEvidenceCheck, AccountEvidenceCheck.account_id == Account.id,
    ).filter(Account.platform.in_(PROFILE_PLATFORMS), Account.id.not_in(protected),
             (AccountEvidenceCheck.next_check_at.is_(None) | (AccountEvidenceCheck.next_check_at <= now))).order_by(
        scores.c.rank, scores.c.engagement.desc(), Account.id,
    ).limit(limit * 15)
    eligible = {account.id: account for account in candidates if _eligible_account(account)}
    if not eligible:
        return []

    # Engagement determines the shortlist. A visible stance prioritizes accounts
    # whose fuller history may provide enough independent evidence for RAG.
    has_signal = set()
    local_posts = session.query(Post.account_id, Post.content_text).join(Issue, Issue.id == Post.issue_id).filter(
        Post.account_id.in_(eligible), Issue.active == 1, Post.created_at >= now - timedelta(days=14),
        post_kind_expression().in_(("original", "reply")),
    )
    for aid, text in local_posts.yield_per(200):
        if aid not in has_signal and text and has_author_voice(text) and target_stance_evidence(text, targets):
            has_signal.add(aid)
    return sorted(eligible.values(), key=lambda account: account.id not in has_signal)[:limit]


def _cross_issue_due(session, now, limit):
    cross_issue = session.query(Post.account_id, func.count(func.distinct(Post.issue_id)).label("issues")).filter(
        Post.issue_id.isnot(None), Post.created_at >= now - timedelta(days=75),
        post_kind_expression().in_(("original", "reply")),
    ).group_by(Post.account_id).having(func.count(func.distinct(Post.issue_id)) >= 2).subquery()
    protected = session.query(AccountCamp.account_id).join(Camp).filter(
        AccountCamp.basis.in_(("manual", "seed")) | (Camp.camp_type == "media"),
    )
    candidates = session.query(Account).join(cross_issue, cross_issue.c.account_id == Account.id).outerjoin(
        AccountEvidenceCheck, AccountEvidenceCheck.account_id == Account.id,
    ).filter(Account.platform.in_(PROFILE_PLATFORMS), Account.id.not_in(protected),
             (AccountEvidenceCheck.next_check_at.is_(None) | (AccountEvidenceCheck.next_check_at <= now))).order_by(
        AccountEvidenceCheck.next_check_at.is_not(None), cross_issue.c.issues.desc(), Account.id,
    ).yield_per(100)
    picked = []
    for account in candidates:
        if _eligible_account(account):
            picked.append(account)
            if len(picked) >= limit:
                break
    return picked


def store_account_evidence(session, account, records, targets, seen=None) -> int:
    from .collector import upsert_post

    if seen is None:
        seen = defaultdict(set)
    inserted = 0
    for record in records:
        if (str(record.get("name") or "").casefold() != account.handle.casefold()
                or record.get("platform") != account.platform):
            continue
        if not record.get("id") or session.get(Post, str(record["id"])) is not None:
            continue
        kind = str(record.get("type") or "").strip().lower()
        body = record.get("contentText") or ""
        if (kind not in (*ORIGINAL_TYPES, "reply", "comment") or not record.get("url")
                or not has_author_voice(body)):
            continue
        evidence = target_stance_evidence(body, targets)
        fresh = False
        for target, directions in evidence.items():
            fingerprint = tuple(sorted((d, evidence_fingerprint(q)) for d, q in directions.items()))
            if fingerprint not in seen[target]:
                seen[target].add(fingerprint)
                fresh = True
        if fresh:
            inserted += upsert_post(session, {**record, "name": account.handle, "_account_evidence": True},
                                    record_edges=False)
    return inserted


def _request_history_window(handle, platform, now, younger, older, search=None, size=90):
    from .collector import _ms, run_mi_retry

    try:
        response = run_mi_retry(
            "Latest Posts", username=handle, platforms=[platform], size=size, order="DESC",
            search=search, process_timeout=15,
            date_start=_ms(now - timedelta(days=older)), date_end=_ms(now - timedelta(days=younger)),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if response.get("status") == "Success":
        rows = response.get("data") or []
        return [dict(zip(rows[0], row)) for row in rows[1:]]
    message = str(response.get("message", ""))
    if "EMPTY_RESULT_SET" in message or "DATA_NOT_FOUND" in message:
        return []
    return None


def _fetch_history(handle, platform, now, topic_search):
    records = []
    failures = 0
    for younger, older in PROFILE_WINDOWS:
        search = topic_search if younger else None
        rows = _request_history_window(handle, platform, now, younger, older, search)
        if rows is None or (search and not rows):
            rows = _request_history_window(handle, platform, now, younger, older)
        if rows is not None:
            records.extend(rows)
            continue

        # Recover the readable part of a range when the provider times out on the full window.
        for start in range(younger, older, 7):
            end = min(start + 7, older)
            rows = _request_history_window(handle, platform, now, start, end, size=50)
            if rows is None:
                failures += 1
                logger.warning("History window failed for %s|%s (%s–%s days)", handle, platform, start, end)
            else:
                records.extend(rows)
    return records, failures


def refresh_account_evidence(session, *, account_ids=None, limit=16, budget_seconds=100) -> dict:
    """Sample account text outside the monitored issue, preserving issue attribution."""
    now = datetime.now(timezone.utc)
    targets = {camp.id: camp.content_keywords for camp in session.query(Camp)
               if camp.camp_type in ("patron", "party") and camp.content_keywords}
    stats = {"checked": 0, "inserted": 0, "failed_windows": 0}
    if not targets or limit <= 0:
        return stats
    primary_names = list(dict.fromkeys(aliases[0] for aliases in targets.values() if aliases[0]))
    topic_search = "(" + " OR ".join(json.dumps(name, ensure_ascii=False) for name in primary_names) + ")"

    if account_ids is None:
        cross_issue = _cross_issue_due(session, now, limit * 3 // 4) if limit > 1 else []
        active_issue = _participants_due(session, now, limit, targets)
        accounts = list({account.id: account for account in cross_issue + active_issue}.values())[:limit]
    else:
        accounts = [account for aid in dict.fromkeys(account_ids)
                    if (account := session.get(Account, aid)) and _eligible_account(account)]

    deadline = monotonic() + budget_seconds
    workers = 4
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for offset in range(0, len(accounts), workers):
            if monotonic() >= deadline:
                break
            batch = accounts[offset:offset + workers]
            pending = [pool.submit(_fetch_history, account.handle, account.platform, now, topic_search)
                       for account in batch]
            for account, future in zip(batch, pending):
                records, failures = future.result()
                inserted = store_account_evidence(session, account, records, targets)
                check = session.get(AccountEvidenceCheck, account.id)
                if check is None:
                    check = AccountEvidenceCheck(account_id=account.id)
                    session.add(check)
                check.next_check_at = now + timedelta(hours=2 if failures else 72)
                session.commit()
                session.info.clear()
                stats["checked"] += 1
                stats["inserted"] += inserted
                stats["failed_windows"] += failures
    logger.info("Account evidence refresh: %s", stats)
    return stats
