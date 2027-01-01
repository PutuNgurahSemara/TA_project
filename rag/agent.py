"""
agent.py — Mode agentic: LLM memilih tool (retrieve_dokumen, cek_tenggat, cek_kelayakan) lewat
langchain.agents.create_agent, lalu jawabannya diperiksa oleh guard deterministik.

Alat cek hanya tersedia di kategori KATEGORI_ALAT (lihat daftar_tool); di kategori lain agen
mengarahkan mahasiswa dengan ARAHAN_KATEGORI. Permintaan tenggat yang memuat tanggal lengkap
diarahkan langsung oleh kode (minta_hitung_tenggat) karena LLM tidak selalu mematuhinya.

Aturan guard (berlaku hanya di mode agentic):
  - Alat cek dipanggil untuk kegiatan di luar kategori yang dipilih → jawaban HANYA pesan ganti
                                                 kategori, walaupun ada hasil lain (LLM bisa mencoba
                                                 ulang dengan kegiatan yang salah).
  - cek_tenggat berhasil (hasil tanpa "error") → jawaban LLM DIGANTI teks hasil tenggat yang
                                                 disusun kode (format_hasil_tenggat), agar tanggal
                                                 tidak salah disalin ulang oleh LLM.
  - cek_kelayakan berhasil (hasil tanpa "error") → sama: jawaban ditulis kode (format_hasil_kelayakan),
                                                 termasuk pertanyaan data yang kurang dan pesan
                                                 "hanya untuk TA, KP, Magang".
  - Ada panggilan retrieve_dokumen, semua hasilnya kosong → jawaban diganti TIDAK_DITEMUKAN, kecuali
                                                 LLM menolak dengan PENOLAKAN_STANDAR.
  - Ada panggilan retrieve_dokumen yang berisi → jawaban diloloskan.
  - Tidak ada tool yang berhasil dipakai     → hanya boleh berupa:
        * penolakan  : mengandung PENOLAKAN_STANDAR,
        * arahan     : mengandung ARAHAN_KATEGORI,
        * klarifikasi: ≤ 250 karakter, mengandung "?", dan tanpa angka
                       (isi pedoman hampir selalu memuat angka: minggu, SKS, halaman),
        * sapaan     : ≤ 150 karakter dan mengandung kata sapaan.
    Selain itu jawaban diganti PENOLAKAN_STANDAR (guard_aktif = True).
"""

import json
import re
from typing import Any, Optional

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from config import KATEGORI_ALAT, TOP_K
from rag.generator import (
    CAKUPAN,
    PENOLAKAN_STANDAR,
    TIDAK_DITEMUKAN,
    get_llm,
    instruksi_magang,
    keterangan_kategori,
    riwayat_ke_messages,
)
from rag.kelayakan import format_hasil_kelayakan
from rag.retriever import kenali_jenis
from rag.tenggat import format_hasil_tenggat
from rag.tools import daftar_tool

BATAS_LANGKAH = 12  # recursion_limit LangGraph, mencegah agen berputar tanpa henti
MAKS_KLARIFIKASI = 250
MAKS_SAPAAN = 150
_POLA_SAPAAN = re.compile(
    r"\b(halo|hai|hi|hello|selamat (pagi|siang|sore|malam)|terima kasih|sama-sama|salam)\b",
    re.IGNORECASE,
)

ARAHAN_KATEGORI = (
    "Untuk menghitung tenggat atau memeriksa kelayakan, silakan pilih kategori TA, KP, "
    "atau Magang terlebih dahulu."
)

_POLA_TANGGAL = re.compile(
    r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}"
    r"|\d{1,2}\s+(jan|feb|mar|apr|mei|jun|jul|agu|ags|sep|okt|nov|des)[a-z]*\.?\s+\d{4})\b",
    re.IGNORECASE,
)
_POLA_TENGGAT = re.compile(
    r"\b(kapan|batas(nya)?|tenggat(nya)?|deadline|paling (cepat|lambat)|terakhir)\b", re.IGNORECASE
)

# Dipakai di kategori yang memiliki alat cek (KATEGORI_ALAT)
SYSTEM_PROMPT_AGEN = f"""Kamu adalah asisten AI untuk mahasiswa tentang {CAKUPAN}.

TOOL:
- retrieve_dokumen: WAJIB dipanggil untuk setiap pertanyaan informasi umum tentang TA, KP, Magang, Insos, atau IS Capstone. Kategori dokumen sudah ditentukan oleh pilihan mahasiswa.
- cek_tenggat: dipanggil untuk menghitung tenggat bila mahasiswa sudah menyebutkan tanggal acuannya.
- cek_kelayakan: dipanggil bila mahasiswa menanyakan apakah ia sudah memenuhi syarat/layak mengikuti TA, KP, atau Magang. Isi hanya data yang ia sebutkan.
- Argumen kegiatan pada cek_tenggat dan cek_kelayakan diisi sesuai kegiatan yang DITANYAKAN mahasiswa, walaupun berbeda dari kategori yang dipilih. Tetap panggil tool-nya; jangan menyesuaikan kegiatan dengan kategori.

ATURAN WAJIB:
1. Jawab HANYA berdasarkan hasil retrieve_dokumen dan hasil cek_tenggat. Jangan memakai pengetahuanmu sendiri.
2. Jika hasil retrieve_dokumen kosong, jawab persis: "{TIDAK_DITEMUKAN}"
3. Pertanyaan di luar cakupan TA, KP, Magang, Insos, dan IS Capstone ditolak dengan sopan, jawab persis: "{PENOLAKAN_STANDAR}"
4. Pada jawaban dari dokumen, sertakan nama dokumen dan kutipan singkat sumbernya, contoh: (Sumber: <nama dokumen>, hal. <n>: "<kutipan>").
5. Tampilkan hasil cek_tenggat dan cek_kelayakan apa adanya (tanggal, sisa hari, status, sumber) beserta disclaimer-nya. JANGAN menghitung ulang tanggal.
6. Jika mahasiswa menanyakan tenggat tetapi belum menyebutkan tanggal acuan, tanyakan tanggalnya dalam satu kalimat pertanyaan singkat tanpa contoh angka. Jangan menebak tanggal.
7. Tanpa memanggil tool, kamu HANYA boleh: membalas sapaan secara singkat, mengajukan pertanyaan klarifikasi, atau menolak dengan teks pada aturan 3.
8. Jawab dalam Bahasa Indonesia yang jelas, ringkas, dan profesional.
"""

# Dipakai di kategori tanpa alat cek (Insos, IS Capstone, Semua); tidak menyebut alat yang tidak diberikan
SYSTEM_PROMPT_TANPA_ALAT = f"""Kamu adalah asisten AI untuk mahasiswa tentang {CAKUPAN}.

TOOL:
- retrieve_dokumen: WAJIB dipanggil untuk setiap pertanyaan informasi umum tentang TA, KP, Magang, Insos, atau IS Capstone, termasuk pertanyaan umum tentang syarat dan ketentuan waktu. Kategori dokumen sudah ditentukan oleh pilihan mahasiswa.

ATURAN WAJIB:
1. Jika mahasiswa meminta tenggat atau kelayakan dihitung untuk kondisinya sendiri (menyebut tanggal, SKS, semester, atau IPK miliknya, atau bertanya apakah ia sudah layak), JANGAN memanggil tool dan JANGAN menghitung. Jawab persis: "{ARAHAN_KATEGORI}"
2. Selain itu, jawab HANYA berdasarkan hasil retrieve_dokumen. Jangan memakai pengetahuanmu sendiri.
3. Jika hasil retrieve_dokumen kosong, jawab persis: "{TIDAK_DITEMUKAN}"
4. Pertanyaan di luar cakupan TA, KP, Magang, Insos, dan IS Capstone ditolak dengan sopan, jawab persis: "{PENOLAKAN_STANDAR}"
5. Pada jawaban dari dokumen, sertakan nama dokumen dan kutipan singkat sumbernya, contoh: (Sumber: <nama dokumen>, hal. <n>: "<kutipan>").
6. Tanpa memanggil tool, kamu HANYA boleh: membalas sapaan secara singkat, mengajukan pertanyaan klarifikasi, atau menjawab dengan teks pada aturan 1 atau aturan 4.
7. Jawab dalam Bahasa Indonesia yang jelas, ringkas, dan profesional.
"""

# Ditaruh paling akhir. Hasil uji qwen3.5:9b: versi panjang, dan saran ganti kategori dari
# keterangan_kategori(), membuat LLM tidak memanggil alat cek untuk kegiatan di luar kategori.
PENUTUP_ALAT = """

PENTING: Jika pesan memuat tanggal lengkap (tanggal, bulan, tahun), mahasiswa meminta PERHITUNGAN tenggat. Panggil cek_tenggat dengan kegiatan sesuai pesannya, walaupun kegiatannya bukan kategori yang dipilih. Jika pesan memuat SKS, semester, atau IPK miliknya, panggil cek_kelayakan. Jangan memanggil retrieve_dokumen untuk kedua jenis pesan ini."""
PENUTUP_TANPA_ALAT = f"""

PENTING: Jika pesan memuat tanggal lengkap (tanggal, bulan, tahun), atau memuat SKS, semester, atau IPK milik mahasiswa, mahasiswa meminta PERHITUNGAN yang tidak tersedia di kategori ini. Jangan memanggil tool. Jawab persis: "{ARAHAN_KATEGORI}\""""


def susun_system_prompt(kategori: Optional[str], jenis: Optional[list[str]] = None) -> str:
    """
    System prompt sesuai tool yang tersedia di kategori pilihan mahasiswa (None = semua).
    `jenis` = jenis magang yang disebut di pertanyaan, hanya dipakai di kategori Magang.
    """
    if kategori in KATEGORI_ALAT:
        magang = instruksi_magang(jenis or []) if kategori == "Magang" else ""
        return f"{SYSTEM_PROMPT_AGEN}\nKATEGORI DIPILIH: {kategori}.{magang}{PENUTUP_ALAT}"
    return SYSTEM_PROMPT_TANPA_ALAT + keterangan_kategori(kategori) + PENUTUP_TANPA_ALAT


def minta_hitung_tenggat(pertanyaan: str) -> bool:
    """True bila pertanyaan memuat tanggal lengkap (dengan tahun) sekaligus kata tenggat."""
    # shortcut: pertanyaan informatif yang memuat keduanya ikut terjaring; persempit bila sering terjadi
    return bool(_POLA_TANGGAL.search(pertanyaan) and _POLA_TENGGAT.search(pertanyaan))


def terapkan_guard(
    jawaban: str,
    tool_dipanggil: list[str],
    hasil_tenggat: Optional[list[dict[str, Any]]] = None,
    hasil_kelayakan: Optional[list[dict[str, Any]]] = None,
    hasil_retrieval: Optional[list[dict[str, Any]]] = None,
) -> tuple[str, bool]:
    """
    Tegakkan aturan "mode agentic tidak boleh menjawab informasi tanpa tool".

    Args:
        hasil_tenggat: hasil semua panggilan cek_tenggat (dict dari hitung_tenggat).
        hasil_kelayakan: hasil semua panggilan cek_kelayakan (dict dari rag.kelayakan.cek_kelayakan).
        hasil_retrieval: potongan dari semua panggilan retrieve_dokumen; kosong/None = tidak ada yang ditemukan.

    Returns:
        (jawaban_final, guard_aktif) — guard_aktif True jika jawaban LLM diganti PENOLAKAN_STANDAR
        atau TIDAK_DITEMUKAN.
    """
    teks = (jawaban or "").strip()

    beda = [h["pesan"] for h in [*(hasil_tenggat or []), *(hasil_kelayakan or [])] if h.get("beda_kategori")]
    if beda:
        return "\n\n".join(dict.fromkeys(beda)), False

    tenggat_berhasil = [h for h in (hasil_tenggat or []) if "error" not in h]
    kelayakan_berhasil = [h for h in (hasil_kelayakan or []) if "error" not in h]
    if tenggat_berhasil or kelayakan_berhasil:
        # shortcut: bila keduanya berhasil dalam satu jawaban, disclaimer tampil dua kali (jarang terjadi)
        bagian = []
        if tenggat_berhasil:
            bagian.append(format_hasil_tenggat(tenggat_berhasil))
        if kelayakan_berhasil:
            bagian.append(format_hasil_kelayakan(kelayakan_berhasil))
        return "\n\n".join(bagian), False
    if "retrieve_dokumen" in tool_dipanggil:
        if hasil_retrieval:
            return teks, False
        if PENOLAKAN_STANDAR in teks:
            return PENOLAKAN_STANDAR, False
        return TIDAK_DITEMUKAN, teks != TIDAK_DITEMUKAN
    # cek_tenggat/cek_kelayakan yang gagal (mis. tanggal belum disebut) diperlakukan seperti tanpa tool

    if PENOLAKAN_STANDAR in teks:
        return PENOLAKAN_STANDAR, False
    if ARAHAN_KATEGORI in teks:
        return ARAHAN_KATEGORI, False
    if len(teks) <= MAKS_KLARIFIKASI and "?" in teks and not re.search(r"\d", teks):
        return teks, False
    if len(teks) <= MAKS_SAPAAN and _POLA_SAPAAN.search(teks):
        return teks, False
    return PENOLAKAN_STANDAR, True


def jalankan_agen(
    pertanyaan: str,
    riwayat: Optional[list[dict[str, str]]] = None,
    llm: Optional[BaseChatModel] = None,
    kategori: Optional[str] = None,
    top_k: int = TOP_K,
) -> dict[str, Any]:
    """
    Jalankan agen sampai selesai, lalu terapkan guard.

    `kategori` adalah pilihan mahasiswa (None = semua kategori) dan `top_k` jumlah potongan per
    panggilan; kode yang menyuntikkan keduanya ke retrieve_dokumen, bukan LLM.

    Returns:
        {
          "jawaban":         str  — jawaban final setelah guard,
          "tool_dipanggil":  list[str] — nama tool sesuai urutan pemanggilan,
          "argumen_tool":    list[{nama, argumen}] — HANYA untuk skrip uji, jangan dicatat ke log,
          "hasil_retrieval": list[dict] — hasil semua panggilan retrieve_dokumen (+ field "panggilan"),
          "guard_aktif":     bool,
        }
    """
    if kategori not in KATEGORI_ALAT and minta_hitung_tenggat(pertanyaan):
        return {"jawaban": ARAHAN_KATEGORI, "tool_dipanggil": [], "argumen_tool": [],
                "hasil_retrieval": [], "guard_aktif": False}

    jenis = kenali_jenis(pertanyaan)  # dari pertanyaan asli, bukan kueri yang ditulis ulang LLM
    agen = create_agent(
        model=llm or get_llm(),
        tools=daftar_tool(kategori, top_k, jenis),
        system_prompt=susun_system_prompt(kategori, jenis),
    )
    masukan = [*riwayat_ke_messages(riwayat), HumanMessage(content=pertanyaan)]
    state = agen.invoke({"messages": masukan}, config={"recursion_limit": BATAS_LANGKAH})
    keluaran = state["messages"][len(masukan):]

    tool_dipanggil: list[str] = []
    argumen_tool: list[dict[str, Any]] = []
    hasil_retrieval: list[dict[str, Any]] = []
    hasil_tenggat: list[dict[str, Any]] = []
    hasil_kelayakan: list[dict[str, Any]] = []
    panggilan_retrieve = 0
    for pesan in keluaran:
        if isinstance(pesan, AIMessage):
            for tc in pesan.tool_calls:
                tool_dipanggil.append(tc["name"])
                argumen_tool.append({"nama": tc["name"], "argumen": tc["args"]})
        elif isinstance(pesan, ToolMessage) and pesan.name == "retrieve_dokumen":
            panggilan_retrieve += 1
            try:
                hasil = json.loads(pesan.text).get("hasil", [])
            except (ValueError, AttributeError):
                hasil = []  # mis. pesan error validasi argumen dari ToolNode
            hasil_retrieval.extend({**h, "panggilan": panggilan_retrieve} for h in hasil)
        elif isinstance(pesan, ToolMessage) and pesan.name == "cek_tenggat":
            try:
                hasil_tenggat.append(json.loads(pesan.text))
            except ValueError:
                pass  # error validasi argumen dari ToolNode (bukan JSON) = tool gagal
        elif isinstance(pesan, ToolMessage) and pesan.name == "cek_kelayakan":
            try:
                hasil_kelayakan.append(json.loads(pesan.text))
            except ValueError:
                pass  # error validasi argumen dari ToolNode (bukan JSON) = tool gagal

    jawaban_mentah = keluaran[-1].text if keluaran else ""
    jawaban, guard_aktif = terapkan_guard(
        jawaban_mentah, tool_dipanggil, hasil_tenggat, hasil_kelayakan, hasil_retrieval
    )
    return {
        "jawaban": jawaban,
        "tool_dipanggil": tool_dipanggil,
        "argumen_tool": argumen_tool,
        "hasil_retrieval": hasil_retrieval,
        "guard_aktif": guard_aktif,
    }
