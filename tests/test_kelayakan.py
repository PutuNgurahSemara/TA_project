"""Test Tahap 5: tool cek kelayakan (uji nilai batas sesuai proposal 3.3.9, guard, agen palsu)."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from rag import agent
from rag.agent import jalankan_agen, terapkan_guard
from rag.kelayakan import cek_kelayakan, format_hasil_kelayakan
from rag.tenggat import DISCLAIMER
from rag.tools import buat_cek_kelayakan, daftar_tool


# ── Nilai batas ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kegiatan, data, status", [
    ("TA", {"sks_lulus": 119, "prasyarat_lulus": True}, "belum_layak"),
    ("TA", {"sks_lulus": 120, "prasyarat_lulus": True}, "layak"),
    ("TA", {"sks_lulus": 120, "prasyarat_lulus": False}, "belum_layak"),
    ("KP", {"sks_lulus": 71}, "belum_layak"),
    ("KP", {"sks_lulus": 72}, "layak"),
])
def test_nilai_batas(kegiatan, data, status):
    assert cek_kelayakan(kegiatan, data)["status"] == status


@pytest.mark.parametrize("data, syarat_gagal", [
    ({"semester": 3, "sks_lulus": 60, "ipk": 3.00}, "Semester"),
    ({"semester": 4, "sks_lulus": 59, "ipk": 3.00}, "SKS lulus"),
    ({"semester": 4, "sks_lulus": 60, "ipk": 2.99}, "IPK"),
])
def test_magang_satu_syarat_gagal_disebut(data, syarat_gagal):
    hasil = cek_kelayakan("Magang", data, jenis=["Magang Keprofesian"])["per_jenis"][0]
    assert hasil["status"] == "belum_layak"
    assert len(hasil["syarat_belum"]) == 1 and hasil["syarat_belum"][0].startswith(syarat_gagal)


def test_data_kurang_menyebut_data_yang_dibutuhkan():
    hasil = cek_kelayakan("Magang", {"sks_lulus": 80}, jenis=["Magang Keprofesian"])["per_jenis"][0]
    assert hasil["status"] == "data_kurang"
    assert hasil["data_yang_kurang"] == ["semester saat ini", "IPK"]
    teks = format_hasil_kelayakan([hasil])
    assert "Mohon sebutkan semester saat ini; IPK" in teks


def test_syarat_gagal_menang_atas_data_kurang():
    # Semester 3 sudah pasti gagal, walaupun IPK belum disebut
    hasil = cek_kelayakan("Magang", {"semester": 3}, jenis=["Magang Keprofesian"])
    assert hasil["per_jenis"][0]["status"] == "belum_layak"


def test_ta_diberi_catatan_prasyarat_selama_daftar_kosong():
    hasil = cek_kelayakan("TA", {"sks_lulus": 130, "prasyarat_lulus": True})
    assert hasil["status"] == "layak" and "dosen" in hasil["catatan"]
    assert "catatan" not in cek_kelayakan("KP", {"sks_lulus": 80})


@pytest.mark.parametrize("kegiatan", ["Insos", "IS Capstone"])
def test_insos_capstone_ditolak_alat(kegiatan):
    hasil = cek_kelayakan(kegiatan, {"sks_lulus": 100})
    assert hasil["status"] == "tidak_didukung"
    assert format_hasil_kelayakan([hasil]) == "Alat cek kelayakan hanya tersedia untuk TA, KP, dan Magang."


@pytest.mark.parametrize("data", [{"ipk": 4.5}, {"sks_lulus": -1}, {"semester": 0}])
def test_data_tidak_wajar_error(data):
    assert "error" in cek_kelayakan("Magang", data)


def test_hasil_selalu_berisi_sumber_dan_disclaimer():
    hasil = cek_kelayakan("KP", {"sks_lulus": 72})
    assert hasil["sumber"] and hasil["disclaimer"] == DISCLAIMER
    assert DISCLAIMER in format_hasil_kelayakan([hasil])


# ── Tool & guard ─────────────────────────────────────────────────────────────

def test_tool_terdaftar_dan_input_boleh_kosong():
    assert "cek_kelayakan" in [t.name for t in daftar_tool("KP")]
    hasil = json.loads(buat_cek_kelayakan("KP").invoke({"kegiatan": "KP"}))
    assert hasil["status"] == "data_kurang"


HASIL_KP_BELUM = cek_kelayakan("KP", {"sks_lulus": 71})


def test_guard_hasil_kelayakan_ditulis_kode():
    # LLM salah menyalin status; guard mengganti dengan teks dari kode
    jawaban, aktif = terapkan_guard("Anda sudah layak mengikuti KP.", ["cek_kelayakan"], None, [HASIL_KP_BELUM])
    assert "Status: belum layak" in jawaban and "data Anda: 71" in jawaban
    assert "sudah layak" not in jawaban and aktif is False


def test_guard_kelayakan_error_diperlakukan_tanpa_tool():
    gagal = [{"error": "Nilai 'ipk' = 4.5 tidak wajar"}]
    klarifikasi = "Berapa IPK Anda yang benar?"
    assert terapkan_guard(klarifikasi, ["cek_kelayakan"], None, gagal) == (klarifikasi, False)


def pasang_agen(monkeypatch, balasan):
    class AgenPalsu:
        def invoke(self, masukan, config=None):
            return {"messages": masukan["messages"] + balasan}

    monkeypatch.setattr(agent, "create_agent", lambda **kw: AgenPalsu())


def test_agentic_data_kurang_agen_bertanya(monkeypatch):
    hasil_tool = cek_kelayakan("TA", {"sks_lulus": 125})
    pasang_agen(monkeypatch, [
        AIMessage(content="", tool_calls=[{"name": "cek_kelayakan", "args": {"kegiatan": "TA", "sks_lulus": 125}, "id": "t1"}]),
        ToolMessage(content=json.dumps(hasil_tool), name="cek_kelayakan", tool_call_id="t1"),
        AIMessage(content="Anda layak mengikuti TA."),  # LLM menebak prasyarat; tidak boleh lolos
    ])
    hasil = jalankan_agen("SKS saya 125, apakah saya bisa ambil TA?", llm=object())
    assert hasil["tool_dipanggil"] == ["cek_kelayakan"]
    assert "Status: data belum lengkap" in hasil["jawaban"]
    assert "Mohon sebutkan apakah mata kuliah prasyarat TA" in hasil["jawaban"]
    assert "Anda layak" not in hasil["jawaban"]


def test_tool_menerima_string_kosong_dan_koma_desimal():
    # Regresi qwen2.5:3b: sks_lulus="" membuat validasi gagal sehingga jawaban ditolak guard
    hasil = json.loads(buat_cek_kelayakan("Magang", ["Magang Keprofesian"]).invoke(
        {"kegiatan": "Magang", "semester": "5", "sks_lulus": "", "ipk": "3,2"}
    ))["per_jenis"][0]
    assert hasil["status"] == "data_kurang" and hasil["data_yang_kurang"] == ["jumlah SKS lulus"]
    assert "data Anda: 3.2" in hasil["syarat_terpenuhi"][-1]
