# KONTRAK "PETA KUBU" (Camp Attribution) — draft v1
Status: MENUNGGU DAFTAR KUBU dari Pak. Semua selain isi `camps.json` sudah final & disepakati tim.

## 1. Konfigurasi `camps.json` (root proyek, dibaca importer glob `camps*.json`)
```json
{
  "camps": [
    {
      "id": "solo",
      "label": "Jaringan Solo",
      "anchors": ["<handle>|twitter"],
      "seed_accounts": ["<handle>|twitter"],
      "_note": "jangkar = simpul pusat jaringan; seed = akun yang sudah dipastikan anggota dari analisis manual"
    }
  ]
}
```
- Urutan array `camps` menentukan warna hue (deterministik, konsisten antar sesi) — backend tidak mengurus warna.
- Importer idempoten, sama polanya dengan stance seeds. Tabel: `camps` + `account_camp(camp, score 0–1, basis, evidence JSON)`.

## 2. Payload `/api/graph` — tambahan per node
| field | tipe | isi |
|---|---|---|
| `camp` | string/null | id kubu |
| `camp_score` | 0..1/null | kepercayaan atribusi |
| `camp_basis` | enum/null | `seed` > `computed` > null (manual kubu menyusul di UI, prioritas `manual > seed > computed`) |
| `evidence` | array/null | 3 interaksi terkuat: `{source, target, type, weight, issue}` |

- `include_baseline=1` mencakup stance-seed + camp-seed nonaktif (satu param, toggle viewer tidak bertambah).
- **Alias:** `include_seeds=1` tetap diterima, perilaku identik (kompatibilitas toggle viewer yang sudah jalan).
- Prioritas atribusi: `manual > seed > computed` — sama disiplinnya dengan stance.

## 2b. Endpoint `GET /api/camps` (read-only, wajib untuk viewer)
→ `[{id, label, hue_index, coordination_signal}]` — sumber legend kubu & tanda "sinyal koordinasi" di layar. Viewer tidak membaca filesystem.

## 2c. Palet
Okabe-Ito (8 warna colorblind-safe), diambil berurutan sesuai urutan array `camps.json`. Warna stance hijau/merah **tidak dipakai** sebagai warna kubu (tidak boleh bentrok makna pro/kontra di kanal halo). Kubu di atas 8: lihat §2f.

## 2d. Deteksi kubu baru (discovery) — kubu TIDAK tertutup
- Setiap klaster komunitas (Louvain) besar **tanpa pemetaan kubu** (ambang: ≥20 akun) muncul sebagai **kandidat kubu baru** di `/api/camps` → field `unassigned_candidates`: `{cluster, size, top_hub, coordination_signal, issue_concentration}`.
- Operator menamai kandidat itu (mis. "Dasco", "PDIP") → masuk `camps.json` → skor komputasi menempel retroaktif (recompute idempoten).
- Alur: sistem mengusulkan (hub + ukuran + sinyal), manusia menamai. Daftar kubu tidak pernah final.

## 2e. Tipe kubu
Field `type` di `camps.json`: `patron` (jaringan berbasis tokoh/patron: Solo, Hambalang, Andara, Dasco) atau `party`/`institution` (afiliasi kelembagaan: PDIP, Gerindra — jangkar = akun resmi lembaga/tokoh publik). Tipe memengaruhi cara jangkar dihitung dan redaksi klaim di dossier.

## 2f. Palet lebih dari 8
Kubu di DB tidak dibatasi jumlah. Tampilan graf: top-8 pakai Okabe-Ito, kubu ke-9+ memakai rotasi sekunder/desaturasi + tetap lengkap di legend/panel `/api/camps`.

## 3. Komputasi skor afiliasi (backend)
Tiga sinyal, digabung:
1. **Konsentrasi feeder**: akun X yang feeder-nya (inbound sources) sebagian besar anggota/masuk ke jangkar kubu K → skor naik.
2. **Kedekatan jangkar**: jarak berbobot di graf ke jangkar K (1-hop kuat > 2-hop lemah).
3. **Tanda tangan stance lintas-isu**: kemiripan vektor stance akun vs **vektor referensi kubu yang dibangun HANYA dari akun ber-`stance_basis` seed/manual** (bukan agregat semua akun — agregat menarik akun netral yang kebetulan aktif di isu sama, dan berisiko atribusi sirkular).
- **Ambang indikasi lemah: camp_score < 0.5** → desaturasi + cincin putus-putus + label "indikasi lemah".
- Output selalu `camp_score` + `evidence` — tidak ada atribusi tanpa bukti.

## 4. UI (viewer)
- Toggle "Warna: stance ↔ kubu". Mode kubu: badan node = hue kubu, **halo/avatar tetap warna stance** (dua dimensi simultan).
- Legend auto dari `camps.json`.
- Dossier kubu: skor, basis, evidence klik-able → kamera fokus ke edge pembuktiannya (centerAt + highlight).
- Klaim di UI selalu berbunyi "indikasi afiliasi" — bukan label permanen.

## 5. Catatan hati-hati (konteks pemerintah)
- Klaster bercampur media (klaster-1: regar_op0sisi/geloraco + SINDOnews dkk) — media ≠ buzzer; jangan jadikan jangkar kubu politik sebelum difilter.
- Radial sempurna (1 hub bobot besar, anggota bobot ~1) = sinyal amplifikasi terkoordinasi — simpan sebagai flag `coordination_signal` per kubu untuk display.

## 6. Fase eksekusi
1. camps.json + importer + payload (begitu daftar kubu turun)
2. skor computed sinyal 1–2 (feeder + jangkar) — tidak menunggu outbound penuh
3. sinyal 3 (stance signature) — menguat seiring data
4. toggle UI + evidence click-through (satu iterasi, mekanisme sudah ada)

## 7. MENU BARU: "PETA BUZZER NASIONAL" (request Pak 23 Nov: "map of the internet buzzers")
Layar global lintas-isu: SEMUA akun dari SEMUA isu dipetakan sekaligus — kelompok mana memihak mana terlihat dalam satu layar.

### 7a. Struktur layar (dua tingkat)
1. **Ringkasan matriks kubu × isu** (heatmap 2D): baris = kubu (+ klaster tak bernama), kolom = 9 isu, sel = rata-rata stance kubu di isu itu (-1..1, warna merah↔hijau) + jumlah akun kubu yang aktif di isu. Ini jawaban sekali-likas "kelompok mana pro/kontra di isu apa".
2. **Graf gabungan penuh** (mode kubu): 3.895 node, warna badan = kubu (tanpa kubu = abu + klaster id), halo = stance. Tiap node membawa `issues_count` (badge berapa isu dia aktif — akun lintas-isu = sinyal aktor antar-gerakan).

### 7b. Endpoint baru
`GET /api/buzzer_map` → `{accounts: [{id, camp, camp_score, issues_count, stance_vector: {isu: skor}, degree, cluster_id}], matrix: [{camp, issue, avg_stance, n}], unassigned_candidates: [...]}` — satu endpoint agregat, tidak menyentuh `/api/graph` (yang tetap dipakai untuk render 3D).

### 7c. Aturan yang tetap berlaku
- Label "indikasi afiliasi" + bukti klik-able, ambang lemah 0.5 — semua disiplin stance/peta kubu berlaku penuh di layar ini.
- Klaster tak bernama TAMPIL (abu) di peta — bukan disembunyikan; ini justru radar deteksi kubu baru §2d.
- Performa: peta = mode baca ringkasan (heatmap instan); graf gabungan hanya dimuat saat operator membukanya (pola "pilihan sadar" yang sudah disepakati).

## 8. AI ANALYST + ATURAN REDAKSI (request Pak 23 Nov)
### 8a. Aturan redaksi — WAJIB di seluruh UI
- **DILARANG** menulis kubu sebagai fakta ("akun ini buzzer Solo", "jaringan Hambalang").
- **WAJIB** berformat hipotesis: **"terindikasi mendukung X"** / "terindikasi afiliasi ke X" — dan X **boleh lebih dari satu** (multi-kubu dengan skor masing-masing, bukan single winner).
- Semua label kubu di `camps.json` = **kode operasional yang bisa diedit operator** (id netral: `camp_1`…, label bebas), bukan klaim siapa-siapa. Interpretasi (kubu ini mendukung siapa) = hipotesis AI analyst yang diusulkan + dikonfirmasi manusia.

### 8b. AI Analyst — lapisan interpretasi
- **Input**: bukti terstruktur yang sudah ada (stance per isu, pola interaksi, keyword hits per kubu, cluster, profil terlaporkan).
- **Output** (per akun / per klaster): ringkasan naratif alami — mis. *"terindikasi mendukung Andara (skor 1.0, 5 bukti membela) sambil menyerang Gerindra (17 bukti); konsisten kontra-pemerintah di 3 isu"* — **selalu dengan daftar bukti klik-able + disclaimer hipotesis**.
- **Fungsi tambahan**: mengusulkan nama untuk klaster tak bernama (§2d), auto-draft narasi profil (dikoreksi operator), menjawab pertanyaan analisis di atas data ("siapa saja yang terindikasi pro-Komdigi dan interaksi ke Gerindra?").
- **Batas keras**: AI analyst TIDAK PERNAH menulis label fakta; output = draft hipotesis ber-bukti yang bisa dikoreksi operator (koreksi tersimpan = basis manual).
- **Implementasi**: LLM via env (`LLM_API_URL`/`LLM_API_KEY`, konfigurasi seperti komponen lain), evidence-constrained prompt (hanya boleh menyimpulkan dari bukti yang diberikan, wajib menyertakan bukti di jawabannya). Endpoint: `POST /api/analyst/explain` (per akun/klaster) + `POST /api/analyst/ask` (pertanyaan analisis bebas, terbatas ke data dashboard).

## 9. MULTI-PLATFORM (request Pak 24 Nov)
Data sudah mengalir dari 6 platform (collector tidak diubah). Yang dibangun: pengalaman multi-platform.

### 9a. UI platform-aware
- **Filter platform**: chips di sidebar (X/IG/TikTok/FB/YT/Threads + "semua") → filter `graphData` sisi viewer, atau param `platform=` di `/api/graph` untuk yang berat.
- **Badge platform** di kartu hover/dossier (ikon atau teks), dan blok **"kehadiran lintas platform"** di dossier (akun yang sama terdeteksi di platform lain, via entity_id).
- **Distribusi platform** di layar situasi: per isu, persentase post X vs IG vs TikTok — membalik temuan deck ("framing kontra lebih banyak di X; konten kreator di TikTok") jadi angka hidup.

### 9b. Entity resolution v1 — satu orang, banyak platform
- Node `entity_id` opsional (kontrak sudah mengantisipasi sejak awal). Linking heuristik bertingkat: (1) handle dinormalisasi identik lintas platform → confidence sedang; (2) nama tampilan mirip + keyword/konten mirip di isu sama → lemah; (3) merge manual oleh operator di dossier → basis `manual` (keputusan manusia menang).
- **Toggle viewer: "gabung lintas platform"** — mode gabung: node = orang (entity), avatar diambil platform primer; mode terpisah: node per akun-platform seperti sekarang.
- Akun lintas platform dalam dossier tampil sebagai satu kartu dengan tab/badge per platform.

### 9c. Edge lintas platform — jujur soar kekuatan sinyal
- RT/reply hanya intra-platform (X). Edge lintas platform hanya `cooccur` (akun beda platform, isu+hashtag sama, window sama) — **selalu tanda tangan sinyal lemah** (weight kontrak 0.2, label eksplisit "lintas platform"), tidak pernah setara RT.

### 9d. Analitik per platform (bonus bernilai)
- Matriks kubu × isu di Peta Buzzer bisa dikali dimensi platform (pilih "per X" / "per TikTok") — stance bisa beda antar platform untuk isu sama.
