"""Local CPU RAG (Retrieval-Augmented Classification) — 0% GPU, 0 API Key.

Cara kerja:
1. Knowledge Base (KB): Membangun indeks vektor TF-IDF (unigram + bigram) untuk setiap
   kelompok/kubu dari:
   - Postingan asli akun jangkar (seed) & akun yang sudah dikonfirmasi manual oleh analis
     (makin banyak akun yang dikonfirmasi manual, KB otomatis makin cerdas)
   - Profil narasi terlaporan (account_profiles) dari akun jangkar
   - Label, konteks, dan leksikon resmi kubu (camps.json)
2. Filter Akun Media / Portal Berita: Mencegah portal berita masuk sebagai "pengikut tokoh".
3. Retrieval & Multi-Post Consistency Gate:
   - Membandingkan tiap postingan akun terhadap vektor KB semua kubu (Cosine Similarity).
   - Hanya menghitung post yang punya arah konteks jelas (membela / menyerang; post netral
     atau pertanyaan informasional diabaikan).
   - Wajib lolos konsistensi lintas postingan (minimal tiga unggahan pendukung yang berbeda dengan rasio
     dukungan bersih >=65%, bukan 1 post kebetulan).
   - Menyimpan potongan kutipan bukti terdekat (retrieved evidence), skor kemiripan,
     dan tingkat keyakinan ('high' = Indikasi Kuat, 'medium' = Kandidat Awal) ke DB.
"""
from collections import Counter, defaultdict
import json
import math
import os
from pathlib import Path
import re

from .bot_filter import is_non_political_bot
from .context_matcher import (
    MIN_DISTINCT_AFFILIATION_POSTS,
    evidence_fingerprint,
    has_author_voice,
    clean_post_text,
    extract_reply_targets,
    match_keywords_in_text,
    target_stance_evidence,
)
from .issue_participants import post_kind_expression
from .models import Account, AccountCamp, AccountProfile, Camp, Post, RetrievedSupport

WORD_RE = re.compile(r"[a-zA-Z0-9]{2,28}")

ID_STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan", "pada", "adalah",
    "tidak", "tak", "bukan", "juga", "sudah", "akan", "bisa", "ada", "atau", "kalau",
    "kalo", "karena", "karna", "tapi", "tetapi", "namun", "oleh", "sebagai", "dalam",
    "saat", "ketika", "lebih", "sangat", "hanya", "cuma", "masih", "belum", "harus",
    "mau", "ingin", "agar", "supaya", "jadi", "menjadi", "seperti", "bahwa", "bagi",
    "para", "semua", "setiap", "banyak", "sedikit", "lain", "nya", "kita", "kami",
    "mereka", "saya", "aku", "kamu", "anda", "dia", "beliau", "orang", "buat", "lagi",
    "terus", "aja", "saja", "kok", "sih", "nih", "deh", "dong", "kan", "loh", "iya",
    "gak", "ga", "nggak", "enggak", "tdk", "yg", "dg", "dgn", "utk", "dr", "jd", "jg",
    "krn", "tp", "sm", "sama", "apa", "siapa", "mana", "kenapa", "gimana", "bagaimana",
    "kapan", "berapa", "hari", "tahun", "bulan", "minggu", "waktu", "baru", "lama",
    "satu", "dua", "tiga", "the", "and", "for", "with", "that", "this", "from", "are",
    "rt", "via", "amp", "https", "http", "com", "co", "id",
}

NEWS_HANDLE_RE = re.compile(
    r"(?:detik|kompas|tribun|cnn|cnbc|liputan6|tempo|antara|kumparan|merdeka|viva|"
    r"okezone|sindonews|sindopodcast|republika|tvone|metrotv|inews|suaracom|suaradotcom|"
    r"tirto|katadata|bisnis|jpnn|jawapos|idntimes|inilahcom|pikiranrakyat|bbcindonesia|"
    r"rmol|tvri|metropolitan\.id|surya\.co\.id|wartakota|mediaindonesia|kontan|sinpo|"
    r"disway|geloraco|narasi|txtdrimedia|oneminutenews|bangkapos|radioelshinta|"
    r"news|berita|portal|redaksi|media|pers|tv$|officialnews)",
    re.I,
)
NEWS_STYLE_RE = re.compile(
    r"(?:dikutip\s+dari|dilansir\s+dari|baca\s+selengkapnya|breaking\s+news|"
    r"selengkapnya\s+di|laporan\s+wartawan|simak\s+berita|download\s+aplikasi\s+berita|"
    r"kompas\.com|detik\.com|tribunnews|suara\.com|antara\s*news)",
    re.I,
)


def is_news_media_account(handle: str | None, posts_texts: list[str] | None = None) -> bool:
    """Deteksi akun portal berita/agregator agar tidak salah diklaim sebagai pengikut tokoh."""
    h = (handle or "").lower().lstrip("@")
    if NEWS_HANDLE_RE.search(h):
        return True
    if posts_texts:
        news_hits = sum(1 for t in posts_texts[:15] if NEWS_STYLE_RE.search(t or ""))
        if len(posts_texts) >= 2 and (news_hits / min(len(posts_texts), 15)) >= 0.45:
            return True
    return False


def tokenize_ngrams(text: str | None) -> list[str]:
    """Ekstrak unigram + bigram bersih (tanpa URL, mention, dan stopwords)."""
    cleaned = clean_post_text(text)
    if not cleaned:
        return []
    no_mentions = re.sub(r"@\w+", " ", cleaned)
    raw_words = [w.lower() for w in WORD_RE.findall(no_mentions)]
    words = [w for w in raw_words if w not in ID_STOPWORDS and not w.isdigit()]
    if not words:
        return []
    bigrams = [f"{a}_{b}" for a, b in zip(words, words[1:]) if a != b]
    return words + bigrams


def _load_camp_contexts() -> dict[str, str]:
    p = Path(os.environ.get("CAMPS_CONFIG_FILE", os.path.expanduser("~/osint-dashboard/camps.json")))
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
        return {c["id"]: str(c.get("_context") or "") for c in data.get("camps", []) if c.get("id")}
    except Exception:
        return {}


def _l2_norm(vec: dict[str, float]) -> float:
    return math.sqrt(sum(v * v for v in vec.values())) or 1.0


def _cosine(vec_a: dict[str, float], norm_a: float, vec_b: dict[str, float], norm_b: float) -> float:
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    dot = sum(val * vec_b[k] for k, val in vec_a.items() if k in vec_b)
    return dot / (norm_a * norm_b)


class LocalRAGIndex:
    """Indeks vektor TF-IDF lokal berbasis CPU untuk seluruh kelompok/kubu."""

    def __init__(self, camps: list[Camp], kb_docs: dict[str, list[str]]):
        self.camps = camps
        self.camps_by_id = {c.id: c for c in camps}
        self.doc_counts = {cid: len(docs) for cid, docs in kb_docs.items()}

        # Hitung DF lintas kubu untuk pembobotan IDF
        camp_tfs: dict[str, Counter] = {}
        df: Counter = Counter()
        for cid, docs in kb_docs.items():
            tf: Counter = Counter()
            for d in docs:
                tf.update(tokenize_ngrams(d))
            camp_tfs[cid] = tf
            for term in tf:
                df[term] += 1

        n_camps = max(len(kb_docs), 1)
        self.idf: dict[str, float] = {
            term: math.log((n_camps + 1.0) / (cnt + 1.0)) + 1.0
            for term, cnt in df.items()
        }

        self.camp_vecs: dict[str, dict[str, float]] = {}
        self.camp_norms: dict[str, float] = {}
        for cid, tf in camp_tfs.items():
            if not tf:
                self.camp_vecs[cid] = {}
                self.camp_norms[cid] = 1.0
                continue
            vec = {term: (1.0 + math.log(cnt)) * self.idf.get(term, 1.0) for term, cnt in tf.items()}
            self.camp_vecs[cid] = vec
            self.camp_norms[cid] = _l2_norm(vec)

    def embed(self, text: str) -> tuple[dict[str, float], float]:
        tf = Counter(tokenize_ngrams(text))
        if not tf:
            return {}, 1.0
        vec = {
            term: (1.0 + math.log(cnt)) * self.idf[term]
            for term, cnt in tf.items()
            if term in self.idf
        }
        return vec, _l2_norm(vec)

    def retrieve_post_scores(
        self,
        text: str,
        is_reply: bool = False,
        handle_to_camp: dict[str, str] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        """Hitung skor kemiripan RAG (TF-IDF cosine + validasi keyword/reply) per kubu."""
        pvec, pnorm = self.embed(text)
        reply_targets = extract_reply_targets(text) if is_reply else []
        scored = []
        for cp in self.camps:
            cvec = self.camp_vecs.get(cp.id)
            if not cvec:
                continue
            sim = _cosine(pvec, pnorm, cvec, self.camp_norms[cp.id])
            kw_hits = match_keywords_in_text(text, cp.content_keywords or [])
            reply_hit = [f"@{t}" for t in reply_targets if handle_to_camp and handle_to_camp.get(t) == cp.id]

            # Gabungkan kemiripan narasi vektor (sim) + bukti eksplisit kata kunci / target reply
            combined = sim
            if kw_hits:
                combined = max(combined, 0.22) + min(0.28, 0.14 * len(kw_hits))
            if reply_hit:
                combined += 0.22

            if combined >= 0.16 and (kw_hits or reply_hit or sim >= 0.20):
                shared = sorted(
                    ((pvec[k] * cvec[k], k.replace("_", " ")) for k in pvec if k in cvec),
                    reverse=True,
                )
                top_terms = list(dict.fromkeys(kw_hits + reply_hit + [t for _, t in shared[:4]]))[:5]
                scored.append((cp.id, round(min(1.0, combined), 3), top_terms))
        scored.sort(key=lambda x: -x[1])
        return scored


def build_rag_index(session) -> tuple[LocalRAGIndex, dict[str, str]]:
    """Bangun Knowledge Base RAG dari akun seed/manual + profil + konfigurasi camps.json."""
    camps = session.query(Camp).order_by(Camp.hue_index).all()
    ctx_map = _load_camp_contexts()
    kb_docs: dict[str, list[str]] = {c.id: [] for c in camps}

    # 1. Dokumen deskripsi & leksikon resmi kubu (bobot awal)
    for cp in camps:
        kws = " ".join(cp.content_keywords or [])
        base_doc = f"{cp.label or ''} {kws} {kws} {ctx_map.get(cp.id, '')}".strip()
        if base_doc:
            kb_docs[cp.id].append(base_doc)

    # 2. Dokumen postingan asli & profil dari akun jangkar (seed + manual)
    anchors = session.query(AccountCamp).filter(AccountCamp.basis.in_(("manual", "seed"))).all()
    handle_to_camp: dict[str, str] = {}
    anchor_camps: dict[str, list[str]] = defaultdict(list)
    for ac in anchors:
        if ac.camp_id in kb_docs:
            anchor_camps[ac.account_id].append(ac.camp_id)
            h = ac.account_id.split("|", 1)[0].lower()
            handle_to_camp[h] = ac.camp_id

    if anchor_camps:
        anchor_ids = list(anchor_camps.keys())
        for aid, text in session.query(Post.account_id, Post.content_text).filter(
            Post.account_id.in_(anchor_ids),
            Post.content_text.isnot(None),
            Post.content_text != "",
        ).limit(2000).all():
            for cid in anchor_camps[aid]:
                kb_docs[cid].append(text)
        for prof in session.query(AccountProfile).filter(AccountProfile.account_id.in_(anchor_ids)).all():
            narasi = (prof.data or {}).get("karakter_narasi_afiliasi_dampak") or ""
            if narasi:
                for cid in anchor_camps[prof.account_id]:
                    kb_docs[cid].append(str(narasi))

    return LocalRAGIndex(camps, kb_docs), handle_to_camp


def run_rag_classification(
    session,
    protected_ids: set[str],
    min_support_posts: int = MIN_DISTINCT_AFFILIATION_POSTS,
) -> dict:
    """Jalankan klasifikasi RAG lokal atas seluruh akun belum berkubu di DB.

    Aturan ketat (anti false positive):
    - Abaikan bot/AI assistant (grok, meta.ai, dsb.).
    - Akun bergaya portal berita diarahkan ke kategori media (bukan pengikut tokoh).
    - Wajib minimal `min_support_posts` unggahan pendukung yang berbeda, bukti di dua isu
      terpantau, dan rasio dukungan >=65%.
    - Simpan kutipan bukti terdekat (retrieved evidence) + tier ('high'/'medium') di AccountCamp.
    """
    min_support_posts = max(min_support_posts, MIN_DISTINCT_AFFILIATION_POSTS)
    rag_index, handle_to_camp = build_rag_index(session)
    session.query(RetrievedSupport).delete(synchronize_session=False)
    if not rag_index.camps:
        return {"assigned": 0, "kb_docs_total": 0}

    # Stream post terurut per account_id (O(1) RAM — hanya menahan 1 akun di memori sekaligus)
    has_media_camp = "media_utama" in rag_index.camps_by_id
    political_targets = {
        camp.id: camp.content_keywords or [] for camp in rag_index.camps if camp.camp_type != "media"
    }
    assigned_high = 0
    assigned_medium = 0
    skipped_single_post = 0
    skipped_media = 0

    def _process_account(aid: str, plist: list[tuple]) -> None:
        nonlocal assigned_high, assigned_medium, skipped_single_post, skipped_media
        handle = aid.split("|", 1)[0]
        if is_news_media_account(handle, [p[0] for p in plist]):
            if has_media_camp and len(plist) >= 2:
                session.add(AccountCamp(
                    account_id=aid,
                    camp_id="media_utama",
                    score=0.78,
                    basis="computed",
                    evidence=[{
                        "type": "rag_retrieval",
                        "tier": "high",
                        "method": "media_pattern",
                        "supporting_posts": len(plist),
                        "distinct_days": len({p[2].date() for p in plist if p[2]}),
                        "avg_similarity": 0.78,
                        "matched_terms": ["pola media / portal berita"],
                        "quotes": [{"text": (plist[0][0] or "")[:150], "sim": 0.78}],
                    }],
                ))
                assigned_high += 1
            else:
                skipped_media += 1
            return

        sup_posts: dict[str, list[dict]] = defaultdict(list)
        att_posts: dict[str, int] = defaultdict(int)
        mixed_posts: dict[str, int] = defaultdict(int)
        sup_days: dict[str, set] = defaultdict(set)
        sup_terms: dict[str, Counter] = defaultdict(Counter)
        seen_support: dict[str, set[str]] = defaultdict(set)

        seen = set()
        for text, ptype, created_at, kind, url, issue_id, topic_match in plist:
            if kind not in ("original", "reply") or not has_author_voice(text):
                continue
            fingerprint = evidence_fingerprint(text)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            signals = target_stance_evidence(text, political_targets)
            if not signals:
                continue
            is_reply = (ptype or "").lower() in ("reply", "comment")
            retrieval = rag_index.retrieve_post_scores(
                re.sub(r"@(?=\w)", "", text), is_reply=is_reply, handle_to_camp=handle_to_camp,
            )
            evidence = {cid: (sim, terms) for cid, sim, terms in retrieval}
            for cid, directions in signals.items():
                if len(directions) > 1:
                    mixed_posts[cid] += 1
                elif "menyerang" in directions:
                    att_posts[cid] += 1
                elif cid in evidence:
                    quote = directions["membela"]
                    signature = evidence_fingerprint(re.sub(r"\bdi\s+hati\b", "dihati", quote, flags=re.I))
                    signature = re.sub(r"\b(?:presiden|bapak|pak)\s+", "", signature)
                    for alias in sorted(political_targets[cid], key=len, reverse=True):
                        term = evidence_fingerprint(alias)
                        if term:
                            signature = re.sub(r"\b" + re.escape(term) + r"\b", "<target>", signature)
                    if signature in seen_support[cid]:
                        continue
                    seen_support[cid].add(signature)
                    sim, terms = evidence[cid]
                    scoped_id = issue_id
                    if topic_match and not set(topic_match["terms"]).intersection(evidence_fingerprint(quote).split()):
                        scoped_id = None
                    sup_posts[cid].append({
                        "text": quote[:240] + ("…" if len(quote) > 240 else ""),
                        "url": url,
                        "date": created_at.isoformat() if created_at else None,
                        "issue_id": scoped_id,
                        "topic_terms": topic_match["terms"] if topic_match and scoped_id else [],
                        "sim": sim,
                    })
                    if created_at:
                        sup_days[cid].add(created_at.date())
                    sup_terms[cid].update(terms)

        if not sup_posts:
            return

        for cid, posts in sup_posts.items():
            if len(posts) >= 2:
                session.add(RetrievedSupport(account_id=aid, camp_id=cid, evidence={
                    "support": len(posts), "criticism": att_posts[cid], "mixed": mixed_posts[cid],
                    "issues": len({p["issue_id"] for p in posts if p["issue_id"] is not None}),
                    "quotes": sorted(posts, key=lambda p: -p["sim"])[:5],
                }))

        if max(map(len, sup_posts.values())) < min_support_posts:
            skipped_single_post += 1
            return

        candidates = []
        for cid, posts in sup_posts.items():
            support = len(posts)
            issue_count = len({post["issue_id"] for post in posts if post["issue_id"] is not None})
            if support < min_support_posts or issue_count < 2:
                continue
            attack = att_posts.get(cid, 0)
            mixed = mixed_posts.get(cid, 0)
            # Mixed posts add half weight to each side of the ratio.
            ratio = (support + 0.5 * mixed) / (support + attack + mixed)
            if ratio >= 0.65:
                candidates.append((cid, support - attack, sum(post["sim"] for post in posts), ratio, issue_count))
        if not candidates:
            return

        best_cid, _, _, ratio, issue_count = max(candidates, key=lambda candidate: candidate[1:3])
        s_list = sup_posts[best_cid]
        s_cnt = len(s_list)
        a_cnt = att_posts.get(best_cid, 0)
        avg_sim = sum(x["sim"] for x in s_list) / s_cnt
        n_days = len(sup_days[best_cid]) or 1
        score = round(min(0.96, 0.42 + min(0.26, avg_sim * 0.65) + min(0.18, s_cnt * 0.045) + 0.10 * ratio), 2)
        tier = "high" if (s_cnt >= 3 or (s_cnt >= 2 and n_days >= 2 and avg_sim >= 0.30)) else "medium"
        top_quotes = sorted(s_list, key=lambda x: -x["sim"])[:3]
        top_terms = [t for t, _ in sup_terms[best_cid].most_common(6)]

        session.add(AccountCamp(
            account_id=aid,
            camp_id=best_cid,
            score=score,
            basis="computed",
            evidence=[{
                "type": "rag_retrieval",
                "tier": tier,
                "method": "local_tfidf_rag",
                "supporting_posts": s_cnt,
                "supporting_issues": issue_count,
                "attacking_posts": a_cnt,
                "mixed_posts": mixed_posts.get(best_cid, 0),
                "support_ratio": round(ratio, 3),
                "distinct_days": n_days,
                "avg_similarity": round(avg_sim, 2),
                "matched_terms": top_terms,
                "quotes": top_quotes,
            }],
        ))
        if tier == "high":
            assigned_high += 1
        else:
            assigned_medium += 1

    cur_aid: str | None = None
    cur_posts: list[tuple] = []
    for aid, text, ptype, created_at, kind, url, issue_id, topic_match in session.query(
        Post.account_id, Post.content_text, Post.post_type, Post.created_at, post_kind_expression(), Post.url, Post.issue_id, Post.history_topic,
    ).filter(
        Post.content_text.isnot(None), Post.content_text != ""
    ).order_by(Post.account_id, Post.issue_id.is_(None), Post.id).yield_per(1000):
        if not aid or aid in protected_ids or is_non_political_bot(aid):
            continue
        if aid != cur_aid:
            if cur_aid and cur_posts:
                _process_account(cur_aid, cur_posts)
            cur_aid = aid
            cur_posts = [(text, ptype, created_at, kind, url, issue_id, topic_match)]
        else:
            cur_posts.append((text, ptype, created_at, kind, url, issue_id, topic_match))
    if cur_aid and cur_posts:
        _process_account(cur_aid, cur_posts)

    import gc
    gc.collect()

    return {
        "assigned": assigned_high + assigned_medium,
        "assigned_high": assigned_high,
        "assigned_medium": assigned_medium,
        "skipped_single_post": skipped_single_post,
        "skipped_media": skipped_media,
        "kb_docs_total": sum(rag_index.doc_counts.values()),
    }
