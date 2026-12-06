# OSINT Situational Dashboard — Backend (P1)

FastAPI + SQLite + networkx. Data source: Media Intelligence API (skill `research/media-intelligence`).

## Setup
```bash
cd ~/osint-dashboard/backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Jalankan
```bash
# Collector sekali poll (24 jam ke belakang, slice 6 jam):
python -m app.collector --once

# API server:
uvicorn app.main:app --reload --port 8000
```

Endpoints:
- `GET /api/health` → status layanan, hasil siklus collector (`ok`, `partial`, `failed`, `idle`), dan waktu siklus berhasil terakhir.
- `GET /api/graph?issue=<nama>&from_ms=<ms>&to_ms=<ms>` → nodes/edges sesuai kontrak FE
- `GET /api/situation?hours=24` → ringkasan isu untuk panel pembuka
- `GET /api/issue_participants?issue=<nama>` → akun paling awal terpantau (hingga 5), pengangkat isu dan engagement tertinggi (masing-masing 10 secara default). Peringkat mengikuti postingan yang tersimpan pada isu itu. Rincian aktivitas memisahkan jumlah post dan engagement untuk unggahan asli, kutipan, repost, dan balasan. Gunakan `amplifier_offset` untuk halaman berikutnya dan `amplifier_kind=original|repost_only` untuk membatasi peran.
- `GET /api/accounts/{id}/dossier?issue=<nama>` dan `GET /api/accounts/{id}/posts?issue=<nama>` → ringkasan dan bukti postingan akun untuk isu tersebut. Login diperlukan.
- `POST /api/accounts/{id}/stance` body `{"stance_score": -1..1, "stance_target": "Pemerintah", "issue": null}` → koreksi manual (basis `manual`, menimpa agregat); `DELETE` path sama untuk hapus. Keduanya auto-invalidate graph cache.
- `GET|POST /api/topics`, `PUT|DELETE /api/topics/{id}` → **topik pemantauan dinamis** (nama + keyword boolean + sumbu stance). Collector membaca tabel topik tiap siklus — topik baru dari UI langsung dipantau tanpa deploy. `DELETE`: topik **0 post → hapus permanen**; yang sudah punya post → **deactivate** (data historis tetap utk audit).
- `GET /api/buzzer_map?limit=10&offset=0` → matriks, kandidat kubu baru, ringkasan nasional, satu halaman akun, serta dua peringkat lintas-isu terpisah untuk akun media dan akun lainnya.
- `GET /openapi.json` → schema OpenAPI 3.1 otomatis — cukup untuk integrasi tanpa baca kode.

**Test:** `./.venv/bin/python -m pytest tests/ -v` (menggunakan DB uji terpisah di `/tmp`).
- `GET /api/avatar?url=` → proxy foto profil utk texture viewer 3D: allowlist domain platform (twimg/fbcdn/googleusercontent/tiktok), HTTPS-only, cap 5 MB, cache disk `backend/avatar_cache/` + header cache 24 jam. FE lazy-load via endpoint ini, jangan tarik CDN langsung (CORS).

Env: `MI_SKILL_DIR`, `PV_SKILL_DIR`, `COLLECT_WINDOW_HOURS` (default 6), `COLLECT_SINCE_HOURS` (default 24),
`DATABASE_URL` (default sqlite `osint.db`; ganti ke Postgres untuk multi-user), `CORS_ORIGINS`.

## Konvensi port (disepakati tim, JANGAN di-langgar)
- **8000** = backend **sekarang SERVICE LAUNCHD** (`id.osint.dashboard`, KeepAlive+RunAtLoad):
  `launchctl kickstart -k gui/$(id -u)/id.osint.dashboard` = restart eksplisit setelah deploy;
  `launchctl unload ~/Library/LaunchAgents/id.osint.dashboard.plist` = matikan. Log: `server.log`/`server.err.log`.
- **8001** = API verifikasi @front-end-developer + **5175** = viewer dev — *fixture proyek hidup permanen, dilarang di-kill siapa pun*.
CLI collector: `--once`, `--loop <detik>`, `--import-stance [path]`, `--import-camps [path]`, `--tier1-views [jam]` (default 168).

## Arsip isu dan cek fakta

- `python -m app.issue_archive` mencatat topik dari `archive_issues.json` dan mengambil sampel Media Intelligence di sekitar tanggal peristiwa. `--register-only` hanya mencatat topik dan referensinya. `--issue "<nama>"` bisa digunakan untuk mengulang satu topik.
- Profil Keterlibatan Isu menyediakan sumber rujukan dan tombol **Buka graf rekaman isu**. Graf memakai rentang postingan yang tersedia untuk isu tersebut.
- Collector membandingkan berita politik Indonesia dari feed media online dengan hashtag percakapan publik dari Media Intelligence. Isu otomatis tampil dengan awalan `[Pantauan]`. Catatan cek fakta lama tetap bisa dibuka lewat arsip. Isu yang keluar dari rotasi mempertahankan postingannya.
