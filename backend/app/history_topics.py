"""Retrieve a specific catalog topic for previously unscoped posts."""
from collections import Counter
import ast
import math
import re

from sqlalchemy import or_

from .context_matcher import clean_post_text
from .models import Camp, Issue, IssueReference, Post

STOP = set("di ke dan atau dari pada untuk yang soal isu klaim dugaan tren pantauan cek fakta "
           "presiden pemerintah republik indonesia rakyat pak menteri kasus program kebijakan "
           "apa perkembangan terbaru menyeret tentang dengan dalam secara terhadap sebuah".split())


def tokens(text):
    return re.findall(r"[^\W_]+", clean_post_text(text).casefold())


def parse_query(query):
    # Only accept the catalog's quoted literals, parentheses and boolean operators.
    pattern = r'"[^"]+"|\bAND\b|\bOR\b|[()]'
    if re.sub(pattern, "", query, flags=re.I).strip():
        return None
    parts = re.findall(pattern, query, re.I)
    expression = " ".join(repr(" " + " ".join(tokens(t[1:-1])) + " ") if t.startswith('"')
                          else t.lower() for t in parts)
    try:
        return ast.parse(expression, mode="eval").body
    except SyntaxError:
        return None


def matched_terms(node, body):
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in body:
        return set(node.value.split())
    if isinstance(node, ast.BoolOp):
        parts = [matched_terms(part, body) for part in node.values]
        if isinstance(node.op, ast.Or) or all(parts):
            return set().union(*parts)
    return set()


class TopicIndex:
    def __init__(self, session):
        ignored = STOP.copy()
        for (aliases,) in session.query(Camp.content_keywords):
            for alias in aliases or ():
                ignored.update(tokens(alias))
        self.docs = []
        frequencies = Counter()
        for issue, ref in session.query(Issue, IssueReference).outerjoin(IssueReference):
            words = set(tokens(issue.name)) - ignored
            if len(words) < 2:
                continue
            self.docs.append((issue.id, words, parse_query(issue.query or ""), ref))
            frequencies.update(words)
        self.ignored = ignored
        self.weights = {w: 1 + math.log((1 + len(self.docs)) / (1 + n)) for w, n in frequencies.items()}

    def match(self, text, created):
        seq = tokens(text)
        body = " " + " ".join(seq) + " "
        terms = set(seq)
        results = []
        for iid, words, query, ref in self.docs:
            if ref and created and ((ref.event_start and created.date() < ref.event_start.date())
                                    or (ref.event_end and created.date() > ref.event_end.date())):
                continue
            hits = words & terms
            score = 0
            if len(hits) >= 3:
                score = sum(self.weights[w] for w in hits) / sum(self.weights[w] for w in words)
            query_hits = matched_terms(query, body) - self.ignored
            if len(query_hits) >= 2 and (query_hits & words or len(query_hits) >= 3):
                hits |= query_hits
                score = 1
            if score >= 0.75:
                results.append((score, iid, sorted(hits)))
        results.sort(reverse=True)
        if not results or (len(results) > 1 and results[0][0] - results[1][0] < 0.12):
            return None, None
        score, iid, hits = results[0]
        return iid, {"terms": hits, "score": round(score, 3)}


def refresh_history_topics(session):
    index = TopicIndex(session)
    scanned = linked = 0
    history = session.query(Post).filter(or_(Post.issue_id.is_(None), Post.history_topic.isnot(None)))
    for post in history.yield_per(300):
        scanned += 1
        iid, evidence = index.match(post.content_text or "", post.created_at)
        if post.issue_id != iid or post.history_topic != evidence:
            post.issue_id = iid
            post.history_topic = evidence
        linked += iid is not None
    session.flush()
    return {"scanned": scanned, "linked": linked}
