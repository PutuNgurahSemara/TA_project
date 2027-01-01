"""
tools.py — Tool LangChain untuk mode agentic: retrieve_dokumen, cek_tenggat, dan cek_kelayakan.

Kategori dokumen untuk retrieve_dokumen ditentukan oleh pilihan mahasiswa (bukan ditebak LLM):
tool dibuat per permintaan lewat buat_retrieve_dokumen(kategori), dan daftar_tool(kategori)
mengembalikan tool untuk agen. Alat cek hanya diberikan di kategori KATEGORI_ALAT, dan hanya
menghitung bila `kegiatan` yang diisi LLM sama dengan kategori yang dipilih.

Semua tool mengembalikan string JSON agar isi ToolMessage bisa dibaca LLM dan diurai
ulang oleh rag/agent.py (untuk sitasi sumber dan log evaluasi).
"""

import json
from typing import Literal, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator

from config import KATEGORI_ALAT, TOP_K
from rag.kelayakan import cek_kelayakan as hitung_kelayakan, muat_aturan_kelayakan
from rag.retriever import retrieve
from rag.tenggat import daftar_tahapan, hitung_tenggat, muat_aturan

# Kegiatan untuk alat cek tenggat (dan cek kelayakan) tetap hanya TA, KP, Magang
Kategori = Literal["TA", "KP", "Magang"]
KETERANGAN_KOSONG = "tidak ditemukan di dokumen"


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=False)


def _beda_kategori(kegiatan: str, kategori: str) -> Optional[dict]:
    """Balasan pengganti hasil hitungan bila kegiatan bukan kategori yang dipilih; None = sesuai."""
    if kegiatan == kategori or kegiatan not in KATEGORI_ALAT:
        return None  # kegiatan di luar KATEGORI_ALAT ditangani pesan "tidak_didukung" alat kelayakan
    return {
        "beda_kategori": True,
        "pesan": f"Pertanyaan ini terkait {kegiatan}. Silakan ganti kategori ke {kegiatan} untuk memeriksanya.",
    }


# ── Tool 1: retrieve_dokumen ─────────────────────────────────────────────────

class RetrieveDokumenInput(BaseModel):
    query: str = Field(description="Pertanyaan atau kata kunci yang dicari di dokumen pedoman.")


def buat_retrieve_dokumen(
    kategori: Optional[str] = None, top_k: int = TOP_K, jenis: Optional[list[str]] = None
):
    """
    Buat tool retrieve_dokumen dengan filter kategori dan jumlah potongan yang dikunci oleh kode.

    Args:
        kategori: kategori pilihan mahasiswa (salah satu config.KATEGORI_DOKUMEN); None = semua kategori.
        top_k:    jumlah maksimum potongan per panggilan (kategori Magang: per dokumen).
        jenis:    jenis magang yang disebut di pertanyaan asli mahasiswa; kosong = semua jenis.
    """

    @tool("retrieve_dokumen", args_schema=RetrieveDokumenInput)
    def retrieve_dokumen(query: str) -> str:
        """Cari potongan dokumen pedoman yang paling relevan dari basis data.

        JANGAN dipakai bila mahasiswa menyebut tanggal, SKS, semester, atau IPK miliknya dan
        menanyakan tenggat atau kelayakannya; ikuti aturan sistem untuk permintaan itu.

        WAJIB dipakai untuk setiap pertanyaan informasi umum tentang Tugas Akhir (TA),
        Kerja Praktik (KP), Magang, Inovasi Sosial (Insos), atau IS Capstone, misalnya syarat,
        prosedur, struktur laporan, penilaian, atau format penulisan. Pencarian otomatis
        dibatasi pada kategori yang dipilih mahasiswa. Jawab hanya dari hasil tool ini;
        jika hasilnya kosong, katakan informasinya tidak ditemukan di dokumen.
        """
        hasil = retrieve(query, top_k=top_k, kategori=kategori, jenis=jenis)
        if not hasil:
            return _json({"hasil": [], "keterangan": KETERANGAN_KOSONG})
        return _json({"hasil": hasil})

    return retrieve_dokumen


# ── Tool 2: cek_tenggat ──────────────────────────────────────────────────────

class CekTenggatInput(BaseModel):
    kegiatan: Kategori = Field(description="Kegiatan: 'TA', 'KP', atau 'Magang'.")
    id_tahapan: str = Field(description="ID tahapan, lihat daftar pada deskripsi tool.")
    # Bertipe str (bukan date) agar tanggal salah format dibalas pesan ramah oleh hitung_tenggat,
    # bukan ValidationError Pydantic berbahasa Inggris.
    tanggal_acuan: str = Field(description="Tanggal acuan yang disebutkan mahasiswa, format YYYY-MM-DD.")
    tanggal_hari_ini: Optional[str] = Field(
        None, description="Opsional, format YYYY-MM-DD. Kosongkan untuk memakai tanggal hari ini (WITA)."
    )


def _deskripsi_cek_tenggat() -> str:
    """Deskripsi tool dibangun dari aturan_tenggat.json agar daftar tahapan selalu sesuai file."""
    aturan = muat_aturan()
    baris = [
        f"- kegiatan={keg}, id_tahapan={t['id_tahapan']}: {t['nama_tahapan']} (acuan: {t['acuan']})"
        for keg in aturan["kegiatan"]
        for t in daftar_tahapan(aturan, keg)
    ]
    return (
        "Hitung tenggat kegiatan akademik berdasarkan ketentuan pedoman dan tanggal acuan "
        "yang disebutkan mahasiswa. Perhitungan dilakukan oleh kode, jangan menghitung sendiri.\n"
        "Tahapan yang tersedia:\n" + "\n".join(baris) + "\n"
        "Jika mahasiswa BELUM menyebutkan tanggal acuan, JANGAN memanggil tool ini dan JANGAN "
        "menebak tanggal; tanyakan dulu tanggal acuannya kepada mahasiswa."
    )


def buat_cek_tenggat(kategori: str, jenis: Optional[list[str]] = None):
    """Buat tool cek_tenggat yang hanya menghitung untuk kategori pilihan mahasiswa."""

    @tool("cek_tenggat", args_schema=CekTenggatInput, description=_deskripsi_cek_tenggat())
    def cek_tenggat(
        kegiatan: str,
        id_tahapan: str,
        tanggal_acuan: str,
        tanggal_hari_ini: Optional[str] = None,
    ) -> str:
        """Hitung tenggat (deskripsi lengkap untuk LLM dibangun dari aturan_tenggat.json)."""
        return _json(
            _beda_kategori(kegiatan, kategori)
            or hitung_tenggat(kegiatan, id_tahapan, tanggal_acuan, tanggal_hari_ini, jenis=jenis)
        )

    return cek_tenggat


# ── Tool 3: cek_kelayakan ────────────────────────────────────────────────────

class CekKelayakanInput(BaseModel):
    # Bertipe str (bukan Literal) agar kegiatan di luar TA/KP/Magang dibalas pesan dari kode,
    # bukan ValidationError Pydantic berbahasa Inggris.
    kegiatan: str = Field(description="Kegiatan: 'TA', 'KP', atau 'Magang'.")
    semester: Optional[int] = Field(None, description="Semester mahasiswa saat ini. Kosongkan bila tidak disebutkan.")
    sks_lulus: Optional[int] = Field(None, description="Jumlah SKS yang sudah lulus. Kosongkan bila tidak disebutkan.")
    ipk: Optional[float] = Field(None, description="IPK mahasiswa persis seperti yang disebutkan. Kosongkan bila tidak disebutkan.")
    prasyarat_lulus: Optional[bool] = Field(
        None, description="Khusus TA: true jika mahasiswa menyatakan mata kuliah prasyarat TA sudah lulus minimal C, "
                          "false jika belum. Kosongkan bila tidak disebutkan."
    )

    @field_validator("semester", "sks_lulus", "ipk", "prasyarat_lulus", mode="before")
    @classmethod
    def _kosong_jadi_none(cls, v):
        # LLM kecil sering mengisi "" untuk data yang tidak disebut, dan IPK dengan koma desimal
        if isinstance(v, str):
            v = v.strip().replace(",", ".")
            return v or None
        return v


def _deskripsi_cek_kelayakan() -> str:
    """Deskripsi tool dibangun dari aturan_kelayakan.json agar daftar syarat selalu sesuai file."""
    aturan = muat_aturan_kelayakan()
    baris = [
        f"- {label}: " + "; ".join(
            f"{s['id']} minimal {s['nilai']}" if s["jenis"] == "minimal" else f"{s['id']} (pernyataan mahasiswa)"
            for s in k["syarat"]
        )
        for keg, isi in aturan["kegiatan"].items()
        for label, k in (
            [(f"{keg} ({j})", entri) for j, entri in isi["per_jenis"].items()] if "per_jenis" in isi else [(keg, isi)]
        )
    ]
    return (
        "Periksa apakah mahasiswa memenuhi syarat untuk mengikuti TA, KP, atau Magang. "
        "Pemeriksaan dilakukan oleh kode, jangan menilai sendiri.\n"
        "Syarat per kegiatan:\n" + "\n".join(baris) + "\n"
        "Untuk semua jenis magang, isi kegiatan dengan 'Magang' dan panggil tool ini satu kali saja. "
        "Isi HANYA data yang disebutkan mahasiswa; data yang belum disebutkan biarkan kosong, JANGAN menebak. "
        "Tetap panggil tool ini walau datanya belum lengkap; tool akan menyebutkan data yang masih dibutuhkan."
    )


def buat_cek_kelayakan(kategori: str, jenis: Optional[list[str]] = None):
    """Buat tool cek_kelayakan yang hanya memeriksa untuk kategori pilihan mahasiswa."""

    @tool("cek_kelayakan", args_schema=CekKelayakanInput, description=_deskripsi_cek_kelayakan())
    def cek_kelayakan(
        kegiatan: str,
        semester: Optional[int] = None,
        sks_lulus: Optional[int] = None,
        ipk: Optional[float] = None,
        prasyarat_lulus: Optional[bool] = None,
    ) -> str:
        """Periksa kelayakan (deskripsi lengkap untuk LLM dibangun dari aturan_kelayakan.json)."""
        data = {"semester": semester, "sks_lulus": sks_lulus, "ipk": ipk, "prasyarat_lulus": prasyarat_lulus}
        return _json(_beda_kategori(kegiatan, kategori) or hitung_kelayakan(kegiatan, data, jenis=jenis))

    return cek_kelayakan


def daftar_tool(
    kategori: Optional[str] = None, top_k: int = TOP_K, jenis: Optional[list[str]] = None
) -> list:
    """Tool agen untuk satu permintaan; kategori None = retrieval tanpa filter dan tanpa alat cek."""
    tools = [buat_retrieve_dokumen(kategori, top_k, jenis)]
    if kategori in KATEGORI_ALAT:
        tools += [buat_cek_tenggat(kategori, jenis), buat_cek_kelayakan(kategori, jenis)]
    return tools
