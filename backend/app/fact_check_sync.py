"""Register fresh public fact-check topics from MAFINDO's published feed."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import logging
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import httpx

from .models import Issue, IssueReference

FEED_URL = "https://turnbackhoax.id/feed"
LOCAL_TZ = timezone(timedelta(hours=7))
ARTICLE_DATE = re.compile(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})"')
FOREIGN_LOCATION = re.compile(r"\b(?:saudi arabia|riyadh|ukraina|rusia|amerika serikat|venezuela)\b", re.I)
INDONESIAN_CONTEXT = re.compile(
    r"\b(?:indonesia|prabowo|gibran|jokowi|papua|aceh|jakarta|kapolri|kpk|dpr|mbg|rupiah|sugiono)\b",
    re.I,
)
VERDICT = re.compile(r"^\[(?:salah|menyesatkan|keliru|hoaks)\]\s*", re.I)
NOISE_WORDS = {
    "yang", "pada", "dalam", "untuk", "dari", "dengan", "atau", "dan", "oleh",
    "video", "foto", "beredar", "klaim", "viral", "terbaru", "akun", "baru",
    "soal", "tentang", "ini", "itu", "akan", "bisa", "hingga", "orang",
    "cek", "fakta", "jika", "tidak", "mau", "karena", "untuk", "jadi",
}


def title_terms(title: str) -> list[str]:
    words = re.findall(r"[\w]+", title.casefold())
    return list(dict.fromkeys(w for w in words if len(w) >= 3 and w not in NOISE_WORDS))


def feed_entries(content: bytes) -> list[dict]:
    entries = []
    urls = set()
    for item in ET.fromstring(content).findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        verdict = VERDICT.match(title)
        if not verdict:
            continue
        subject = title[verdict.end():].strip()
        link = (item.findtext("link") or "").strip()
        parsed = urlsplit(link)
        if parsed.scheme != "https" or parsed.hostname not in ("turnbackhoax.id", "www.turnbackhoax.id"):
            continue
        if link in urls or (FOREIGN_LOCATION.search(subject) and not INDONESIAN_CONTEXT.search(subject)):
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc)
        except (ValueError, TypeError):
            published = None
        terms = title_terms(subject)
        if len(terms) < 3:
            continue
        terms.sort(key=lambda word: (not INDONESIAN_CONTEXT.fullmatch(word), -len(word)))
        context = " OR ".join(f'"{word}"' for word in terms[2:4])
        query = f'"{terms[0]}" AND "{terms[1]}" AND ({context})'
        entries.append({"name": f"[Cek Fakta] {subject}"[:120], "query": query,
                        "source_url": link, "published_at": published,
                        "verdict": verdict[0].strip().strip("[]").lower()})
        urls.add(link)
    return entries


def article_date(url: str) -> datetime | None:
    try:
        res = httpx.get(url, follow_redirects=False, timeout=6)
        res.raise_for_status()
        match = ARTICLE_DATE.search(res.text)
        return datetime.fromisoformat(match[1]).replace(tzinfo=LOCAL_TZ) if match else None
    except (httpx.HTTPError, ValueError):
        return None


def sync_fact_checks(session, limit: int = 3) -> int:
    try:
        res = httpx.get(FEED_URL, follow_redirects=True, timeout=12)
        res.raise_for_status()
        entries = feed_entries(res.content)
    except (httpx.HTTPError, ValueError, ET.ParseError) as err:
        logging.getLogger(__name__).warning("Sumber cek fakta gagal: %s", type(err).__name__)
        return 0

    saved = {ref.source_url: (issue, ref) for issue, ref in session.query(Issue, IssueReference)
             .join(IssueReference, IssueReference.issue_id == Issue.id)}
    names = {issue.name: issue for issue in session.query(Issue)}
    archive_names = [set(title_terms(issue.name)) for issue, ref in saved.values() if ref.kind == "archive"]
    selected = set()
    since = datetime.now(timezone.utc) - timedelta(days=3)
    added = 0
    date_lookup_failed = False
    for entry in entries[:8]:
        if len(selected) >= limit:
            break
        url = entry["source_url"]
        note = (f"MAFINDO menilai klaim ini {entry['verdict']}. "
                "Topik memuat klaim, bantahan, dan tanggapan terkait.")
        if url in saved:
            topic, reference = saved[url]
            if (reference.kind == "fact_check" and reference.published_at is not None
                    and reference.published_at.replace(tzinfo=timezone.utc) >= since):
                reference.note = note
                selected.add(topic.id)
            continue
        subject = set(title_terms(entry["name"].removeprefix("[Cek Fakta] ")))
        if any(len(subject & name) >= 4 and len(subject & name) / len(subject) >= 0.6 for name in archive_names):
            continue
        if entry["name"] in names:
            continue
        published = entry["published_at"] or article_date(url)
        if published is None:
            date_lookup_failed = True
            continue
        if published < since:
            continue
        topic = Issue(name=entry["name"], query=entry["query"], active=1)
        session.add(topic)
        session.flush()
        session.add(IssueReference(
            issue_id=topic.id, kind="fact_check", source_url=url, published_at=published.astimezone(timezone.utc),
            note=note,
        ))
        names[topic.name] = topic
        selected.add(topic.id)
        added += 1

    for topic, reference in saved.values():
        if reference.kind == "fact_check":
            expired = reference.published_at is None or reference.published_at.replace(tzinfo=timezone.utc) < since
            if not date_lookup_failed or expired or topic.id in selected:
                topic.active = int(topic.id in selected)
    session.commit()
    return added
