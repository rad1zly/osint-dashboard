"""Filter akun AI assistant, bot utilitas, dan akun sistem platform
agar tidak pernah diklasifikasikan sebagai pendukung tokoh/partai/komunitas."""
import re

NON_POLITICAL_HANDLES = {
    # AI Assistants
    "grok", "meta.ai", "metaai", "askperplexity", "perplexity", "perplexity_ai",
    "chatgpt", "openai", "claudeai", "anthropicai", "gemini", "google_gemini",
    "copilot", "bing", "poe", "characterai", "deepseek", "qwen",
    # Utility / Downloader / Thread bots
    "threadreaderapp", "unrollhelper", "remindmebot", "savevidbot", "this_vid",
    "downloaderbot", "getvideobot", "vid_downloader", "pikaso_me", "readwise",
    # Platform official system handles
    "x", "twitter", "threads", "instagram", "facebook", "meta", "tiktok", "youtube",
    "support", "safety", "verified",
}

NON_POLITICAL_PATTERNS = [
    re.compile(r"\.ai$"),              # meta.ai, perplexity.ai, dsb.
    re.compile(r"(^|[._-])bot$"),      # akhiran _bot / .bot / -bot
    re.compile(r"downloader|savevid|threadreader|unroll", re.I),
]


def extract_handle(account_id_or_handle: str | None) -> str:
    if not account_id_or_handle:
        return ""
    raw = str(account_id_or_handle).strip().lower()
    if "|" in raw:
        raw = raw.split("|", 1)[0]
    return raw.lstrip("@")


def is_non_political_bot(account_id_or_handle: str | None) -> bool:
    h = extract_handle(account_id_or_handle)
    if not h:
        return False
    if h in NON_POLITICAL_HANDLES:
        return True
    return any(p.search(h) for p in NON_POLITICAL_PATTERNS)
