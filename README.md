# OSINT Dashboard — Pemetaan Aktor, Sentimen, & Klaster Jaringan Opini Publik

Platform analitik *open-source intelligence* (OSINT) berbasis **FastAPI + SQLite/SQLAlchemy** (backend) dan **React + Vite + Three.js (`react-force-graph-3d`)** (frontend) untuk memantau percakapan media sosial & media pemberitaan daring, memetakan arah keberpihakan aktor (*stance & camp mapping*), mendeteksi klaster jaringan *hub-and-spoke*, serta menganalisis konstelasi sentimen lintas isu.

---

## Fitur Utama

1. **Pemetaan Aktor & Kubu Opini (`actor_map.py`, `BuzzerMap.jsx`, `AccountsDirectory.jsx`)**
   - Mengelompokkan aktor ruang siber ke dalam peran fungsional (*originator*, *creator*, *amplifier*) dan arah keberpihakan (*camp* / *stance_pole* seperti pro-pemerintah, oposisi/kritis, atau antar-faksi) berdasarkan bukti konten dan interaksi.
   - Memisahkan secara ketat akun media massa arus utama dan portal berita daring (`tier == "media"`) agar tajuk berita tidak tercampur dengan sikap aktor partisan.
   - Mendukung inspeksi bukti unggahan terambil (*retrieved support*), kurasi manual (*override*), dan penggabungan identitas lintas platform (`identity.py`).

2. **Deteksi Klaster Jaringan & Sinyal Koordinasi (`buzzer_map.py`, `graph_service.py`, `GraphView.jsx`)**
   - Visualisasi graf jaringan 3D interaktif (`react-force-graph-3d` & `three-spritetext`) untuk menelusuri relasi *retweet*, *mention*, *reply*, dan *quote*.
   - Identifikasi klaster komunitas terbesar beserta **indeks sinyal koordinasi** untuk mendeteksi pola amplifikasi radial (*hub-and-spoke*).

3. **Konstelasi Sentimen & Medan Isu (`IssueTerrain.jsx`, `SituationPanel.jsx`, `issue_participants.py`)**
   - Pemetaan distribusi sentimen (negatif, netral, positif), volume unggahan, dan total *engagement* per isu strategis.
   - Pemantauan tren harian dan sinkronisasi isu (`trend_sync.py`, `history_topics.py`, `issue_archive.py`).

4. **Dossier Akun & Riwayat Lintas Isu (`Dossier.jsx`, `AccountIssueHistory.jsx`, `account_evidence.py`)**
   - Profil lengkap tiap akun: foto profil (*avatar cache*), riwayat keterlibatan lintas isu, metrik *engagement*, sampel unggahan teratas, serta catatan analisis.

5. **Klasifikasi Kontekstual & *Retrieval-Augmented* (`context_matcher.py`, `rag_classifier.py`, `camp_scoring.py`)**
   - Pencocokan konteks berbasis frasa/aturan dan dukungan bukti (*retrieved support*) dengan filter tajuk berita (*reported headline*) agar atribusi keberpihakan tidak salah menandai berita netral.

6. **Manajemen Topik, Kubu, & Pengguna (`TopicsManager.jsx`, `CampsManager.jsx`, `UsersManager.jsx`, `auth.py`)**
   - Autentikasi berbasis token dengan kontrol akses peran (*user management*) serta konfigurasi dinamis topik pemantauan dan definisi kubu (`camps.json`).

---

## Struktur Direktori

```text
osint-dashboard/
├── backend/
│   ├── app/
│   │   ├── main.py                 # Entry point FastAPI & seluruh REST API endpoint
│   │   ├── models.py               # Skema SQLAlchemy (Account, Post, Interaction, Issue, dll.)
│   │   ├── auth.py                 # Autentikasi & manajemen user
│   │   ├── actor_map.py            # Pemetaan aktor, peran, & arah keberpihakan
│   │   ├── buzzer_map.py           # Deteksi klaster jaringan & indeks koordinasi
│   │   ├── camp_scoring.py         # Perhitungan skor keberpihakan per kubu
│   │   ├── context_matcher.py      # Pencocokan konteks & filter reported headline
│   │   ├── rag_classifier.py       # Klasifikasi berbasis bukti terambil (retrieved support)
│   │   ├── graph_service.py        # Pembentukan graf node-edge untuk visualisasi 3D
│   │   ├── issue_participants.py   # Agregasi partisipan & sentimen per isu
│   │   ├── issue_actors.py         # Aktor dominan per isu
│   │   ├── history_topics.py       # Pengelompokan topik historis
│   │   ├── account_evidence.py     # Ekstraksi bukti unggahan & dossier akun
│   │   ├── collector.py            # Pengumpul data OSINT lintas platform
│   │   ├── trend_sync.py           # Sinkronisasi tren isu
│   │   ├── fact_check_sync.py      # Sinkronisasi rujukan periksa fakta
│   │   ├── identity.py             # Auto-link & merge identitas akun lintas platform
│   │   └── bot_filter.py           # Utilitas penyaringan noise / bot
│   ├── tests/
│   │   └── test_api.py             # Suite pengujian API & klasifikasi (pytest)
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.jsx                 # Shell aplikasi & navigasi tab utama
│   │   ├── styles.css              # Desain antarmuka utama
│   │   └── components/
│   │       ├── AccountsDirectory.jsx
│   │       ├── AccountIssueHistory.jsx
│   │       ├── BuzzerMap.jsx
│   │       ├── CampsManager.jsx
│   │       ├── Dossier.jsx
│   │       ├── GraphView.jsx
│   │       ├── IssueTerrain.jsx
│   │       ├── LoginPage.jsx
│   │       ├── SituationPanel.jsx
│   │       ├── Timeline.jsx
│   │       ├── TopicsManager.jsx
│   │       └── UsersManager.jsx
│   └── package.json
├── camps.json                      # Konfigurasi definisi kubu & kata kunci konteks
├── camps_contract.md               # Kontrak skema pemetaan kubu
└── .gitignore
```

---

## Prasyarat & Instalasi Lokal

### 1. Backend (Python / FastAPI)
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Jalankan server backend (port `8000`):
```bash
./backend/.venv/bin/uvicorn app.main:app --app-dir backend --port 8000 --reload
```

### 2. Frontend (React / Vite)
```bash
cd frontend
npm install
npm run dev
```
Aplikasi frontend berjalan pada `http://localhost:5173` dan meneruskan permintaan `/api/*` ke backend di port `8000`.

### 3. Menjalankan Pengujian (Tests)
```bash
./backend/.venv/bin/pytest backend/tests/test_api.py
```

---

## Ringkasan Endpoint API Utama

| Kategori | Method & Endpoint | Fungsi |
| :--- | :--- | :--- |
| **Kesehatan & Auth** | `GET /api/health`, `POST /api/auth/login`, `GET /api/auth/me` | Cek status layanan dan autentikasi sesi |
| **Graf & Jaringan** | `GET /api/graph`, `GET /api/buzzer_map` | Data node/edge 3D dan klaster jaringan koordinasi |
| **Pemetaan Aktor** | `GET /api/actor_map`, `GET /api/issue_actors`, `GET /api/issue_participants` | Peta aktor, peran, dan sebaran sikap per isu |
| **Direktori & Dossier** | `GET /api/accounts`, `GET /api/accounts/{id}/dossier`, `GET /api/accounts/{id}/posts` | Pencarian akun, profil lengkap, dan daftar unggahan |
| **Kubu & Bukti** | `GET /api/camps`, `GET /api/camps/config`, `PUT /api/camps/config`, `POST /api/camps/recompute`, `GET /api/retrieved_support` | Konfigurasi kubu, hitung ulang skor, & inspeksi bukti |
| **Topik & Situasi** | `GET /api/topics`, `POST /api/topics`, `GET /api/situation`, `GET /api/trends` | Manajemen topik pantauan, situasi makro, dan tren |
| **Identitas & Media** | `POST /api/identity/auto_link`, `POST /api/identity/merge`, `GET /api/avatar` | Penggabungan identitas lintas platform & cache avatar |

---

## Catatan Keamanan & Kebersihan Repositori

File berikut sengaja dikecualikan melalui `.gitignore` agar kredensial, data mentah lokal, dan dokumen kajian internal tidak ikut terunggah ke repositori publik:
- `.env`, `.env.*`, dan berkas kunci/sertifikat (`*.pem`, `*.key`)
- Basis data lokal (`*.db`, `*.sqlite*`), log, dan cache avatar (`/backend/avatar_cache/`)
- Dokumen laporan/kajian internal yang dihasilkan secara lokal (`/kajian_*.md`, `/kajian_*.docx`, `/pemetaan_aktor_*.md`)
