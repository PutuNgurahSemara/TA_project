"""
kelayakan.py — Pemeriksaan kelayakan mengikuti TA, KP, atau Magang secara deterministik.

Syarat dibaca dari aturan_kelayakan.json di root proyek, sehingga bila pedoman direvisi
pengembang cukup memperbarui file tersebut tanpa mengubah kode.

Jenis syarat:
  - "minimal"    : data mahasiswa >= nilai (mis. sks_lulus >= 120).
  - "pernyataan" : mahasiswa menyatakan sendiri true/false (mis. prasyarat_lulus), dipakai
                   selama daftar mata kuliah prasyarat TA belum diketahui.

Kegiatan dengan "per_jenis" (Magang) memiliki syarat sendiri untuk tiap jenis; hasilnya diperiksa
dan ditampilkan per jenis.

Status:
  - "belum_layak"    : ada syarat yang tidak terpenuhi (walaupun data lain belum lengkap).
  - "data_kurang"    : tidak ada syarat yang gagal, tetapi ada data yang belum disebutkan.
  - "layak"          : semua syarat terpenuhi.
  - "tidak_didukung" : kegiatan di luar TA, KP, Magang (mis. Insos, IS Capstone).
"""

import json
from pathlib import Path
from typing import Any, Optional

from config import BASE_DIR
from rag.tenggat import DISCLAIMER

BERKAS_ATURAN_KELAYAKAN = Path(BASE_DIR) / "aturan_kelayakan.json"

# Batas wajar data akademik; di luar ini dianggap salah ketik dan ditanyakan ulang
_BATAS_DATA = {"semester": (1, 14), "sks_lulus": (0, 200), "ipk": (0.0, 4.0)}

_LABEL_STATUS = {
    "layak": "layak",
    "belum_layak": "belum layak",
    "data_kurang": "data belum lengkap",
}


def muat_aturan_kelayakan(path: Path = BERKAS_ATURAN_KELAYAKAN) -> dict[str, Any]:
    """Baca file aturan kelayakan (dibaca ulang setiap panggilan agar revisi langsung berlaku)."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _angka(nilai: float) -> str:
    """Tampilkan angka tanpa ".0" yang tidak perlu (120.0 → 120)."""
    return f"{nilai:g}"


def _teks_syarat(s: dict[str, Any]) -> str:
    if s["jenis"] == "minimal":
        nilai = f"{s['nilai']:.2f}" if s["id"] == "ipk" else _angka(s["nilai"])
        return f"{s['nama']} minimal {nilai} {s.get('satuan', '')}".rstrip()
    return s["nama"]


def cek_kelayakan(
    kegiatan: str,
    data: dict[str, Any],
    aturan: Optional[dict[str, Any]] = None,
    jenis: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Periksa kelayakan mahasiswa untuk satu kegiatan.

    Args:
        kegiatan: "TA" | "KP" | "Magang" (selain itu → status "tidak_didukung").
        data:     data yang disebutkan mahasiswa, mis. {"sks_lulus": 119, "ipk": None};
                  nilai None/tidak ada berarti belum disebutkan.
        jenis:    jenis magang yang disebut mahasiswa; kosong = semua jenis.

    Returns:
        {kegiatan, status, syarat_terpenuhi, syarat_belum, data_yang_kurang, sumber, disclaimer,
         (opsional) catatan}; atau {"error": ...} bila data di luar batas wajar.
        Kegiatan dengan per_jenis: {kegiatan, per_jenis: [hasil seperti di atas untuk tiap jenis]}.
    """
    aturan = aturan if aturan is not None else muat_aturan_kelayakan()
    semua = aturan["kegiatan"]
    if kegiatan not in semua:
        *awal, akhir = list(semua)
        return {
            "kegiatan": kegiatan,
            "status": "tidak_didukung",
            "pesan": f"Alat cek kelayakan hanya tersedia untuk {', '.join(awal)}, dan {akhir}.",
        }

    for kunci, (bawah, atas) in _BATAS_DATA.items():
        nilai = data.get(kunci)
        if nilai is not None and not (bawah <= nilai <= atas):
            return {"error": f"Nilai '{kunci}' = {nilai} tidak wajar (harus {bawah}–{atas}). Mohon periksa kembali."}

    keg = semua[kegiatan]
    if "per_jenis" in keg:
        return {
            "kegiatan": kegiatan,
            "per_jenis": [
                _periksa_syarat(kegiatan, {**k, "nama": nama}, data)
                for nama, k in keg["per_jenis"].items() if not jenis or nama in jenis
            ],
        }
    return _periksa_syarat(kegiatan, keg, data)


def _periksa_syarat(kegiatan: str, keg: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Bandingkan data mahasiswa dengan daftar syarat satu kegiatan atau satu jenis magang."""
    terpenuhi, belum, kurang = [], [], []
    for s in keg["syarat"]:
        nilai = data.get(s["id"])
        if nilai is None:
            kurang.append(s["data"])
            continue
        if s["jenis"] == "minimal":
            ok = nilai >= s["nilai"]
            teks = f"{_teks_syarat(s)} (data Anda: {_angka(nilai)})"
        else:  # "pernyataan"
            ok = nilai is True
            teks = f"{_teks_syarat(s)} (pernyataan Anda: {'ya' if ok else 'belum'})"
        (terpenuhi if ok else belum).append(teks)

    status = "belum_layak" if belum else ("data_kurang" if kurang else "layak")
    hasil: dict[str, Any] = {
        "kegiatan": kegiatan,
        "nama_kegiatan": keg["nama"],
        "status": status,
        "syarat_terpenuhi": terpenuhi,
        "syarat_belum": belum,
        "data_yang_kurang": kurang,
        "sumber": keg["sumber"],
        "disclaimer": DISCLAIMER,
    }
    # Selama daftar prasyarat TA kosong, hasil TA selalu diberi catatan konfirmasi ke dosen
    if keg.get("catatan") and not keg.get("mata_kuliah_prasyarat"):
        hasil["catatan"] = keg["catatan"]
    return hasil


def format_hasil_kelayakan(daftar_hasil: list[dict[str, Any]]) -> str:
    """
    Susun teks jawaban dari hasil cek_kelayakan() tanpa "error".
    Dipakai agar status dan angka ditampilkan apa adanya oleh kode, bukan disalin ulang LLM.
    Bila data kurang, teks diakhiri pertanyaan data yang dibutuhkan (agen tidak menebak).
    """
    rata: list[dict[str, Any]] = []
    for h in daftar_hasil:
        rata += [x for x in h.get("per_jenis", [h]) if x not in rata]  # LLM bisa memanggil ulang tool yang sama
    daftar_hasil = rata

    bagian = []
    for h in daftar_hasil:
        if h["status"] == "tidak_didukung":
            bagian.append(h["pesan"])
            continue
        baris = [f"**Cek kelayakan {h['nama_kegiatan']}** ({h['kegiatan']})",
                 f"- Status: {_LABEL_STATUS[h['status']]}"]
        baris += [f"- Terpenuhi: {s}" for s in h["syarat_terpenuhi"]]
        baris += [f"- Belum terpenuhi: {s}" for s in h["syarat_belum"]]
        if h["data_yang_kurang"]:
            baris.append(f"- Data yang belum disebutkan: {', '.join(h['data_yang_kurang'])}")
        if h.get("catatan"):
            baris.append(f"- Catatan: {h['catatan']}")
        baris.append(f"- Sumber: {h['sumber']}")
        bagian.append("\n".join(baris))
    # Ditanyakan satu kali untuk semua kegiatan/jenis; yang sudah pasti gagal tidak perlu data tambahan
    kurang = dict.fromkeys(d for h in daftar_hasil if h["status"] == "data_kurang" for d in h["data_yang_kurang"])
    if kurang:
        bagian.append(f"Mohon sebutkan {'; '.join(kurang)} agar kelayakan dapat diperiksa.")
    teks = "\n\n".join(bagian)
    if any(h["status"] != "tidak_didukung" for h in daftar_hasil):
        teks += f"\n\n_{DISCLAIMER}_"
    return teks
