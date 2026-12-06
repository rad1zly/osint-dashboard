"""Discover circulating Indonesian politics and government topics across media and social data."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from itertools import combinations
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import httpx

from .models import Issue, IssueReference

AUTO_PREFIX = "[Pantauan] "
NEWS_QUERY = "(pemerintah OR DPR OR KPK OR presiden OR kebijakan OR kementerian OR pemilu) when:1d"
SOCIAL_QUERY = '"presiden" OR "pemerintah" OR "DPR" OR "KPK" OR "kebijakan" OR "menteri" OR "pemilu"'
NEWS_FEEDS = (
    ("https://news.google.com/rss/search", {"q": NEWS_QUERY, "hl": "id", "gl": "ID", "ceid": "ID:id"}),
    ("https://www.antaranews.com/rss/politik.xml", {}),
    ("https://news.detik.com/berita/rss", {}),
)
POLITICAL_RE = re.compile(
    r"\b(?:presiden|prabowo|gibran|jokowi|pemerintah|kementerian|menteri|kemen\w*|pemprov|pemkot|dpr|dprd|"
    r"kpk|kapolri|polri|tni|kebijakan|anggaran|apbn|pilkada|pemilu|subsidi|bansos|mbg|"
    r"partai|parlemen|undang-undang|ruu|pemda|ketahanan pangan|beras|bulog)\b", re.I,
)
DOMESTIC_RE = re.compile(
    r"\b(?:indonesia|ri|prabowo|gibran|jokowi|kpk|dpr|dprd|polri|tni|bssn|bpk|bps|bawaslu|"
    r"kpu|komdigi|kemen\w+|apbn|pemprov|pemkot|pemkab|aceh|papua|kendari|jakarta|"
    r"jabar|jateng|jatim|sumatra|sumatera|kalimantan|sulawesi|mbg|bulog|bsu)\b", re.I,
)
OFF_TOPIC_RE = re.compile(
    r"\b(?:sinopsis|skor|pertandingan|liga|ramalan|horoskop|sepak bola|"
    r"sinema|ramalan zodiak|libur sekolah)\b", re.I,
)
FACT_CHECK_RE = re.compile(r"^(?:cek\s*fakta\b|\[?(?:hoaks|salah|klarifikasi)\b)", re.I)
SOCIAL_ANCHOR = re.compile(
    r"(?:aceh|papua|kendari|subsidi|bansos|bsu|mbg|rumah|ketahananpangan|hakordia|"
    r"korupsi|perampasan|densus|pemilu|pilkada|tolak|benderabintang|ijazah)"
)
SOCIAL_GENERIC = {"fyp", "viral", "papua", "aceh", "kendari", "berita", "mbg", "bsu", "korupsi", "papuadamai"}
NEWS_STOPWORDS = set("""
yang dan dari di ke pada dengan oleh untuk dalam ini itu jadi akan saat setelah sebelum hingga atau
antara detik kompas berita terbaru nasional indonesia jakarta terkait soal sebut bilang ungkap
soroti minta sebutkan tanggapi soal kembali respons pastikan jelaskan alasan ingatkan dorong
pemerintah presiden prabowo kementerian menteri masyarakat warga pihak berbagai sejumlah resmi
berikut cara tips penting simak kata hal lebih tidak belum terus tengah terbaru bengkel
dpr dprd ri komisi rapat komisi pemerintah tetap pastikan berduka ajak aman langkah kerja sama
""".split())


def compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def valid_link(link: str) -> bool:
    return urlsplit(link).scheme in ("http", "https") and bool(urlsplit(link).hostname)



def publisher_domain(domain: str) -> str:
    labels = domain.casefold().split(".")
    size = 3 if ".".join(labels[-2:]) in {"co.id", "go.id", "or.id", "ac.id", "web.id"} else 2
    domain = ".".join(labels[-size:])
    return "antaranews.com" if domain == "antarafoto.com" else domain

def story_tokens(title: str) -> list[str]:
    words = re.findall(r"[a-z0-9]{3,24}", title.lower())
    return list(dict.fromkeys(w for w in words if w not in NEWS_STOPWORDS and not w.isdecimal()))[:12]


def read_news_feed(url: str, params: dict, since: datetime) -> list[dict]:
    try:
        response = httpx.get(url, params=params, timeout=9, follow_redirects=True)
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except (httpx.HTTPError, ET.ParseError):
        return []
    stories = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        if (not title or FACT_CHECK_RE.search(title) or not POLITICAL_RE.search(title)
                or not DOMESTIC_RE.search(title) or OFF_TOPIC_RE.search(title)):
            continue
        link = (item.findtext("link") or "").strip()
        if not valid_link(link):
            continue
        source = item.find("source")
        source_url = source.get("url", "") if source is not None else link
        outlet = publisher_domain(urlsplit(source_url).hostname or urlsplit(link).hostname or "")
        if source is not None and source.text:
            title = title.removesuffix(f" - {source.text.strip()}")
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc)
        except (ValueError, TypeError):
            continue
        if published >= since:
            stories.append({"title": title, "url": link, "outlet": outlet, "published": published})
    return stories


def social_hashtags() -> list[tuple[str, int]]:
    from .collector import run_mi_retry

    data = run_mi_retry("Top Hashtags", search=SOCIAL_QUERY, hours=12, size=50)
    if data.get("status") != "Success":
        return []
    result = {}
    for row in data.get("data", [])[1:]:
        if len(row) < 2:
            continue
        tag = str(row[0]).lower().lstrip("#")
        try:
            count = int(row[1])
        except (ValueError, TypeError):
            continue
        if re.fullmatch(r"[a-z0-9_]{3,50}", tag) and count >= 3:
            result[tag] = max(count, result.get(tag, 0))
    return sorted(result.items(), key=lambda pair: (-pair[1], pair[0]))


def news_candidates(stories: list[dict], tags: list[tuple[str, int]]) -> list[dict]:
    by_pair = defaultdict(dict)
    for story in stories:
        for pair in combinations(sorted(story_tokens(story["title"])), 2):
            by_pair[pair][story["url"]] = story

    candidates = []
    for pair, mentions in by_pair.items():
        outlets = sorted({story["outlet"] for story in mentions.values()})
        match = next(((tag, count) for tag, count in tags if all(w in compact(tag) for w in pair)), None)
        if len(outlets) < 2 and not match:
            continue
        headline = max(mentions.values(), key=lambda story: story["published"])
        # Use a third term when multiple publishers repeat it, to limit unrelated social posts.
        other = defaultdict(set)
        for story in mentions.values():
            for token in set(story_tokens(story["title"])) - set(pair):
                other[token].add(story["outlet"])
        shared = [term for term, sources in other.items() if len(sources) >= 2 and len(term) >= 4]
        extra = min(shared, key=lambda term: (-len(other[term]), -len(term), term)) if shared else None
        keywords = (*pair, extra) if extra else pair
        query = " AND ".join(f'"{term}"' for term in keywords)
        if match:
            query = f'({query}) OR "#{match[0]}"'
        candidates.append({
            "term": headline["title"], "url": headline["url"], "published": headline["published"],
            "query": query, "outlets": outlets, "social": match, "signature": frozenset(keywords),
            "articles": frozenset(mentions), "score": len(outlets) * 12 + min(len(mentions), 8) * 2
                    + (min(match[1], 60) if match else 0),
        })
    return sorted(candidates, key=lambda d: (-d["score"], -d["published"].timestamp(), d["term"]))


def discover_trends(limit: int) -> list[dict]:
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=4) as pool:
        feeds = [pool.submit(read_news_feed, url, params, now - timedelta(hours=36)) for url, params in NEWS_FEEDS]
        social = pool.submit(social_hashtags)
        stories = [story for feed in feeds for story in feed.result()]
        try:
            tags = social.result()
        except Exception:
            tags = []

    news = []
    for candidate in news_candidates(stories, tags):
        if any(candidate["articles"] & item["articles"]
               or len(candidate["signature"] & item["signature"]) >= 2
               or any(term in re.findall(r"\b[A-Z]{3,}\b", item["term"])
                      and term not in {"DPR", "KPK", "POLRI", "TNI", "APBN", "BPK"}
                      for term in re.findall(r"\b[A-Z]{3,}\b", candidate["term"]))
               for item in news):
            continue
        news.append(candidate)
        if len(news) == limit:
            break

    social_only = [{
        "term": f"#{tag}", "url": "", "published": now, "query": f'"#{tag}" OR "{tag}"',
        "outlets": [], "social": (tag, count), "signature": frozenset((tag,)),
    } for tag, count in tags if count >= 12 and tag not in SOCIAL_GENERIC and SOCIAL_ANCHOR.search(tag)
        and all(not entry["social"] or entry["social"][0] != tag for entry in news)]
    # Reserve one slot for a separately observed social signal when available.
    if social_only:
        return (news[:2] + social_only[:1] + news[2:] + social_only[1:])[:limit]
    return news[:limit]


def related_topic(item: dict, topic: Issue) -> bool:
    current = topic.query or ""
    tag = item["social"][0] if item["social"] else None
    if tag and (f'"#{tag}"' in current.lower() or f'"{tag}"' in current.lower()):
        return True
    previous = set(re.findall(r'"([\w]+)"', current.casefold()))
    return len(previous & item["signature"]) >= 2


def sync_trending_topics(session, max_auto_topics: int = 6) -> dict:
    discovered = discover_trends(max_auto_topics * 2)
    if not discovered:
        return {"source": "unavailable", "discovered_count": 0, "added": [], "reactivated": [], "retired": []}

    existing = session.query(Issue).all()
    by_name = {topic.name.casefold(): topic for topic in existing}
    references = {ref.issue_id: ref for ref in session.query(IssueReference)}
    by_url = {ref.source_url: topic for topic in existing if (ref := references.get(topic.id))
              and ref.kind == "trending" and ref.source_url}
    selected = set()
    added, reactivated, retired = [], [], []
    for item in discovered:
        if len(selected) >= max_auto_topics:
            break
        name = (AUTO_PREFIX + item["term"])[:120]
        topic = by_name.get(name.casefold()) or by_url.get(item["url"])
        if topic is None:
            topic = next((t for t in existing if t.active and (ref := references.get(t.id))
                          and ref.kind == "trending" and related_topic(item, t)), None)
        if topic is None:
            if any(t.query and t.query.casefold() == item["query"].casefold() and t.active
                   and not t.name.startswith(("[Tren] ", "[Cek Fakta] ")) for t in existing):
                continue
            topic = Issue(name=name, query=item["query"], stance_target="Pemerintah", active=1)
            session.add(topic)
            session.flush()
            by_name[name.casefold()] = topic
            existing.append(topic)
            added.append({"name": name, "query": item["query"]})
        elif not topic.active:
            topic.active = 1
            reactivated.append(topic.name)
        if topic.id in selected:
            continue
        selected.add(topic.id)
        ref = references.get(topic.id)
        if ref is None:
            ref = IssueReference(issue_id=topic.id, kind="trending", source_url=item["url"])
            session.add(ref)
            references[topic.id] = ref
        ref.source_url = item["url"] or ref.source_url
        ref.published_at = item["published"]
        media = f'{len(item["outlets"])} media online ({", ".join(item["outlets"][:3])})' if item["outlets"] else ""
        social = f'{item["social"][1]} kemunculan #{item["social"][0]} dalam pemantauan sosial 12 jam' if item["social"] else ""
        ref.note = " · ".join(line for line in (media, social) if line)

    for topic in existing:
        reference = references.get(topic.id)
        managed = topic.name.startswith(("[Tren] ", "[Cek Fakta] ")) or (reference and reference.kind == "trending")
        if managed and topic.active and topic.id not in selected:
            topic.active = 0
            retired.append(topic.name)
    session.commit()
    return {"source": "online_media_and_social", "discovered_count": len(discovered),
            "added": added, "reactivated": reactivated, "retired": retired, "active_auto_topics": len(selected)}
