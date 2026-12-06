# PRD Update: Menyesuaikan Prototipe dengan Proposal TA

Dokumen ini adalah PRD lanjutan dari `PRD-Chatbot-RAG-Ekstraksi-Data.md`. Isinya hanya **perubahan** yang dibutuhkan agar kode sesuai dengan proposal "Prototipe Chatbot Agentic RAG Lokal untuk Layanan Informasi Akademik Sistem Informasi" (revisi pasca-sempro, Desember 2026).

Rujukan kode (KF, KN, US, UC) mengikuti Bab 3.4 proposal.

---

## 0. Aturan Kerja untuk AI (WAJIB DIBACA)

1. **Kerjakan satu tahap per sesi.** Jangan mengerjakan tahap berikutnya sebelum pengguna mengonfirmasi tahap sebelumnya selesai.
2. Di awal setiap tahap, tulis rencana singkat (langkah + cara verifikasi), lalu tunggu persetujuan bila ada keputusan yang belum jelas.
3. Ikuti `CLAUDE.md`: perubahan seminimal mungkin, ikuti gaya kode yang ada (nama fungsi/variabel Bahasa Indonesia, docstring Bahasa Indonesia), jangan refactor bagian yang tidak terkait.
4. Setiap tahap selesai bila: **(a)** semua kriteria penerimaan tahap terpenuhi, **(b)** `pytest` lulus (test lama + test baru), **(c)** ada ringkasan perubahan berisi file yang diubah.
5. Jangan mengubah `.env` milik pengguna. Perubahan konfigurasi ditulis di `.env.example` dan disebutkan di ringkasan.
6. Bagian bertanda **[TERBUKA]** belum diputuskan. Jangan mengarang isinya; tanyakan ke pengguna.

---

## 1. Kondisi Saat Ini (per 6 Desember 2026)

| Area | Sudah ada | Belum sesuai proposal |
|---|---|---|
| Tanya jawab | Chat tanpa login, sumber (dokumen, halaman, kutipan), penolakan di luar cakupan, riwayat hanya di memori tab | Kategori hanya TA/KP/Magang; mahasiswa tidak bisa memilih kategori |
| Agen | Tool `retrieve_dokumen` dan `cek_tenggat` + guard | **Tool cek kelayakan belum ada**; mode default masih `linier` |
| Pengelolaan dokumen | Login/logout, unggah, hapus (dengan `confirm()`) | Tidak ada input judul/kategori, kategori ditebak dari nama file, **dokumen tidak dikelompokkan per kategori**, tidak ada versi, tidak ada fitur ganti dokumen |
| Data | `aturan_tenggat.json` lengkap untuk Tabel 3.3 (tenggat) | `hari_libur` kosong; aturan kelayakan belum ada |
| Kualitas layanan | Rate limit 10/menit per IP | Tidak ada antrean (KN-06); pembersihan nomor halaman/header/footer baru sebagian |
| Evaluasi | Tabel `eval_log` | Tidak ada RAGAS, skrip MRR/Recall@k, mode LLM tanpa retrieval, uji beban, Cohen's kappa |

**Fitur di luar proposal yang tetap dipertahankan** (keputusan pengguna): superadmin & manajemen akun admin, kode akses chat (`CHAT_ACCESS_KEY`), unggah DOCX/TXT.

---

## 2. Keputusan Desain Bersama

- **Kategori dokumen** (satu sumber kebenaran, dipakai backend & frontend):
  `KATEGORI_DOKUMEN = ["TA", "KP", "Magang", "Insos", "Capstone"]`.
  Pilihan chat menambah satu opsi: `"Semua"` (tanpa filter kategori).
- **Kegiatan untuk alat cek tenggat & cek kelayakan** tetap hanya `TA`, `KP`, `Magang`.
- **Kategori di mode agentic ditentukan oleh pilihan mahasiswa, bukan ditebak LLM.** Kode yang menyuntikkan kategori ke `retrieve_dokumen`; argumen `kategori` dihapus dari skema tool.
- **Hasil alat dihitung dan diformat oleh kode** (pola yang sudah dipakai `cek_tenggat` + `format_hasil_tenggat`), agar angka tidak salah disalin LLM.
- **Aturan alat disimpan di file JSON terpisah dari kode** (proposal 3.4.1: parameter aturan diubah pengembang bila pedoman direvisi).

---

## 3. Tahapan Pengerjaan

Urutan dipilih berdasarkan ketergantungan: kategori di database harus ada sebelum UI admin, fitur ganti, dan filter chat.

### Tahap 1 — Kategori, Judul, dan Versi di Backend Dokumen
**Memenuhi:** KF-06, sebagian KF-07, KF-08 (fondasi). **Iterasi PXP:** 2.

Lingkup:
1. Tambah konstanta `KATEGORI_DOKUMEN` (lihat §2) di `config.py`.
2. Tabel `documents` ditambah kolom: `judul TEXT`, `kategori TEXT`, `versi INTEGER DEFAULT 1`, `tanggal_pembaruan TEXT`.
   Tambahkan migrasi ringan di `initialize_db()` (`ALTER TABLE ... ADD COLUMN` bila kolom belum ada) agar `data.db` lama tetap jalan.
3. `POST /api/admin/upload` menerima form `judul` (wajib, maks 200 karakter) dan `kategori` (wajib, harus salah satu `KATEGORI_DOKUMEN`). Nilai tidak valid → HTTP 400 dengan pesan Bahasa Indonesia.
4. `ingest_document()` menerima `kategori` dan `versi` dari pemanggil; metadata setiap chunk berisi `doc_id, source, kategori, versi, page_num, chunk_index`. Jalur unggah **tidak lagi** memakai `tebak_kategori()` (fungsi tetap ada karena dipakai `scripts/migrasi_kategori.py`).
5. `GET /api/admin/documents` mengembalikan `judul, kategori, versi, tanggal_pembaruan`.
6. Unggahan yang tidak menghasilkan teks (mis. PDF hasil pindaian) → HTTP 400 dengan pesan: "PDF tidak memiliki teks yang dapat diekstraksi (kemungkinan hasil pemindaian)." (bukan 500).

Kriteria penerimaan:
- Unggah dengan kategori `Insos` → semua chunk di ChromaDB punya `kategori="Insos"` dan `versi=1`.
- Unggah tanpa judul/kategori atau kategori `"Umum"` → 400.
- `data.db` lama (tanpa kolom baru) tetap bisa dibuka dan dibaca.
- Test baru: validasi form unggah, metadata chunk, migrasi kolom.

### Tahap 2 — Halaman Admin: Form Unggah dan Daftar per Kategori
**Memenuhi:** KF-06, KF-07, US-05, US-06. **Iterasi PXP:** 2.

Lingkup:
1. Form unggah di `admin.html`/`admin.js` ditambah input **Judul** dan pilihan **Kategori** (5 kategori). Tombol unggah nonaktif sebelum file, judul, dan kategori terisi.
2. Daftar dokumen **dikelompokkan per kategori** (satu bagian per kategori, urutan sesuai `KATEGORI_DOKUMEN`), kategori kosong ditampilkan dengan teks "Belum ada dokumen".
3. Setiap baris menampilkan judul, nama file, versi, tanggal pembaruan, jumlah chunk, dan tombol aksi.
4. Kartu statistik ditambah jumlah dokumen per kategori (boleh sederhana).

Kriteria penerimaan:
- Dokumen KP muncul di bagian KP, bukan bercampur.
- Unggah tanpa judul/kategori tidak bisa dikirim dari UI.
- Uji manual (black-box) dicatat di ringkasan tahap: unggah PDF valid, PDF pindaian, form kosong.

### Tahap 3 — Ganti Dokumen dengan Versi Terbaru
**Memenuhi:** KF-08, KF-09, US-07, US-08, UC-9, UC-10, UC-11. **Iterasi PXP:** 2.

Lingkup:
1. Endpoint baru `PUT /api/admin/documents/{doc_id}` (file, judul opsional). Kategori tidak berubah saat ganti.
2. Urutan aman: indeks file baru dulu dengan `versi = versi_lama + 1` → bila berhasil, hapus vektor versi lama (berdasarkan `doc_id` + `versi`) dan file lama → perbarui record SQLite. Bila indeks baru gagal, dokumen lama **tidak berubah**.
3. `doc_id` tetap sama agar riwayat dokumen terlacak.
4. UI: tombol **Ganti** di setiap baris; dialog konfirmasi berisi nama dokumen, versi lama → versi baru. Pembatalan tidak mengubah apa pun. Hapus dokumen memakai dialog yang sama gayanya (boleh tetap `confirm()` bila lebih sederhana).

Kriteria penerimaan:
- Setelah ganti, `retrieve()` tidak pernah mengembalikan chunk dengan versi lama.
- Ganti dengan file rusak/tanpa teks → 400, versi dan chunk lama masih utuh.
- Test baru: ganti sukses, ganti gagal, hapus menghapus semua versi.

### Tahap 4 — Mahasiswa Memilih Kategori Sebelum Bertanya
**Memenuhi:** KF-10, US-12, UC-12, KF-01 (cakupan Insos & Capstone). **Iterasi PXP:** 1.

Lingkup:
1. `ChatRequest` ditambah `kategori: Literal["TA","KP","Magang","Insos","Capstone","Semua"]` (wajib).
2. Mode linier: `retrieve(..., kategori=None if "Semua" else kategori)`.
3. Mode agentic: kategori pilihan diteruskan ke `jalankan_agen()` dan disuntikkan ke `retrieve_dokumen` oleh kode; argumen `kategori` dihapus dari `RetrieveDokumenInput`.
4. System prompt (`generator.py` dan `agent.py`) diperbarui: cakupan menjadi TA, KP, Magang, Inovasi Sosial (Insos), dan Capstone; sebutkan kategori yang sedang dipilih.
5. UI chat: pilihan kategori (6 opsi) tampil sebelum pesan pertama bisa dikirim. Mengganti kategori di tengah percakapan **mengosongkan riwayat** dan menampilkan pemberitahuan singkat.
6. `eval_log` mencatat kategori yang dipakai.

Kriteria penerimaan:
- Kategori `KP` → semua `hasil_retrieval` berkategori KP (di kedua mode).
- Kategori `Semua` → retrieval tanpa filter.
- Pertanyaan Insos/Capstone tidak lagi ditolak sebagai di luar cakupan bila dokumennya ada.
- Test baru: filter per kategori di mode linier & agentic, validasi nilai kategori.

> Catatan sinkronisasi proposal: opsi **"Semua"** bertentangan dengan Batasan Rancangan butir "setiap pertanyaan dijawab dalam lingkup satu kategori dokumen yang dipilih mahasiswa". Pengguna perlu memperbarui butir itu (dan KF-10/US-12) di proposal/laporan, atau opsi ini dicatat sebagai pengembangan.

### Tahap 5 — Tool Cek Kelayakan
**Memenuhi:** KF-04, US-10, UC-4, US-11. **Iterasi PXP:** 3.

Lingkup:
1. File baru `aturan_kelayakan.json` (pola sama dengan `aturan_tenggat.json`):
   - **TA**: `sks_lulus >= 120`; mata kuliah prasyarat lulus minimal C (lihat [TERBUKA] di bawah).
   - **KP**: `sks_lulus >= 72` (saat pengajuan dan sebelum berangkat ke mitra).
   - **Magang**: `semester >= 4`, `sks_lulus >= 60`, `ipk >= 3.00`.
   - Setiap kegiatan menyimpan `sumber` (nama panduan).
2. Modul baru `rag/kelayakan.py`: `muat_aturan_kelayakan()`, `cek_kelayakan(kegiatan, data)` → `{status: "layak"|"belum_layak"|"data_kurang", syarat_terpenuhi, syarat_belum, data_yang_kurang, sumber, disclaimer}`; `format_hasil_kelayakan()`.
3. Tool `cek_kelayakan` di `rag/tools.py` (masuk `SEMUA_TOOL`). Input yang belum disebut mahasiswa boleh kosong; bila data kurang, agen **menanyakan** data yang kurang, bukan menebak.
4. Guard di `agent.py`: hasil cek kelayakan yang berhasil ditulis oleh kode (seperti tenggat).
5. Disclaimer sama dengan cek tenggat ("pemeriksaan mandiri, bukan keputusan resmi program studi").

**[TERBUKA] Mata kuliah prasyarat TA.** Daftar resmi belum diketahui dan tidak tercantum di panduan. Usulan sementara: aturan menyimpan `mata_kuliah_prasyarat: []`; selama daftar kosong, alat meminta mahasiswa menyatakan sendiri (`prasyarat_lulus: true/false`) dan hasilnya diberi catatan agar daftar prasyarat dikonfirmasi ke dosen. Konfirmasi dulu ke pengguna sebelum diimplementasikan.

Kriteria penerimaan (uji nilai batas sesuai proposal 3.3.9):
- TA: 119 SKS → belum layak; 120 → layak (bila prasyarat terpenuhi).
- KP: 71 → belum layak; 72 → layak.
- Magang: semester 3 / 59 SKS / IPK 2,99 masing-masing → belum layak dengan syarat yang disebut; semester 4, 60 SKS, IPK 3,00 → layak.
- Data kurang → status `data_kurang` dan agen bertanya.
- Insos/Capstone → alat menolak dengan pesan bahwa alat hanya untuk TA, KP, dan Magang.

### Tahap 6 — Konfigurasi, Antrean, dan Pembersihan Teks
**Memenuhi:** KN-06, 3.4.5, Batasan Rancangan butir 1. **Iterasi PXP:** 1/3.

Lingkup:
1. `.env.example`: `LLM_MODEL=qwen3.5:9b`, `RETRIEVAL_MODE=agentic` sebagai mode utama prototipe (mode `linier` tetap ada sebagai pembanding evaluasi).
2. Antrean: batasi jumlah pemanggilan LLM yang berjalan bersamaan dengan `threading.Semaphore` (nilai dari `.env`, default 1). Permintaan yang menunggu mendapat event SSE `status` "Menunggu antrean...". Tidak ada permintaan yang gagal hanya karena sedang ramai.
3. Pesan status SSE di mode agentic diganti menjadi netral ("Memproses pertanyaan..."), karena agen belum tentu memanggil retrieval.
4. Pembersihan teks di `parser.py`: buang baris yang hanya berisi nomor halaman, dan baris header/footer yang berulang di lebih dari separuh halaman dokumen.

Kriteria penerimaan:
- 3 permintaan bersamaan dengan semaphore 1 → ketiganya selesai berurutan tanpa error.
- Test parser: baris "12" dan header berulang terbuang, isi tabel tidak ikut terbuang.

**[TERBUKA] Data `hari_libur`** di `aturan_tenggat.json` diisi pengguna (daftar tanggal libur nasional/cuti bersama 2026–2027). AI tidak boleh mengarang tanggal libur.

### Tahap 7 — Perangkat Evaluasi
**Memenuhi:** proposal 3.3.11. Dikerjakan setelah tahap 1–6.

Lingkup:
1. **Format soal uji** `evaluasi/soal_uji.json`: `id_pertanyaan, jenis (informatif|kondisional|luar_cakupan), kategori, pertanyaan, jawaban_acuan, dokumen_acuan, halaman_acuan, alat_diharapkan`. Isi soal disusun pengguna (60 soal).
2. **Mode pembanding** `RETRIEVAL_MODE=tanpa_retrieval`: LLM yang sama menjawab tanpa konteks.
3. `evaluasi/jalankan_soal.py`: kirim semua soal ke satu mode, simpan jawaban, sumber, alat yang dipanggil, dan latensi ke `evaluasi/hasil_<mode>.json`.
4. `evaluasi/hitung_retrieval.py`: MRR dan Recall@1/3/5 (chunk relevan = berasal dari `halaman_acuan` pada `dokumen_acuan`; soal luar cakupan tidak dihitung) + ketepatan pemilihan alat.
5. `evaluasi/hitung_ragas.py`: context relevance, faithfulness, answer relevance dengan LLM penilai `deepseek-r1:14b` dan embedding BGE-M3 via Ollama (lokal).
6. `evaluasi/hitung_kappa.py`: membaca lembar penilaian manual dua penilai (akurasi & halusinasi, biner) → Cohen's kappa.
7. `evaluasi/uji_beban.py`: latensi pada 1, 5, dan 10 pengguna bersamaan.

Kriteria penerimaan:
- Semua skrip berjalan pada 3 soal contoh dan menghasilkan file keluaran.
- Rumus MRR/Recall@k/kappa diuji dengan data kecil yang hasilnya diketahui.
- RAGAS ditambahkan ke `requirements.txt` dengan versi yang terpasang dicatat.

---

## 4. Ringkasan Pemetaan ke Proposal

| Kebutuhan proposal | Tahap |
|---|---|
| KF-04 Cek kelayakan | 5 |
| KF-06 Unggah + judul + kategori | 1, 2 |
| KF-07 Daftar dokumen (kategori, versi, tanggal) | 1, 2 |
| KF-08 Ganti dokumen + konfirmasi | 3 |
| KF-10 Pilih kategori sebelum bertanya | 4 |
| Cakupan Insos & Capstone | 1, 4 |
| KN-04 Penolakan PDF pindaian | 1 |
| KN-06 Antrean | 6 |
| Pembersihan teks (3.4.5) | 6 |
| Model qwen3.5:9b, mode agentic | 6 |
| Evaluasi sistem (3.3.11) | 7 |

## 5. Daftar Hal Terbuka

1. Daftar mata kuliah prasyarat TA (Tahap 5).
2. Daftar `hari_libur` 2026–2027 (Tahap 6).
3. Opsi "Semua" kategori perlu diselaraskan dengan Batasan Rancangan proposal (Tahap 4).
4. Unggah DOCX/TXT tetap ada di kode, sedangkan KN-04 proposal menulis hanya PDF: perlu dicatat di laporan sebagai fitur tambahan atau dinonaktifkan nanti.
5. `CATATAN_PERBAIKAN.md` poin 1 (penjelasan LLM terbuang pada jawaban tenggat, opsi B vs C) belum diputuskan; keputusan yang sama berlaku untuk jawaban cek kelayakan di Tahap 5.
