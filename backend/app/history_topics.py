"""Retrieve a specific catalog topic for previously unscoped posts."""
from collections import Counter, defaultdict
import ast
import math
import re

from sqlalchemy import or_

from .context_matcher import clean_post_text
from .issue_participants import post_kind_expression
from .models import Camp, Issue, IssueReference, Post

STOP = set("di ke dan atau dari pada untuk yang soal isu klaim dugaan tren pantauan cek fakta "
           "presiden pemerintah republik indonesia rakyat pak menteri kasus program kebijakan "
           "riwayat apa perkembangan terbaru menyeret tentang dengan dalam secara terhadap sebuah".split())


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
        self.catalog_phrases = set()
        frequencies = Counter()
        for issue, ref in session.query(Issue, IssueReference).outerjoin(IssueReference):
            words = set(tokens(issue.name)) - ignored
            if len(words) < 2:
                continue
            if not issue.name.startswith(DISCOVERY_PREFIX):
                self.catalog_phrases.update(
                    " " + " ".join(tokens(phrase)) + " "
                    for phrase in [issue.name, *re.findall(r'"([^"]+)"', issue.query or "")]
                )
            self.docs.append((issue.id, words, parse_query(issue.query or ""), ref, issue.name.startswith(DISCOVERY_PREFIX)))
            frequencies.update(words)
        self.ignored = ignored
        self.weights = {w: 1 + math.log((1 + len(self.docs)) / (1 + n)) for w, n in frequencies.items()}

    def match(self, text, created):
        seq = tokens(text)
        body = " " + " ".join(seq) + " "
        terms = set(seq)
        results = []
        for iid, words, query, ref, discovery in self.docs:
            if ref and created and ((ref.event_start and created.date() < ref.event_start.date())
                                    or (ref.event_end and created.date() > ref.event_end.date())):
                continue
            hits = words & terms
            score = 0
            if len(hits) >= 3 and not discovery:
                score = sum(self.weights[w] for w in hits) / sum(self.weights[w] for w in words)
            query_hits = matched_terms(query, body) - self.ignored
            if len(query_hits) >= 2 and (query_hits & words or len(query_hits) >= 3):
                hits |= query_hits
                score = 1
            if score >= 0.75:
                results.append((not discovery, score, iid, sorted(hits)))
        results.sort(reverse=True)
        if not results or (len(results) > 1 and results[0][0] == results[1][0] and results[0][1] - results[1][1] < 0.12):
            return None, None
        _, score, iid, hits = results[0]
        return iid, {"terms": hits, "score": round(score, 3)}


DISCOVERY_PREFIX = "[Riwayat] "
DISCOVERY_STOP = set("saya aku kami kita mereka dia ini itu ada bisa lebih telah harus sudah akan masih "
                     "lagi juga saja kalau bukan tidak belum tapi sama rakyat tahun hari luar negeri "
                     "terima kasih link selengkapnya simak follow fyp viral sorotan semoga "
                     "kanal youtube tiktok obor reborn acara kegiatan anggota salah satu jangan sampai "
                     "masa depan ruang publik debat waspada prof para bareng tanggal hadiri desak batal".split())
CIVIC_TERMS = set("anggaran subsidi pajak ekspor impor korupsi koruptor oligarki konstitusi "
                  "pemilu pilpres pemakzulan makzul pengunduran regulasi undang ruu dpr kpk "
                  "komdigi pemblokiran polri kapolri tni densus penyadapan demo mbg "
                  "danantara bumn aset kedelai tambang lahan kebakaran gambut siber hak "
                  "tarif energi lingkungan kesehatan buruh pertahanan pangan".split())


def discover_history_topics(session, index, unmatched, limit=20):
    occurrences = defaultdict(list)
    ignored = index.ignored | DISCOVERY_STOP
    for aid, text in unmatched:
        cleaned = re.sub(r"[@#]\w+", " ", clean_post_text(text))
        words = set(tokens(cleaned)) - ignored
        phrases = set()
        for line in re.split(r"[.!?;:,\n]", cleaned):
            seq = tokens(line)
            for size in (2, 3, 4):
                for offset in range(len(seq) - size + 1):
                    phrase = tuple(seq[offset:offset + size])
                    if (phrase[0] not in ignored and phrase[-1] not in ignored
                            and len(set(phrase) - ignored) >= 2
                            and CIVIC_TERMS.intersection(phrase)
                            and all(len(w) >= 2 and not w.isdecimal() for w in phrase)):
                        phrases.add(phrase)
        for phrase in phrases:
            occurrences[phrase].append((aid, words))

    ranked = []
    for phrase, posts in occurrences.items():
        minimum = 4 if len(phrase) == 2 else 3
        if len(posts) < minimum or len({aid for aid, _ in posts}) < 2:
            continue
        independent = []
        for aid, terms in posts:
            if not any(len(terms & seen) >= 0.8 * len(terms | seen) for _, seen in independent):
                independent.append((aid, terms))
        accounts = {aid for aid, _ in independent}
        if len(independent) >= minimum and len(accounts) >= 2:
            ranked.append((len(independent), len(accounts), phrase))

    existing = {name.casefold() for (name,) in session.query(Issue.name)}
    selected = []
    created = []
    for _, _, phrase in sorted(ranked, key=lambda item: (-item[0], -item[1], -len(item[2]), item[2])):
        title = " ".join(phrase)
        if any(f" {title} " in known for known in index.catalog_phrases):
            continue
        title_terms = set(phrase)
        if any(len(title_terms & other) >= 2 and
               len(title_terms & other) / min(len(title_terms), len(other)) >= 0.67
               for other in selected):
            continue
        name = DISCOVERY_PREFIX + title[0].upper() + title[1:]
        if name.casefold() in existing:
            continue
        issue = Issue(name=name, query=f'"{title}"', active=0, category="political")
        session.add(issue)
        created.append(issue)
        selected.append(title_terms)
        if len(selected) == limit:
            break
    return created


def refresh_history_topics(session):
    index = TopicIndex(session)
    candidates = session.query(Post.account_id, Post.content_text, Post.created_at).filter(
        Post.issue_id.is_(None), post_kind_expression().in_(("original", "reply")),
        Post.content_text.isnot(None),
    ).order_by(Post.id)
    unmatched = [(aid, body) for aid, body, created in candidates
                 if aid and body and index.match(body, created)[0] is None]
    discovered = discover_history_topics(session, index, unmatched) if unmatched else []
    if discovered:
        session.flush()
        index = TopicIndex(session)
        matches = defaultdict(set)
        for aid, body in unmatched:
            issue_id, _ = index.match(body, None)
            if issue_id is not None:
                matches[issue_id].add(aid)
        kept = [issue for issue in discovered if len(matches[issue.id]) >= 2]
        for issue in discovered:
            if issue not in kept:
                session.delete(issue)
        if len(kept) != len(discovered):
            session.flush()
            index = TopicIndex(session)
        discovered = kept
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
    return {"scanned": scanned, "linked": linked, "discovered": len(discovered)}
