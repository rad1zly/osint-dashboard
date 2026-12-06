"""Summarize explicit, repeated opinion in authored text."""
from collections import Counter, defaultdict

from sqlalchemy.orm import Session

from .bot_filter import is_non_political_bot
from .context_matcher import (
    MIN_DISTINCT_AFFILIATION_POSTS, evidence_fingerprint, has_author_voice, target_stances,
)
from .issue_participants import post_kind_expression
from .models import Camp, Post


def estimate_lean(session: Session, account_id: str, issue_id: int | None = None) -> dict | None:
    if is_non_political_bot(account_id):
        return None
    targets = {camp.id: camp.content_keywords or []
               for camp in session.query(Camp).filter(Camp.camp_type != "media")}
    posts = session.query(Post.content_text, Post.issue_id).filter(
        Post.account_id == account_id, Post.content_text.isnot(None),
        post_kind_expression().in_(("original", "reply")),
    )
    if issue_id is not None:
        posts = posts.filter(Post.issue_id == issue_id)
    signals = defaultdict(Counter)
    issues = defaultdict(set)
    seen = set()
    for text, post_issue_id in posts.order_by(Post.issue_id.is_(None), Post.id):
        if not has_author_voice(text):
            continue
        fingerprint = evidence_fingerprint(text)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        for target, directions in target_stances(text, targets).items():
            signals[target]["posts"] += 1
            for direction in directions:
                signals[target][direction] += 1
            if len(directions) > 1:
                signals[target]["mixed"] += 1
            elif post_issue_id is not None:
                issues[target, next(iter(directions))].add(post_issue_id)

    details = []
    for cid, counts in signals.items():
        support, attack = counts["membela"], counts["menyerang"]
        mixed = counts["mixed"]
        if max(support, attack) - mixed < MIN_DISTINCT_AFFILIATION_POSTS:
            continue
        direction = "membela" if support > attack else "menyerang"
        if issue_id is None and (support == attack or len(issues[cid, direction]) < 2):
            continue
        score = round((support - attack) / (support + attack), 2)
        details.append({"camp": cid, "support_hits": support, "attack_hits": attack,
                        "neutral_hits": 0, "mixed_posts": mixed, "posts": counts["posts"], "lean_score": score})
    if not details:
        return None
    details.sort(key=lambda row: (-abs(row["lean_score"]), -(row["support_hits"] + row["attack_hits"]), row["camp"]))
    best = details[0]
    score = best["lean_score"]
    return {
        "condong": best["camp"], "arah": "membela" if score > 0 else "menyerang" if score < 0 else "menyebut",
        "skor": score, "kekuatan": "sedang", "details": details,
        "basis": f"{best['posts']} unggahan atau balasan berbeda dengan sikap eksplisit.",
    }
