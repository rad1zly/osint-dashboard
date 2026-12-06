"""Issue participation and sentiment derived from posts by each recorded author."""
from sqlalchemy import case, func

from .bot_filter import is_non_political_bot
from .models import Account, AccountCamp, Issue, Post

SENTIMENTS = ("negative", "positive", "neutral")
UNASSIGNED = "__unassigned__"


def author_sentiment_rows(session, issue_id: int | None = None):
    sentiment = func.lower(func.trim(Post.sentiment))
    scores = [
        func.sum(case((sentiment == tone, 1), else_=0)).label(tone)
        for tone in SENTIMENTS
    ]
    rows = session.query(
        Post.issue_id, Post.account_id, func.count().label("posts"),
        func.coalesce(func.sum(Post.engagement), 0).label("engagement"), *scores,
    ).filter(Post.issue_id.isnot(None), Post.account_id.isnot(None))
    if issue_id is not None:
        rows = rows.filter(Post.issue_id == issue_id)
    return rows.group_by(Post.issue_id, Post.account_id)


def issue_actor_page(
    session, issue: Issue, camp: str, tone: str | None, limit: int, offset: int,
) -> dict:
    authors = author_sentiment_rows(session, issue.id).subquery()
    priorities = case({"manual": 0, "seed": 1, "computed": 2}, value=AccountCamp.basis, else_=3)
    assignments = session.query(
        AccountCamp.account_id, AccountCamp.camp_id,
        func.row_number().over(
            partition_by=AccountCamp.account_id,
            order_by=(priorities, func.coalesce(AccountCamp.score, 0).desc(), AccountCamp.camp_id),
        ).label("position"),
    ).join(authors, authors.c.account_id == AccountCamp.account_id).subquery()
    rows = session.query(authors, Account.handle, Account.display_name, Account.platform, assignments.c.camp_id) \
        .outerjoin(Account, Account.id == authors.c.account_id) \
        .outerjoin(assignments, (assignments.c.account_id == authors.c.account_id) & (assignments.c.position == 1))
    if camp == UNASSIGNED:
        rows = rows.filter(assignments.c.camp_id.is_(None))
    elif camp != "all":
        rows = rows.filter(assignments.c.camp_id == camp)
    if tone:
        rows = rows.filter(authors.c[tone] > 0).order_by(authors.c[tone].desc())
    page = rows.order_by(authors.c.engagement.desc(), authors.c.posts.desc(), authors.c.account_id) \
        .offset(offset).limit(limit + 1).all()
    actors = []
    for row in page[:limit]:
        label = next((name for name in (row.handle, row.display_name) if name and any(c.isalpha() for c in name)), None)
        actors.append({
            "id": row.account_id, "label": label, "platform": row.platform,
            "camp": row.camp_id, "automated": is_non_political_bot(row.account_id),
            "posts": row.posts, "engagement": row.engagement,
            **{tone: getattr(row, tone) for tone in SENTIMENTS},
        })
    return {"issue": issue.name, "accounts": actors, "has_next": len(page) > limit, "offset": offset, "limit": limit}
