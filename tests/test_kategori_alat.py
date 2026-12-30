"""Test Tahap 9: alat cek hanya di TA, KP, Magang, dan kegiatan harus sama dengan kategori."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from rag import agent
from rag.agent import ARAHAN_KATEGORI, jalankan_agen, minta_hitung_tenggat, terapkan_guard
from rag.tools import buat_cek_kelayakan, buat_cek_tenggat, daftar_tool

SEMUA_TOOL = ["retrieve_dokumen", "cek_tenggat", "cek_kelayakan"]
TENGGAT_TA = {"kegiatan": "TA", "id_tahapan": "sidang_ta", "tanggal_acuan": "2026-03-02"}
TENGGAT_KP = {"kegiatan": "KP", "id_tahapan": "revisi_laporan", "tanggal_acuan": "2026-10-20"}
ARAHAN_TA = "Pertanyaan ini terkait TA. Silakan ganti kategori ke TA untuk memeriksanya."


class AgenPalsu:
    """Agen palsu yang memanggil tool sungguhan sesuai daftar (nama, argumen), lalu membalas teks."""

    def __init__(self, tools, panggilan, balasan):
        self.tools = {t.name: t for t in tools}
        self.panggilan, self.balasan = panggilan, balasan

    def invoke(self, masukan, config=None):
        pesan = []
        for i, (nama, args) in enumerate(self.panggilan):
            pesan += [
                AIMessage(content="", tool_calls=[{"name": nama, "args": args, "id": f"t{i}"}]),
                ToolMessage(content=self.tools[nama].invoke(args), name=nama, tool_call_id=f"t{i}"),
            ]
        return {"messages": [*masukan["messages"], *pesan, AIMessage(content=self.balasan)]}


def jalankan(monkeypatch, kategori, panggilan, balasan="Teks LLM: 8 Juni 2026, Anda layak."):
    diterima = {}

    def buat(model, tools, system_prompt):
        diterima["prompt"] = system_prompt
        return AgenPalsu(tools, panggilan, balasan)

    monkeypatch.setattr(agent, "create_agent", buat)
    return jalankan_agen("pertanyaan", llm=object(), kategori=kategori), diterima["prompt"]


# None = pilihan "Semua" (dipetakan oleh query_rag)
@pytest.mark.parametrize("kategori, nama_tool", [
    ("TA", SEMUA_TOOL), ("KP", SEMUA_TOOL), ("Magang", SEMUA_TOOL),
    ("Insos", SEMUA_TOOL[:1]), ("IS Capstone", SEMUA_TOOL[:1]), (None, SEMUA_TOOL[:1]),
])
def test_tool_dan_prompt_sesuai_kategori(monkeypatch, kategori, nama_tool):
    assert [t.name for t in daftar_tool(kategori)] == nama_tool
    _, prompt = jalankan(monkeypatch, kategori, [])
    assert [n for n in SEMUA_TOOL if n in prompt] == nama_tool
    assert (ARAHAN_KATEGORI in prompt) == (nama_tool != SEMUA_TOOL)


def test_guard_meloloskan_arahan_kategori():
    assert terapkan_guard(ARAHAN_KATEGORI, []) == (ARAHAN_KATEGORI, False)
    assert terapkan_guard(f"Maaf. {ARAHAN_KATEGORI}", []) == (ARAHAN_KATEGORI, False)


@pytest.mark.parametrize("panggilan", [
    [("cek_tenggat", TENGGAT_TA)],
    [("cek_kelayakan", {"kegiatan": "TA", "sks_lulus": 130, "prasyarat_lulus": True})],
    [("cek_tenggat", TENGGAT_TA), ("cek_tenggat", TENGGAT_KP)],  # LLM mencoba ulang dengan aturan KP
    [("cek_kelayakan", {"kegiatan": "TA", "sks_lulus": 130}), ("cek_kelayakan", {"kegiatan": "KP", "sks_lulus": 130})],
])
def test_kegiatan_beda_kategori_hanya_arahan(monkeypatch, panggilan):
    hasil, _ = jalankan(monkeypatch, "KP", panggilan)
    assert hasil["jawaban"] == ARAHAN_TA and hasil["guard_aktif"] is False


def test_kegiatan_sama_dengan_kategori_tetap_dihitung(monkeypatch):
    hasil, _ = jalankan(monkeypatch, "KP", [("cek_tenggat", TENGGAT_KP)])
    assert "Tenggat: 2026-11-10" in hasil["jawaban"] and hasil["guard_aktif"] is False
    hasil, _ = jalankan(monkeypatch, "KP", [("cek_kelayakan", {"kegiatan": "KP", "sks_lulus": 80})])
    assert "Status: layak" in hasil["jawaban"] and hasil["guard_aktif"] is False


@pytest.mark.parametrize("pertanyaan, harap", [
    ("Seminar proposal saya 2 Maret 2026, kapan paling cepat sidang?", True),
    ("Sempro 2026-03-02, batasnya sampai mana?", True),
    ("Seminar hasil 20/10/2026, revisi paling lambat tanggal berapa?", True),
    ("Berapa lama batas revisi proposal TA setelah seminar proposal?", False),  # tanpa tanggal
    ("Apa isi panduan yang berlaku mulai 1 Januari 2026?", False),              # tanpa kata tenggat
    ("Kapan batas revisi menurut Panduan TA 2026?", False),                     # hanya tahun
])
def test_pola_minta_hitung_tenggat(pertanyaan, harap):
    assert minta_hitung_tenggat(pertanyaan) is harap


@pytest.mark.parametrize("kategori", ["Insos", "IS Capstone", None])
def test_tenggat_di_kategori_tanpa_alat_diarahkan_kode(monkeypatch, kategori):
    monkeypatch.setattr(agent, "create_agent", lambda **kw: pytest.fail("LLM tidak boleh dipanggil"))
    hasil = jalankan_agen("Seminar proposal saya 2 Maret 2026, kapan paling cepat sidang?",
                          llm=object(), kategori=kategori)
    assert hasil["jawaban"] == ARAHAN_KATEGORI and hasil["guard_aktif"] is False
    assert hasil["tool_dipanggil"] == [] and hasil["hasil_retrieval"] == []


def test_argumen_kegiatan_tetap_di_skema():
    for t in (buat_cek_tenggat("KP"), buat_cek_kelayakan("KP")):
        assert "kegiatan" in t.args


def test_kegiatan_di_luar_alat_tetap_tidak_didukung():
    hasil = json.loads(buat_cek_kelayakan("KP").invoke({"kegiatan": "Insos"}))
    assert hasil["status"] == "tidak_didukung"
