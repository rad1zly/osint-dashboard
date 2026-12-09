"""Context-aware keyword & reply-context matcher untuk OSINT ruang siber Indonesia.

Aturan utama:
1. Strict word-boundary matching (TIDAK pernah cocok substring: 'lapangan' != 'PAN',
   'korupsi' != 'PSI', 'depan' != 'PAN').
2. Akronim pendek (<=3 huruf seperti PAN, PKS, PKB, PSI, ICW, LBH, AHY, KPK) wajib
   cocok sebagai HURUF KAPITAL penuh ATAU disertai kata konteks politik/partai.
3. URL dibuang sebelum pencocokan agar string acak di link tidak memicu false positive.
4. Analisis arah konteks (membela / menyerang / menyebut):
   - Post netral/berita/pertanyaan tanpa kata dukungan diklasifikasikan 'menyebut'
     (bukan otomatis 'membela').
   - Post reply/comment membaca konteks target '@handle' yang dibalas.
"""
import re

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
LEADING_MENTION_RE = re.compile(r"^(?:@\w+\s*)+")
MENTION_RE = re.compile(r"@(\w{2,40})")

# Konteks politik yang memvalidasi akronim pendek huruf kecil (mis. "partai pan", "fraksi pks")
POLITICAL_CONTEXT_RE = re.compile(
    r"\b(?:partai|fraksi|kader|ketum|dpp|dpw|dpc|koalisi|oposisi|dpr|mpr|pilkada|pilpres|"
    r"pemilu|menteri|kabinet|presiden|wapres|politik|politisi|parlemen|komisi|pengurus|dewan)\b",
    re.I,
)

# Sinyal dukungan eksplisit dalam bahasa Indonesia
SUPPORT_CUES_RE = re.compile(
    r"\b(?:dukung|mendukung|didukung|dukungan|salut|mantap|hebat|keren|solid|setia|"
    r"bela|membela|sukses|terbaik|maju\s+terus|apresiasi|mengapresiasi|bangga|sehat\s+selalu|"
    r"hidup|juara|tepat|setuju|bravo|semangat|lanjutkan|kawal|mengawal|gaspol|menyala|"
    r"alhamdulillah|terima\s+kasih|respect|respek|keren\s+banget|top\s+markotop|pro)\b",
    re.I,
)

# Sinyal kritik / serangan eksplisit dalam bahasa Indonesia
ATTACK_CUES_RE = re.compile(
    r"\b(?:gagal|bobrok|korup|korupsi|koruptor|bohong|pembohong|tipu|penipu|makzul|makzulkan|"
    r"mundur|copot|pecat|tolak|menolak|kritik|mengkritik|parah|ngaco|hancur|rezim|zalim|"
    r"buzzer|antek|penjarakan|tangkap|boikot|omong\s+kosong|pencitraan|sadap|penyadapan|"
    r"kacau|curang|kecurangan|dinasti|nepotisme|oligarki|bodoh|tolol|penghianat|pengkhianat|"
    r"memalukan|malu|kecewa|mengecewakan|bohongi|menindas|represif|anti)\b",
    re.I,
)

# Cache regex per keyword
_KW_RE_CACHE: dict[tuple[str, bool], re.Pattern] = {}


def _kw_pattern(kw: str, case_sensitive: bool = False) -> re.Pattern:
    key = (kw, case_sensitive)
    pat = _KW_RE_CACHE.get(key)
    if pat is None:
        # Ganti spasi dengan \s+ agar frasa multi-kata fleksibel terhadap spasi ganda/newline
        escaped = r"\s+".join(re.escape(word) for word in kw.split())
        flags = 0 if case_sensitive else re.I
        pat = re.compile(rf"(?<![\w]){escaped}(?![\w])", flags)
        _KW_RE_CACHE[key] = pat
    return pat


def clean_post_text(text: str | None) -> str:
    if not text:
        return ""
    return URL_RE.sub(" ", text).strip()


def extract_reply_targets(text: str | None) -> list[str]:
    """Ambil daftar @handle di awal post (konteks reply)."""
    if not text:
        return []
    m = LEADING_MENTION_RE.match(text.strip())
    if not m:
        return []
    return [h.lower() for h in MENTION_RE.findall(m.group(0))]


def match_keywords_in_text(text: str, keywords: list[str], include_mentions: bool = False) -> list[str]:
    """Cocokkan daftar keyword dengan batas kata ketat + proteksi akronim pendek."""
    cleaned = clean_post_text(text)
    if not cleaned or not keywords:
        return []
    # Buang @handle agar nama akun di mention tidak salah cocok sebagai kata biasa
    body_no_mentions = cleaned if include_mentions else MENTION_RE.sub(" ", cleaned)
    has_pol_ctx = bool(POLITICAL_CONTEXT_RE.search(body_no_mentions))

    matched = []
    for kw in keywords:
        k = (kw or "").strip()
        if len(k) < 2:
            continue
        is_short_acronym = (" " not in k) and (len(k) <= 3) and k.isupper()
        if is_short_acronym:
            # Akronim pendek (PAN, PKS, PKB, PSI, ICW, LBH, AHY, KPK):
            # cocok hanya jika ditulis KAPITAL penuh ("PAN") ATAU ada konteks politik ("partai pan")
            if _kw_pattern(k, case_sensitive=True).search(body_no_mentions):
                matched.append(k)
            elif has_pol_ctx and _kw_pattern(k, case_sensitive=False).search(body_no_mentions):
                matched.append(k)
        else:
            if _kw_pattern(k, case_sensitive=False).search(body_no_mentions):
                matched.append(k)
    return matched


_QUOTED_TEXT_RE = re.compile(r'“[^”]*”|"[^"]*"')
_NEGATED_CUE_RE = re.compile(r"\b(?:tidak|tak|bukan|belum|jangan)(?:\s+\w+){0,2}\s*$", re.I)


def explicit_direction_cues(text: str, keywords: list[str]) -> str:
    """Count unambiguous wording cues outside quoted passages."""
    body = _QUOTED_TEXT_RE.sub(" ", text)
    if not match_keywords_in_text(body, keywords):
        return "mention"
    signals = {
        label for label, pattern in (("criticism", ATTACK_CUES_RE), ("support", SUPPORT_CUES_RE))
        if any(not _NEGATED_CUE_RE.search(body[:hit.start()]) for hit in pattern.finditer(body))
    }
    return signals.pop() if len(signals) == 1 else "mention"



MIN_DISTINCT_AFFILIATION_POSTS = 3

_RESHARE_OR_NEWS_PREFIX = re.compile(
    r"^\s*(?:rt\s+@|live\s*:|breaking\s+news|siaran\s+langsung|rilis\s+pers)", re.I,
)
_REPORTED_HEADLINE = re.compile(
    r"^\s*(?:warga|narasumber|istana|juru bicara|jubir|polri|relawan|tim relawan|"
    r"ketua relawan|pengamat|menteri|peserta|prabowo|gibran|jokowi|anies|ganjar|dasco)\s*:\s*", re.I,
)
_ARTICLE_BYLINE = re.compile(r"^\s*(?:Oleh|Penulis)\s*:?\s+[A-Z][\w.'-]+(?:[ \t]+[A-Z][\w.'-]+){1,5}[ \t]*$", re.M)
_ATTRIBUTED_SPEECH = re.compile(
    r"\b(?:dikutip dari|dilansir dari|baca selengkapnya|ujar(?:nya)?|kata\s+(?:dia|pengunggah|narasumber)|"
    r"menurut(?!\s+(?:saya|aku|kami|gue|gua|gw|awak)\b)|berkata|bilang|dibilang|menerangkan|"
    r"(?:dengar|mendengar|baca|membaca)\s+bahwa)\b", re.I,
)
_INSTITUTIONAL_HEADLINE = re.compile(
    r",\s*(?:menteri|menko|mendagri|menhan|mensos|presiden|wapres|kapolri|kpk|dpr|polri)\b"
    r"[^.!?]{0,60}(?::|\b(?:tinjau|minta|sebut|ungkap|jelaskan|dorong|hadiri)\b)", re.I,
)
_NAMED_QUOTE = re.compile(r"(?i:\bkata\s+)[A-Z][a-z]+\s+[A-Z][a-z]+\b")
_RELATIVE_SUBJECT = re.compile(r"\byang(?:\s+(?:dulu|pernah|sudah|telah|masih|sebelumnya))*\s*$", re.I)
_AUTHOR_VOICE_RE = re.compile(
    r"\b(?:saya|aku|kami|gue|gua|gw|awak(?!\s+(?:kapal|pesawat|bus|kereta|kabin|media)\b))\b", re.I,
)
_SENTENCE_BREAK = re.compile(r"[.!?;\n]+")
_BACKING_CONTEXT = re.compile(
    r"\b(?:saya|aku|kami|gue|gua|gw|awak)(?:\s+(?:tetap|akan|masih|full|sepenuhnya|selalu)){1,3}\s*$", re.I,
)
_CLAUSE_BREAK = re.compile(r"\b(?:tapi|tetapi|namun|sedangkan|sementara|sebaliknya|melainkan)\b", re.I)
_DIRECT_SUPPORT_RE = re.compile(
    r"\b(?:(?:dukung|mendukung)(?!\s+(?:aksi\s+)?(?:pemakzulan|pencopotan|pengunduran))|bela|membela|belain|apresiasi|mengapresiasi|setuju|"
    r"kawal|mengawal|pilih|memilih|coblos|nyoblos|"
    r"(?:berada\s+)?di\s+belakang|berpihak\s+(?:pada|kepada)|bangga\s+(?:sama|pada|dengan|punya))\b", re.I,
)
_DIRECT_CRITICISM_RE = re.compile(
    r"\b(?:(?:dukung|mendukung)\s+(?:aksi\s+)?(?:pemakzulan|pencopotan)|kritik|mengkritik|kecam|mengecam|tolak|menolak|protes|memprotes|makzulkan|"
    r"boikot|copot|pecat|tangkap|adili|pidanakan|penjarakan|borgol|turunkan|lengserkan|"
    r"bubarkan|hujat|menghujat|ngehate|kecewa\s+(?:pada|dengan|sama))\b", re.I,
)
_EVALUATION_RE = re.compile(r"\b(?:tepat|berhasil|terbaik|keliru|buruk|gagal|bohong|korup|bobrok|ngawur|otoriter|zalim)\b", re.I)
_POSITIVE_EVALUATIONS = {"tepat", "berhasil", "terbaik"}
_OPINION_PERMISSION = re.compile(r"\s+(?:itu\s+)?(?:boleh|diperbolehkan|dibolehkan)\b", re.I)
_PRAISE_ADDRESS = re.compile(
    r"\b(?:brav[o]+|mantap+|salut|respek|(?:salam|lanjut)\s+(?:dua|2)\s+periode|maju\s+terus|"
    r"lanjutkan|terima\s+kasih|menyala|gaspol|sukses\s+selalu)\b", re.I,
)
_ADDRESS_FILLER = re.compile(
    r"[\s,:]*(?:(?:untuk|kepada|buat|bapak|ibu|pak|bu|mas|mbak|presiden|wapres|"
    r"republik|indonesia)\s+)*[@#]?", re.I,
)
_PRAISE_PREFIX = re.compile(r"\W*(?:(?:mantap+|brav[o]+|salut|menyala|gaspol)\W+)*", re.I)
_TARGET_EVALUATION = re.compile(
    r"\s+(?:(?:adalah|itu|memang|tetap|ini)\s+)*(?:(?:presiden|wapres|pemimpin|tokoh|partai)\s+)?"
    r"(?:(?P<praise>terbaik|terberani|di\s*hati|kebanggaan|panutan|kerja\s+nyata|pro\s+rakyat|"
    r"(?:satu-satunya\s+yang\s+berani)|"
    r"layak\s+(?:lanjut|(?:jadi|menjadi)\s+(?:presiden|wapres|pemimpin)))|"
    r"(?P<criticism>terburuk|gagal\s+total|memalukan|pembohong|koruptor|diktator|anti\s+kritik|"
    r"boneka|antek|partai\s+sadap|terlibat\s+makar|"
    r"(?:harusnya|seharusnya|semestinya)\s+belajar\s+dari|cuma\s+(?:bisa\s+)?(?:janji|pencitraan)))\b", re.I,
)
_REPORTED_EVALUATION = re.compile(
    r"\b(?:sebut|menyebut|nilai|menilai|mengatakan|menganggap|klaim|mengklaim|ungkap|"
    r"mengungkapkan|menyatakan|menuturkan|menjelaskan|menegaskan|mengaku|melaporkan|berpendapat)\b", re.I,
)
_HYPOTHETICAL_PREFIX = re.compile(r"\b(?:daripada|andai|seandainya)\b", re.I)
_META_OPINION = re.compile(r"\b(?:bukan\s+(?:makar|kejahatan|kriminal)|tidak\s+(?:dilarang|melanggar\s+hukum))\b", re.I)
_INTENSIFIER_TAIL = re.compile(r"(?:\s*(?:habis[- ]habisan|keras|total|banget|terus|dulu|saja)){0,3}[\s,.!?]*", re.I)


def evidence_fingerprint(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", clean_post_text(text).casefold()))


def _authored_body(text: str) -> str:
    return _QUOTED_TEXT_RE.sub(" ", clean_post_text(text))


def _starts_opinion(clause: str, cue_start: int) -> bool:
    prefix = re.sub(r"^\W+|\W+$", "", LEADING_MENTION_RE.sub("", clause[:cue_start]))
    return prefix.casefold() in (
        "", "justru", "sangat", "tetap", "terus", "selalu", "siap", "wajib", "mari", "ayo", "yuk", "full",
    )


def has_author_voice(text: str) -> bool:
    body = _authored_body(text)
    if _RESHARE_OR_NEWS_PREFIX.search(body) or _ARTICLE_BYLINE.search(body) or _REPORTED_HEADLINE.match(body):
        return False
    if _AUTHOR_VOICE_RE.search(body):
        return True
    if _PRAISE_ADDRESS.search(body):
        return True
    return any(
        _starts_opinion(clause, match.start())
        for sentence in _SENTENCE_BREAK.split(body)
        for clause in _CLAUSE_BREAK.split(sentence)
        for pattern in (_DIRECT_SUPPORT_RE, _DIRECT_CRITICISM_RE)
        if (match := pattern.search(clause))
    ) or bool(_TARGET_EVALUATION.search(body))


def _target_spans(clause: str, targets: dict[str, list[str]]) -> list[tuple[int, int, str]]:
    explicit_context = bool(POLITICAL_CONTEXT_RE.search(clause))
    spans = set()
    for target, aliases in targets.items():
        for alias in aliases:
            alias = (alias or "").strip()
            if len(alias) < 2:
                continue
            short_acronym = len(alias) <= 3 and alias.isupper()
            for match in _kw_pattern(alias, short_acronym and not explicit_context).finditer(clause):
                spans.add((match.start(), match.end(), target))

    # Prefer a longer alias when it covers a shorter one. Keep equal spans
    # for different groups so the caller can abstain on an ambiguous alias.
    return [
        span for span in spans
        if not any(other[0] <= span[0] and other[1] >= span[1] and
                   other[1] - other[0] > span[1] - span[0] for other in spans)
    ]


def _nearby_target(
    clause: str, cue: re.Match, spans: list[tuple[int, int, str]], direct: bool, owns_cue: bool,
) -> str | None:
    after, before, topical = [], [], []
    for start, end, target in spans:
        if start >= cue.end() and direct:
            gap = clause[cue.end():start]
            distance = len(gap.split())
            if distance <= 6 and "," not in gap.strip().lstrip(","):
                if not owns_cue and _OPINION_PERMISSION.match(clause, end):
                    return None
                after.append((distance, start, target))
        elif end <= cue.start():
            intervening = clause[end:cue.start()].strip()
            distance = len(intervening.split())
            if distance <= 7:
                before.append((distance, -end, target))
                if direct and _AUTHOR_VOICE_RE.fullmatch(intervening):
                    topical.append(before[-1])
    # Direct verbs usually take the target after the verb. Evaluations, such
    # as "A gagal", only attach to an explicitly named subject before the cue.
    candidates = topical or after
    if not candidates and (not direct or _INTENSIFIER_TAIL.fullmatch(clause[cue.end():])):
        candidates = before
    if not candidates:
        return None
    closest = min(candidates)[:2]
    matches = {target for distance, position, target in candidates if (distance, position) == closest}
    return matches.pop() if len(matches) == 1 else None


def target_stance_evidence(text: str, targets: dict[str, list[str]]) -> dict[str, dict[str, str]]:
    """Return authored stance and the wording that ties it to each target."""
    body = _authored_body(text)
    if _RESHARE_OR_NEWS_PREFIX.search(body) or _ARTICLE_BYLINE.search(body):
        return {}

    signals: dict[str, dict[str, str]] = {}
    for sentence in re.split(r"(?<=[.!?;])|\n+", body):
        writer_established = False
        clean_sentence = LEADING_MENTION_RE.sub("", sentence.lstrip())
        if (_REPORTED_HEADLINE.match(clean_sentence) or clean_sentence.rstrip().endswith("?")
                or (_INSTITUTIONAL_HEADLINE.search(clean_sentence) and not _AUTHOR_VOICE_RE.search(clean_sentence))):
            continue
        for clause in _CLAUSE_BREAK.split(clean_sentence):
            if _ATTRIBUTED_SPEECH.search(clause) or _NAMED_QUOTE.search(clause):
                writer_established = False
                continue
            spans = _target_spans(clause, targets)
            if not spans:
                writer_established |= bool(_AUTHOR_VOICE_RE.search(clause))
                continue
            cues = [
                (match, direction, True)
                for pattern, direction in ((_DIRECT_SUPPORT_RE, "membela"), (_DIRECT_CRITICISM_RE, "menyerang"))
                for match in pattern.finditer(clause)
            ]
            cues.extend(
                (match, "membela" if match[0].lower() in _POSITIVE_EVALUATIONS else "menyerang", False)
                for match in _EVALUATION_RE.finditer(clause)
            )
            direct_cues = [match for match, _, direct in cues if direct]
            for cue, direction, direct in sorted(cues, key=lambda item: item[0].start()):
                prefix = clause[:cue.start()]
                if direct and (_RELATIVE_SUBJECT.search(prefix)
                               or re.match(r"\s+(?:itu|tersebut)\b", clause[cue.end():], re.I)):
                    continue
                if _NEGATED_CUE_RE.search(prefix) or _HYPOTHETICAL_PREFIX.search(prefix):
                    continue
                attribution = _REPORTED_EVALUATION.search(prefix)
                if attribution and not _AUTHOR_VOICE_RE.search(prefix, 0, attribution.start()):
                    continue
                if _META_OPINION.search(clause, cue.end()):
                    continue
                if cue[0].lower().endswith("di belakang") and not _BACKING_CONTEXT.search(prefix):
                    continue
                owns_cue = writer_established or bool(_AUTHOR_VOICE_RE.search(prefix))
                if not owns_cue and not (direct and _starts_opinion(clause, cue.start())):
                    continue
                before = max((item.end() for item in direct_cues if item.end() <= cue.start()), default=0)
                after = min((item.start() for item in direct_cues if item.start() >= cue.end()), default=len(clause))
                nearby = [(left, right, target) for left, right, target in spans if before <= left and right <= after]
                target = _nearby_target(clause, cue, nearby, direct, owns_cue)
                if target and direct and direction == "membela" and re.search(
                    r"\b(?:jika|apabila|asalkan|seandainya)\b", clause[cue.end():], re.I
                ):
                    continue
                if target:
                    signals.setdefault(target, {})[direction] = clause.strip()
            if not sentence.rstrip().endswith("?"):
                for left, right, target in spans:
                    if any(a == left and b == right and other != target for a, b, other in spans):
                        continue
                    address = next((cue for cue in _PRAISE_ADDRESS.finditer(clause, 0, left)
                                    if (_starts_opinion(clause, cue.start()) or
                                        _PRAISE_PREFIX.fullmatch(clause[:cue.start()])) and
                                    _ADDRESS_FILLER.fullmatch(clause[cue.end():left])), None)
                    evaluation = _TARGET_EVALUATION.match(clause, right)
                    if address:
                        signals.setdefault(target, {}).setdefault("membela", clause[address.start():right])
                    attribution = _REPORTED_EVALUATION.search(clause[:left])
                    if evaluation and (not attribution or _AUTHOR_VOICE_RE.search(clause, 0, attribution.start())):
                        direction = "membela" if evaluation.group("praise") else "menyerang"
                        signals.setdefault(target, {}).setdefault(direction, clause[left:evaluation.end()])
            writer_established |= bool(_AUTHOR_VOICE_RE.search(clause))
    return signals


def target_stances(text: str, targets: dict[str, list[str]]) -> dict[str, set[str]]:
    return {target: set(evidence) for target, evidence in target_stance_evidence(text, targets).items()}


def summarize_direction(directions: set[str]) -> str:
    if len(directions) > 1:
        return "campuran"
    return next(iter(directions), "menyebut")


def authored_direction(text: str, keywords: list[str]) -> str:
    return summarize_direction(target_stances(text, {"target": keywords}).get("target", set()))


def analyze_post_camps(
    text: str,
    sentiment: str | None,
    post_type: str | None,
    camps: list,
    account_camp_by_handle: dict[str, str] | None = None,
) -> tuple[list[dict], list[str]]:
    """Analisis kecocokan kubu + konteks reply untuk satu postingan.

    Return: (matched_camps_list, reply_targets)
    """
    is_reply = (post_type or "").lower() in ("reply", "comment")
    reply_targets = extract_reply_targets(text)
    authored = (post_type or "").lower() not in ("retweet", "repost", "reshare", "quoted", "quote", "quote_tweet")

    camps_by_id = {c.id: c for c in camps}
    results = []
    seen_ids = set()

    # 1. Pencocokan keyword berbasis batas kata & konteks di isi teks
    for cp in camps:
        kws = [k for k in (cp.content_keywords or []) if k]
        hits = match_keywords_in_text(text, kws, include_mentions=True)
        if hits:
            seen_ids.add(cp.id)
            results.append({
                "camp_id": cp.id,
                "camp_label": cp.label,
                "hue_index": cp.hue_index,
                "keywords": hits,
                "via": "reply_content" if is_reply else "content",
            })

    # 2. Konteks reply: jika membalas @handle yang sudah diketahui kelompoknya
    if reply_targets and account_camp_by_handle:
        for target_h in reply_targets:
            cid = account_camp_by_handle.get(target_h)
            if cid and cid in camps_by_id and cid not in seen_ids:
                cp = camps_by_id[cid]
                seen_ids.add(cid)
                results.append({
                    "camp_id": cp.id,
                    "camp_label": cp.label,
                    "hue_index": cp.hue_index,
                    "keywords": [f"@{target_h}"],
                    "via": "reply_target",
                })

    signals = target_stances(text, {
        row["camp_id"]: row["keywords"] for row in results if row["via"] != "reply_target"
    }) if authored and has_author_voice(text) else {}
    for row in results:
        directions = signals.get(row["camp_id"], set())
        row["directions"] = sorted(directions)
        row["direction"] = summarize_direction(directions)
    return results, reply_targets
