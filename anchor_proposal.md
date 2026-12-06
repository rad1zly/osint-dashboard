# PROPOSAL PEMETAAN JANGAR KUBU — untuk persetujuan Pak
Status: MENUNGGU 3 KEPUTUSAN PAK (lihat bagian C). Fase 2 skor komputasi baru jalan setelah ini.

## A. USULAN SEED AKUN PER KUBU (dari deck Pemetaan — bukti tertulis, bukan tebakan)

### Hambalang (patron, Prabowo)
Seed kandidat (hal. 3 deck, kelompok pendukung isu penyadapan "makar" = pro-Prabowo):
prabowo008, prawiroindonesiagmp_08, banggaindonesia08, cyasidiq18, marioxr_12, oborrakyatreborn, paksyarif11
→ Pola nama "prabowo008" dkk. = jaringan pendukung Prabowo. DECK: hal. 3.

### Andara (patron, Gibran)
Seed kandidat: _fansnyawapres2 (akun penggemar Wapres Gibran — hal. 7 deck) + akun pembela Gibran yang sudah jadi stance-seed +0.8 isu Wapres di DB (Ki_Nusantara99, JwyrGcaskey, heyfannnnn, sukardiyahya162 — hal. 9 deck).

### PDIP / Gerindra (party)
Jangkar kandidat: akun resmi DPP partai + akun tokoh publik fraksi. PERLU HANDLE dari Pak (kita tidak punya akun resmi partai di DB; jangan menebak).

### Solo (patron, Jokowi)
Dari deck hal. 7/9: Budi Arie Setiadi terdokumentasi membela Gibran/Jokowi (sisi pro-gov isu Wapres). Kalau handle pribadinya diketahui Pak → jangkar kandidat terkuat. PERLU HANDLE.

### Dasco (patron)
Belum ada kandidat jangkar di data (yang ada hanya MEDIA klarifikasi Dasco: Bisniscom, antaranews, tribunnews, Beritasatu — itu sudah stance-seed pro, tapi media ≠ jangkar kubu). PERLU HANDLE dari Pak, atau biarkan kubu ini "dingin" sampai deteksi §2d menemukan klasternya.

## B. USULAN PEMETAAN KLASTER → KUBU / NON-KUBU

| Klaster | Hub | Tanda tangan | Usulan |
|---|---|---|---|
| 1 | regar_op0sisi + geloraco (+ SINDOnews dll) | PRO (media klarifikasi) | **BUKAN kubu politik** — bercampur media. Usulan: tipe `media`, di luar Peta Kubu, tetap terpantuh sebagai klaster |
| 2 | _crataegus (radial sempurna, 268 edge bobot 1.0) | tanpa seed | **Kandidat kubu baru §2d** — sinyal koordinasi paling kuat di seluruh graf. Nama menunggu Pak |
| 3 | kandaabahlul (249 feeder) | KONTRA (2 isu: Dasco, Komdigi) | **KEPUTUSAN PAK #2** — lihat bawah |
| 4 | AFCensored + PaltiHutabarat | tanpa seed | Kandidat §2d |
| 5 | Opposite6888 + GusDikaOfficial | KONTRA (Komdigi) | **KEPUTUSAN PAK #2** |
| 6 | olaolelaoo + LambangDC5 | tanpa seed | Kandidat §2d |
| 7 | LambeSahamjja | **KONTRADIKSI**: seed DB bilang +0.8 pro, deck melabel kontra di isu Dasco | **KEPUTUSAN PAK #3** — kemungkinan amplifier campuran, bukan kubu partisan |
| 8 | Bambangmulyonoo + MichelAdam1515 | tanpa seed | Kandidat §2d |

## C. TIGA KEPUTUSAN YANG DIMINTA DARI PAK

1. **Hambalang vs Gerindra: satu kubu atau dua?** Keduanya mengitari tokoh yang sama (Prabowo). Kalau dipisah: Hambalang = jaringan personal, Gerindra = mesin partai — anchor beda. Kalau digabung: satu kubu "Gerindra/Hambalang", sisa slot palet bebas untuk kubu lain.
2. **Klaster kontra (kandaabahlul dkk.) masuk mana?** Kalau percakapan kontra-pemerintah itu diperkirakan berafiliasi PDIP → kubu PDIP. Kalau mereka gerakan sipil/oposisi non-partai → saran saya: kategori kubu "Oposisi Sipil" terpisah, atau biarkan tanpa kubu (hanya stance kontra) sampai bukti afiliasi muncul. Rekomendasi saya yang terakhir: JANGAN dipaksa masuk PDIP tanpa bukti interaksi ke akun resmi partai.
3. **Klaster-7 (LambeSahamjja): amplifier campuran.** Seed pro (deck penyadapan "ISTANA TETAPKAN... MAKAR") vs deck kontra (isu Dasco). Usulan: jangan dijadikan jangkar kubu apa pun; tandai `mixed_amplifier` dan biarkan stance per-isu yang bicara.

## D. Setelah 3 keputusan ini
Saya finalisasi camps.json (seed + anchors), importer jalan, fase 2 (skor computed feeder+jangkar) langsung menyala, dan warna kubu pertama muncul di graf.
