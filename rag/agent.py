"""
agent.py — Mode agentic: LLM memilih tool (retrieve_dokumen, cek_tenggat, cek_kelayakan) lewat
langchain.agents.create_agent, lalu jawabannya diperiksa oleh guard deterministik.

Aturan guard (berlaku hanya di mode agentic):
  - cek_tenggat berhasil (hasil tanpa "error") → jawaban LLM DIGANTI teks hasil tenggat yang
                                                 disusun kode (format_hasil_tenggat), agar tanggal
                                                 tidak salah disalin ulang oleh LLM.
  - cek_kelayakan berhasil (hasil tanpa "error") → sama: jawaban ditulis kode (format_hasil_kelayakan),
                                                 termasuk pertanyaan data yang kurang dan pesan
                                                 "hanya untuk TA, KP, Magang".
  - Ada panggilan retrieve_dokumen          → jawaban diloloskan.
  - Tidak ada tool yang berhasil dipakai     → hanya boleh berupa:
        * penolakan  : mengandung PENOLAKAN_STANDAR,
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

from rag.generator import (
    CAKUPAN,
    PENOLAKAN_STANDAR,
    TIDAK_DITEMUKAN,
    get_llm,
    keterangan_kategori,
    riwayat_ke_messages,
)
from rag.kelayakan import format_hasil_kelayakan
from rag.tenggat import format_hasil_tenggat
from rag.tools import daftar_tool

BATAS_LANGKAH = 12  # recursion_limit LangGraph, mencegah agen berputar tanpa henti
MAKS_KLARIFIKASI = 250
MAKS_SAPAAN = 150
_POLA_SAPAAN = re.compile(
    r"\b(halo|hai|hi|hello|selamat (pagi|siang|sore|malam)|terima kasih|sama-sama|salam)\b",
    re.IGNORECASE,
)

SYSTEM_PROMPT_AGEN = f"""Kamu adalah asisten AI untuk mahasiswa tentang {CAKUPAN}.

TOOL:
- retrieve_dokumen: WAJIB dipanggil untuk setiap pertanyaan informasi tentang TA, KP, Magang, Insos, atau Capstone. Kategori dokumen sudah ditentukan oleh pilihan mahasiswa.
- cek_tenggat: dipanggil untuk menghitung tenggat bila mahasiswa sudah menyebutkan tanggal acuannya.
- cek_kelayakan: dipanggil bila mahasiswa menanyakan apakah ia sudah memenuhi syarat/layak mengikuti TA, KP, atau Magang. Isi hanya data yang ia sebutkan.

ATURAN WAJIB:
1. Jawab HANYA berdasarkan hasil retrieve_dokumen dan hasil cek_tenggat. Jangan memakai pengetahuanmu sendiri.
2. Jika hasil retrieve_dokumen kosong, jawab persis: "{TIDAK_DITEMUKAN}"
3. Pertanyaan di luar cakupan TA, KP, Magang, Insos, dan Capstone ditolak dengan sopan, jawab persis: "{PENOLAKAN_STANDAR}"
4. Pada jawaban dari dokumen, sertakan nama dokumen dan kutipan singkat sumbernya, contoh: (Sumber: <nama dokumen>, hal. <n>: "<kutipan>").
5. Tampilkan hasil cek_tenggat dan cek_kelayakan apa adanya (tanggal, sisa hari, status, sumber) beserta disclaimer-nya. JANGAN menghitung ulang tanggal.
6. Jika mahasiswa menanyakan tenggat tetapi belum menyebutkan tanggal acuan, tanyakan tanggalnya dalam satu kalimat pertanyaan singkat tanpa contoh angka. Jangan menebak tanggal.
7. Tanpa memanggil tool, kamu HANYA boleh: membalas sapaan secara singkat, mengajukan pertanyaan klarifikasi, atau menolak dengan teks pada aturan 3.
8. Jawab dalam Bahasa Indonesia yang jelas, ringkas, dan profesional.
"""


def terapkan_guard(
    jawaban: str,
    tool_dipanggil: list[str],
    hasil_tenggat: Optional[list[dict[str, Any]]] = None,
    hasil_kelayakan: Optional[list[dict[str, Any]]] = None,
) -> tuple[str, bool]:
    """
    Tegakkan aturan "mode agentic tidak boleh menjawab informasi tanpa tool".

    Args:
        hasil_tenggat: hasil semua panggilan cek_tenggat (dict dari hitung_tenggat).
        hasil_kelayakan: hasil semua panggilan cek_kelayakan (dict dari rag.kelayakan.cek_kelayakan).

    Returns:
        (jawaban_final, guard_aktif) — guard_aktif True jika jawaban diganti penolakan standar.
    """
    teks = (jawaban or "").strip()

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
        return teks, False
    # cek_tenggat/cek_kelayakan yang gagal (mis. tanggal belum disebut) diperlakukan seperti tanpa tool

    if PENOLAKAN_STANDAR in teks:
        return PENOLAKAN_STANDAR, False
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
) -> dict[str, Any]:
    """
    Jalankan agen sampai selesai, lalu terapkan guard.

    `kategori` adalah pilihan mahasiswa (None = semua kategori); kode yang menyuntikkannya ke
    retrieve_dokumen, bukan LLM.

    Returns:
        {
          "jawaban":         str  — jawaban final setelah guard,
          "tool_dipanggil":  list[str] — nama tool sesuai urutan pemanggilan,
          "argumen_tool":    list[{nama, argumen}] — HANYA untuk skrip uji, jangan dicatat ke log,
          "hasil_retrieval": list[dict] — hasil semua panggilan retrieve_dokumen (+ field "panggilan"),
          "guard_aktif":     bool,
        }
    """
    agen = create_agent(
        model=llm or get_llm(),
        tools=daftar_tool(kategori),
        system_prompt=SYSTEM_PROMPT_AGEN + keterangan_kategori(kategori),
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
    jawaban, guard_aktif = terapkan_guard(jawaban_mentah, tool_dipanggil, hasil_tenggat, hasil_kelayakan)
    return {
        "jawaban": jawaban,
        "tool_dipanggil": tool_dipanggil,
        "argumen_tool": argumen_tool,
        "hasil_retrieval": hasil_retrieval,
        "guard_aktif": guard_aktif,
    }
