# PRD Lanjutan: Penyesuaian Akhir, Evaluasi, dan Deploy UAT

Lanjutan dari `PRD-Update-Sesuai-Proposal.md` (Tahap 1–6 di dokumen itu sudah ada di kode). Dokumen ini **menggantikan Tahap 7** di sana dan menambahkan perubahan proposal per 26 Desember 2026.

Rujukan KF, KN, US, dan nomor subbab mengikuti Google Doc "Proposal TA Prototipe". Evaluasi sistem sekarang berada di subbab **3.3.8** (dulu 3.3.11).

---

## 0. Aturan Kerja untuk AI (WAJIB DIBACA)

1. **Kerjakan satu tahap per sesi.** Jangan lanjut sebelum pengguna mengonfirmasi tahap sebelumnya selesai.
2. Ikuti `CLAUDE.md`: perubahan seminimal mungkin, gaya kode yang ada, nama dan docstring berbahasa Indonesia, tanpa refactor yang tidak terkait.
3. Tahap selesai bila semua kriteria penerimaan terpenuhi, `python -m pytest` lulus, dan ada ringkasan file yang diubah.
4. Jangan mengubah `.env` milik pengguna. Tulis perubahan di `.env.example` dan sebutkan di ringkasan.
5. Bagian **[TERBUKA]** belum diputuskan. Tanyakan, jangan mengarang isinya.
6. Jangan mengarang soal uji, jawaban acuan, tanggal libur, atau daftar mata kuliah prasyarat.
7. Perbarui `README.md` dan `GUARDRAIL.md` hanya pada bagian yang menjadi salah akibat tahap yang dikerjakan.

---

## 1. Ringkasan Tahap

| Tahap | Isi | Memenuhi | Kapan |
|---|---|---|---|
| 8 | Hanya PDF, nama "IS Capstone" | KN-04, US-05, KF-06 | Sekarang |
| 9 | Alat cek hanya di TA, KP, Magang | KF-03, KF-04, 3.4.1, 1.4 butir 11 | Sekarang |
| 10 | Guard hasil kosong, nilai *k* dikunci | KN-02, US-03, 3.3.5 | Sekarang |
| 11 | Percobaan *chunk*, *overlap*, *k* | 3.3.5, 3.4.5 | Setelah 8–10 dan dokumen lengkap |
| 12 | Soal uji dan penjalan tiga sistem | 3.3.8 | Setelah konfigurasi 11 ditetapkan |
| 13 | Skrip metrik dan uji beban | 3.3.8 | Setelah 12 |
| 14 | Kesiapan deploy UAT | 1.4 butir 3 dan 13, 3.3.9, KN-06 | Setelah rencana deploy pasti |

### Dikerjakan pengguna, bukan AI

- [ ] Commit perubahan yang belum tersimpan (fitur pilih model: 6 file dan `tests/test_model.py`).
- [ ] Tambahkan `RETRIEVAL_MODE=agentic` ke `.env`. Tanpa baris ini sistem memakai `linier` dan alat cek tidak pernah dipanggil.
- [ ] Unggah Panduan Kerja Praktik ITK 2025 dan Panduan Magang Keprofesian ITK 2025.
- [ ] Hapus "Pedoman Pelaksanaan Tugas Akhir ITK 2025" lewat halaman admin. **Diputuskan 27 Desember 2026:** isinya bertentangan dengan Panduan TA SI 2026 (sidang maks. 52 vs 45 minggu; prasyarat min. D vs C), dan proposal 3.5 hanya memakai Panduan SI.
- [ ] Isi `hari_libur` di `aturan_tenggat.json`.

---

## 2. Tahap 8: Hanya PDF dan Nama "IS Capstone"

**Lingkup**

1. `_nama_dan_ekstensi()` di `backend/main.py` hanya menerima `.pdf`. Berlaku untuk unggah dan ganti dokumen karena keduanya memakai fungsi ini. Pesan: "Hanya berkas PDF yang diterima."
2. Berkas berekstensi `.pdf` yang isinya bukan PDF ditolak dengan HTTP 400, bukan 500. Cukup periksa penanda `%PDF-` di awal berkas.
3. `frontend/admin.html` dan `frontend/js/admin.js`: atribut `accept`, dua pemeriksaan ekstensi, dan teks petunjuk disesuaikan. Petunjuk sekarang menulis "Maks. 200MB", padahal batas di backend 50 MB; samakan menjadi 50 MB.
4. `parse_docx` dan `parse_txt` di `rag/parser.py` **dibiarkan**. Yang dimatikan hanya pintu masuknya.
5. Nilai kategori `"Capstone"` di `KATEGORI_DOKUMEN` menjadi `"IS Capstone"`, begitu juga teks prompt dan pesan penolakan di `generator.py`, `agent.py`, dan `tools.py`.
6. Tiga kartu contoh pertanyaan di `frontend/index.html` diganti pertanyaan yang sesuai layanan. Contoh sekarang ("Apa metodologi yang digunakan dalam dokumen?") tidak cocok untuk pedoman akademik.

**Migrasi data:** dokumen Capstone yang ada masih berkategori `"Capstone"`. Karena hanya satu dokumen, pengguna cukup **menghapus lalu mengunggahnya kembali**. Tidak perlu skrip migrasi.

**Kriteria penerimaan**

- Unggah `.docx`, `.txt`, dan `.docx` yang diganti nama menjadi `.pdf` → 400 dengan pesan Bahasa Indonesia, tidak ada berkas tersisa di `uploaded_docs/`.
- Ganti dokumen dengan berkas non-PDF → 400 dan versi lama utuh.
- `/api/health` mengembalikan `["TA","KP","Magang","Insos","IS Capstone","Semua"]`.
- Test yang memakai nilai `"Capstone"` diperbarui.

---

## 3. Tahap 9: Alat Cek Hanya di TA, KP, dan Magang

**Masalah:** `daftar_tool(kategori)` selalu memberikan ketiga tool, apa pun kategori yang dipilih.

**Aturan**

| Kategori dipilih | Tool yang diberikan ke agen |
|---|---|
| TA, KP, Magang | `retrieve_dokumen`, `cek_tenggat`, `cek_kelayakan` |
| Insos, IS Capstone, Semua | `retrieve_dokumen` saja |

**Lingkup**

1. Konstanta `KATEGORI_ALAT = ["TA", "KP", "Magang"]` di `config.py`; `daftar_tool()` memakainya. Pembatasan ditegakkan kode, bukan prompt.
2. `SYSTEM_PROMPT_AGEN` disusun sesuai tool yang tersedia. Prompt tidak boleh menyebut alat yang tidak diberikan.
3. Teks tetap `ARAHAN_KATEGORI`: "Untuk menghitung tenggat atau memeriksa kelayakan, silakan pilih kategori TA, KP, atau Magang terlebih dahulu." Di kategori tanpa alat, agen membalas teks ini bila mahasiswa meminta perhitungan tenggat atau pemeriksaan kelayakan untuk kondisinya sendiri.
4. `terapkan_guard()` meloloskan `ARAHAN_KATEGORI` seperti `PENOLAKAN_STANDAR`. Tanpa ini, guard menggantinya dengan penolakan karena tidak ada tool yang dipanggil.
5. Pertanyaan informatif seperti "Apa syarat mengambil TA?" di "Semua" tetap dijawab lewat `retrieve_dokumen`.
6. `scripts/uji_pemilihan_tool.py`: kasus 5–8 memakai kategori `None` (Semua), sehingga akan gagal setelah tahap ini. Ganti ke kategori yang sesuai, tambah kasus `cek_kelayakan`, dan tambah kasus tenggat di "Semua" yang harus berakhir dengan arahan.

7. **Kegiatan harus sama dengan kategori (diputuskan 27 Desember 2026).** Bila mahasiswa memilih KP tetapi meminta tenggat atau kelayakan TA, alat tidak menghitung dan mahasiswa diarahkan mengganti kategori.
   - Argumen `kegiatan` **tetap ada** di skema `cek_tenggat` dan `cek_kelayakan`, lalu dibandingkan oleh kode dengan kategori yang dipilih. Jangan menghapusnya dan mengisi otomatis dari kategori: pertanyaan tentang TA di kategori KP akan dihitung memakai aturan KP dan hasilnya salah.
   - Bila berbeda, jawaban akhir ditulis kode: "Pertanyaan ini terkait {kegiatan}. Silakan ganti kategori ke {kegiatan} untuk memeriksanya." Guard meloloskannya dengan `guard_aktif = False`.
   - Kegiatan di luar TA, KP, dan Magang tetap memakai pesan `tidak_didukung` yang sudah ada.

**Kriteria penerimaan**

- Test: isi `daftar_tool()` sesuai tabel untuk keenam pilihan.
- Test: `ARAHAN_KATEGORI` lolos guard dengan `guard_aktif = False`.
- Test: kategori KP dengan `kegiatan="TA"` → jawaban arahan ganti kategori, tanpa tanggal atau status kelayakan, untuk kedua alat.
- Test: kategori KP dengan `kegiatan="KP"` → hasil alat seperti sekarang.
- Uji manual dengan Ollama: "Seminar proposal saya 2 Maret 2026, kapan paling cepat sidang?" dijawab hasil alat di TA dan dijawab arahan di "Semua".

---

## 4. Tahap 10: Guard Hasil Kosong dan Nilai k Dikunci

**Masalah**

- Bila `retrieve_dokumen` dipanggil tetapi hasilnya kosong, `terapkan_guard()` tetap meloloskan teks LLM. Jawaban karangan bisa sampai ke mahasiswa.
- LLM boleh mengisi `k` 1–20, sedangkan proposal menetapkan *k* 3 atau 5 dari percobaan. Selain itu `top_k` dari permintaan diabaikan di mode agentic.

**Lingkup**

1. Bila `retrieve_dokumen` dipanggil, seluruh hasilnya kosong, dan tidak ada alat cek yang berhasil → jawaban menjadi `TIDAK_DITEMUKAN`. `guard_aktif = True` hanya bila teks LLM berbeda dari itu.
2. Argumen `k` dihapus dari `RetrieveDokumenInput`. Nilai *k* diteruskan `query_rag` → `jalankan_agen` → `buat_retrieve_dokumen`, sehingga kedua mode memakai nilai yang sama.
3. Mode linier tidak diubah karena berperan sebagai pembanding.

**Kriteria penerimaan**

- Test: retrieval kosong dengan jawaban karangan → `TIDAK_DITEMUKAN`, `guard_aktif = True`.
- Test: dua panggilan, satu kosong dan satu berisi → jawaban LLM diloloskan.
- Test: skema tool hanya berisi `query`; `top_k=3` menghasilkan paling banyak 3 potongan per panggilan di kedua mode.

---

## 5. Tahap 11: Percobaan Konfigurasi RAG

**Tujuan:** menetapkan ukuran *chunk*, *overlap*, dan *k* berdasarkan data (3.3.5). Nilai sekarang (600/100/5) masih tebakan awal.

> **Penting:** percobaan memakai soal **terpisah** dari 60 soal uji. Kalau konfigurasi dipilih memakai soal uji yang sama, hasil evaluasi akhir menjadi terlalu optimistis dan mudah dipertanyakan penguji.

**Lingkup**

1. `evaluasi/soal_percobaan.json`, disusun pengguna. Usulan 15–20 soal informatif yang mencakup kelima kategori, dengan format sama seperti §6.
2. `evaluasi/percobaan_rag.py`: untuk setiap konfigurasi, indeks semua PDF ke koleksi ChromaDB **sementara**, lalu hitung MRR dan Recall@3/5. Koleksi `rag_documents` tidak boleh tersentuh.
3. Catat juga jarak cosine potongan relevan dan jarak hasil untuk pertanyaan di luar cakupan, sebagai dasar menetapkan `RELEVANCE_MAX_DISTANCE` (sekarang 0,50).
4. Keluaran `evaluasi/hasil_percobaan_rag.csv`, satu baris per konfigurasi.

**[TERBUKA]** Kombinasi yang dicoba. Usulan: *chunk* 400, 600, 800 karakter × *overlap* 50, 100 = 6 konfigurasi, masing-masing dinilai pada *k* = 3 dan 5.

**Kriteria penerimaan**

- Jumlah potongan di `rag_documents` sama sebelum dan sesudah skrip berjalan.
- Konfigurasi terpilih ditulis ke `.env.example`, lalu semua dokumen diunggah ulang lewat halaman admin.

---

## 6. Tahap 12: Soal Uji dan Penjalan Tiga Sistem

### 6.1 Format `evaluasi/soal_uji.json`

| Field | Isi |
|---|---|
| `id_pertanyaan` | mis. `TA-01` |
| `jenis` | `informatif`, `kondisional`, `luar_cakupan` |
| `kategori` | kategori yang dipilih saat bertanya |
| `pertanyaan`, `jawaban_acuan` | teks |
| `dokumen_acuan`, `halaman_acuan` | nama berkas dan daftar halaman; kosong untuk luar cakupan |
| `alat_diharapkan` | `retrieve_dokumen`, `cek_tenggat`, `cek_kelayakan`, atau `null` |

`halaman_acuan` memakai **urutan halaman PDF** (halaman pertama berkas = 1), bukan nomor yang tercetak, karena itulah yang disimpan di metadata `page_num`.

**Komposisi wajib (60 soal):** informatif 40 (12 TA, 8 KP, 8 Magang, 6 Insos, 6 IS Capstone), kondisional 12 (6 tenggat, 6 kelayakan), luar cakupan 8. Skrip berhenti dengan pesan jelas bila komposisi tidak cocok. Isi soal disusun pengguna dan divalidasi dosen pembimbing serta administrator.

### 6.2 Tiga sistem yang dibandingkan

| Sistem | Soal dijalankan | Jumlah |
|---|---|---|
| Prototipe (`agentic`) | Semua | 60 |
| RAG linier (`linier`) | Informatif dan kondisional | 52 |
| LLM tanpa retrieval (`tanpa_retrieval`) | Semua | 60 |

1. `query_rag(mode="tanpa_retrieval")`: model dan parameter sama, tanpa konteks. Aturan penolakan di luar cakupan tetap ada di prompt supaya 8 soal luar cakupan dinilai adil. Mode ini **hanya argumen fungsi** untuk evaluasi, bukan nilai `RETRIEVAL_MODE` yang sah untuk server.
2. `evaluasi/jalankan_soal.py --mode <mode>` menulis `evaluasi/hasil_<mode>.json`: jawaban, konteks lengkap, alat yang dipanggil, `guard_aktif`, dan latensi.
3. Setiap berkas hasil mencatat model, *chunk*, *overlap*, *k*, ambang jarak, dan waktu. Skrip berhenti bila model aktif bukan `qwen3.5:9b`, karena admin dapat mengganti model dari dashboard.
4. Skrip dapat dilanjutkan bila terputus: soal yang sudah berhasil tidak dijalankan ulang.
5. Setiap soal dijalankan tanpa riwayat percakapan.

**Kriteria penerimaan:** ketiga mode berjalan pada 3 soal contoh, dan menghentikan lalu menjalankan ulang tidak menggandakan hasil.

---

## 7. Tahap 13: Skrip Metrik dan Uji Beban

Dependensi evaluasi ditulis di `requirements-evaluasi.txt` supaya aplikasi utama tidak ikut terbebani.

| Skrip | Keluaran | Target proposal |
|---|---|---|
| `hitung_retrieval.py` | MRR, Recall@1/3/5 pada 52 soal dalam cakupan | MRR 0,5; Recall@5 0,70 |
| `hitung_alat.py` | Ketepatan pemilihan alat, longgar dan ketat | 90% |
| `buat_lembar_nilai.py` | Lembar CSV untuk dua penilai | – |
| `hitung_penilaian.py` | Akurasi, halusinasi, Cohen's kappa | Akurasi 80%; halusinasi maks. 10%; kappa 0,61 |
| `hitung_ragas.py` | Context relevance, faithfulness, answer relevance | Dilaporkan tanpa target |
| `uji_beban.py` | Latensi pada 1, 5, dan 10 pengguna bersamaan | Dilaporkan tanpa target |

**Ketentuan**

1. **Retrieval** dihitung dengan memanggil `retrieve()` langsung memakai teks soal, kategori soal, dan `top_k=5`. Hasilnya tidak dipengaruhi cara LLM menulis ulang pertanyaan.
2. **Lembar nilai** menyamarkan nama sistem dan mengacak urutan, supaya penilai tidak tahu jawaban berasal dari sistem mana. Kunci pengacakan disimpan di berkas terpisah. Total 172 jawaban (60 + 52 + 60) per penilai.
3. **Penilaian** biner dengan dua kolom: `benar` dan `halusinasi`. Kappa dihitung per kolom dari nilai awal, sebelum diskusi. Bila kappa tidak terdefinisi (kedua penilai memberi satu nilai yang sama untuk semua), tampilkan persentase kesepakatan dan jelaskan, bukan error.
4. **RAGAS** memakai penilai `deepseek-r1:14b` dan embedding `bge-m3` lewat Ollama, dijalankan setelah semua jawaban terkumpul. Periksa nama metrik di dokumentasi versi yang dipasang. Model ini menulis proses berpikir sebelum jawaban dan dapat mengganggu pembacaan keluaran, jadi uji pada 3 soal dulu dan laporkan jumlah soal yang gagal dinilai.
5. **Answer relevance** juga dihitung untuk LLM tanpa retrieval. Metrik yang butuh konteks tidak dihitung untuk sistem itu.
6. **Uji beban** lewat HTTP ke `/api/chat`, mencatat waktu antre, latensi total, jumlah gagal, dan pemakaian VRAM. Data VRAM dan latensi dipakai untuk pembahasan kekurangan perangkat keras di Bab 4.

**Kriteria penerimaan**

- MRR, Recall@k, dan kappa diuji dengan data kecil yang hasilnya sudah dihitung manual.
- Semua skrip berjalan pada 3 soal contoh.
- Tidak ada permintaan yang gagal pada uji 10 pengguna.

---

## 8. Tahap 14: Kesiapan Deploy UAT

**Status:** rencana memakai PC kampus dengan Cloudflare Tunnel masih dibahas dengan dosen. Jangan dikerjakan sebelum pengguna memastikan.

Pada rencana ini antarmuka, FastAPI, dan Ollama berada di satu PC, sehingga frontend tetap dilayani FastAPI dan `API_BASE` tetap kosong.

**Lingkup kode**

1. **Heartbeat SSE.** Di mode agentic, server diam sampai jawaban selesai. Pada uji sebelumnya rata-rata 44 detik dan satu soal 104 detik, belum termasuk antrean. Koneksi yang diam terlalu lama berisiko diputus tunnel. Kirim baris komentar SSE (`: ping`) tiap 15 detik selama menunggu antrean dan agen. Uji lewat tunnel sungguhan.
2. **Batas permintaan.** Mahasiswa di Wi-Fi kampus dapat terlihat sebagai satu IP, sehingga batas 10 per menit bisa menolak pengguna yang sah dan bertentangan dengan KN-06. Naikkan `RATE_LIMIT_CHAT_PER_MINUTE` lewat `.env`; tidak perlu kode baru. Nilainya ditetapkan dari hasil uji beban.

**Daftar periksa sebelum UAT**

- [ ] Password admin bawaan `admin123` sudah diganti.
- [ ] `ALLOWED_ORIGINS` diisi domain yang dipakai; `SERVER_HOST` tetap `127.0.0.1`.
- [ ] Aplikasi, Ollama, dan tunnel menyala otomatis setelah PC dimulai ulang.
- [ ] Mode tidur dan restart otomatis Windows dimatikan selama UAT.
- [ ] `data.db`, `chroma_db/`, dan `uploaded_docs/` sudah dicadangkan.
- [ ] Model aktif `qwen3.5:9b` dan `RETRIEVAL_MODE=agentic`.
- [ ] Dicoba dari jaringan luar kampus dan dari ponsel.

---

## 9. Daftar Hal Terbuka

| No | Hal | Usulan | Menghambat |
|---|---|---|---|
| 1 | Kombinasi *chunk* dan *overlap* | 3 × 2 konfigurasi | Tahap 11 |
| 2 | Definisi Recall@k: per halaman acuan atau per potongan | Per halaman acuan. Cocokkan dulu dengan definisi Yafie dkk. (2026), karena target 0,70 berasal dari sana | Tahap 11, 13 |
| 3 | Ketepatan alat 90% dinilai longgar atau ketat | Longgar sebagai angka utama, keduanya dilaporkan. Tetapkan sebelum evaluasi | Tahap 13 |
| 4 | RAGAS untuk soal kondisional yang dijawab alat tanpa konteks dokumen | Hitung RAGAS pada soal informatif saja dan jelaskan di laporan | Tahap 13 |
| 5 | Kategori untuk 8 soal luar cakupan | "Semua" | Tahap 12 |
| 6 | Penjelasan LLM terbuang pada jawaban alat (`CATATAN_PERBAIKAN.md` nomor 1) | Opsi B: kode menempelkan kutipan teratas | Tidak ada |
| 7 | Daftar mata kuliah prasyarat TA dan `hari_libur` | Diisi pengguna | Ketepatan hasil alat |
| 8 | Tempat deploy dan domain | Menunggu dosen | Tahap 14 |

---

## 10. Di Luar Lingkup

Integrasi SIAKAD, sinkronisasi dokumen otomatis, fitur admin mengubah parameter aturan, OCR, dan model cloud. Superadmin, kode akses chat, dan pilihan model oleh admin tetap dipertahankan tanpa perubahan.
