"""Test Tahap 10B: retrieval, prompt, kelayakan, dan tenggat per jenis magang."""

import json

import pytest

import config
from rag import pipeline, retriever
from rag.agent import susun_system_prompt, terapkan_guard
from rag.generator import format_chunks_context, keterangan_kategori
from rag.kelayakan import cek_kelayakan, format_hasil_kelayakan
from rag.retriever import kenali_jenis, retrieve
from rag.tenggat import format_hasil_tenggat, hitung_tenggat
from rag.tools import buat_cek_kelayakan, buat_cek_tenggat, buat_retrieve_dokumen

KEPROFESIAN, RISET, INDEPENDEN = config.JENIS_MAGANG
AMBANG = config.RELEVANCE_MAX_DISTANCE
DOKUMEN = {"d1": "Panduan Magang Keprofesian", "d2": "Panduan Magang Riset", "d3": "Panduan Studi Proyek Independen"}


@pytest.fixture
def toko_magang(toko, monkeypatch):
    """Tiga panduan dengan 6 potongan; semua potongan d1 lebih dekat daripada dokumen lain."""
    daftar = [{"id": i, "judul": j, "kategori": "Magang"} for i, j in DOKUMEN.items()]
    daftar.append({"id": "kp", "judul": "Panduan Kerja Praktik", "kategori": "KP"})
    monkeypatch.setattr(retriever, "get_all_documents", lambda: daftar)
    for n, doc_id in enumerate(DOKUMEN):
        for i in range(6):
            toko.tambah(f"{doc_id}-{i}", "Magang", 0.1 + n * 0.1 + i * 0.01, doc_id=doc_id)
    toko.tambah("kp-0", "KP", 0.05, doc_id="kp")
    return toko


@pytest.mark.parametrize("teks, jenis", [
    ("Apa syarat magang?", []),
    ("syarat MAGANG RISET", [RISET]),
    ("Apa itu magang berdampak?", [KEPROFESIAN]),
    ("beda magang keprofesian dan studi independen", [KEPROFESIAN, INDEPENDEN]),
])
def test_kenali_jenis(teks, jenis):
    assert kenali_jenis(teks) == jenis


def test_tanpa_jenis_mengambil_k_dari_setiap_dokumen(toko_magang):
    hasil = retrieve("syarat magang", top_k=5, kategori="Magang")
    assert {j: sum(h["jenis"] == j for h in hasil) for j in config.JENIS_MAGANG} == dict.fromkeys(config.JENIS_MAGANG, 5)
    assert [h["peringkat"] for h in hasil] == list(range(1, 16))
    assert [h["peringkat_dokumen"] for h in hasil if h["jenis"] == RISET] == [1, 2, 3, 4, 5]


def test_ambang_tetap_berlaku_per_potongan(toko_magang):
    toko_magang.data = [(d, AMBANG + 0.1 if d.id.startswith("d3") else s) for d, s in toko_magang.data]
    assert {h["jenis"] for h in retrieve("syarat", kategori="Magang")} == {KEPROFESIAN, RISET}


@pytest.mark.parametrize("mode", ["agentic", "linier"])
def test_jenis_disebut_hanya_dokumen_jenis_itu(toko_magang, monkeypatch, mode):
    jenis = kenali_jenis("syarat magang riset")
    if mode == "agentic":
        # Kueri LLM tidak menyebut jenis; jenis dari pertanyaan asli tetap berlaku
        hasil = json.loads(buat_retrieve_dokumen("Magang", 5, jenis).invoke({"query": "syarat magang"}))["hasil"]
    else:
        monkeypatch.setattr(pipeline, "generate_answer_stream", lambda *a, **k: iter(["ok"]))
        hasil = pipeline.query_rag("syarat magang riset", mode="linier", kategori="Magang")["hasil_retrieval"]
    assert [h["chunk_id"] for h in hasil] == [f"d2-{i}" for i in range(5)]


def test_dokumen_tanpa_kata_kunci_menjadi_jenis_tersendiri(toko, monkeypatch):
    monkeypatch.setattr(retriever, "get_all_documents",
                        lambda: [{"id": "x", "judul": "Panduan Magang Baru", "kategori": "Magang"}])
    toko.tambah("x-0", "Magang", 0.1, doc_id="x")
    assert retrieve("syarat", kategori="Magang")[0]["jenis"] == "Panduan Magang Baru"


@pytest.mark.parametrize("kategori", ["KP", None])
def test_kategori_lain_tidak_berubah(toko_magang, kategori):
    hasil = retrieve("syarat magang riset", top_k=5, kategori=kategori, jenis=[RISET])
    assert len(toko_magang.panggilan) == 1
    assert toko_magang.panggilan[0]["filter"] == ({"kategori": "KP"} if kategori else None)
    assert hasil[0]["chunk_id"] == "kp-0" and "jenis" not in hasil[0]


def test_prompt_per_jenis_hanya_di_kategori_magang(toko_magang):
    assert "SETIAP jenis" in susun_system_prompt("Magang")
    assert "Jawab untuk jenis itu saja" in susun_system_prompt("Magang", [RISET])
    assert "JENIS MAGANG" not in susun_system_prompt("KP", [RISET])
    assert "saran memilih kategori Magang" in keterangan_kategori(None)
    assert f"Jenis: {RISET}" in format_chunks_context(retrieve("syarat", kategori="Magang", jenis=[RISET]))


def status(data, **kw):
    return {h["nama_kegiatan"]: h["status"] for h in cek_kelayakan("Magang", data, **kw)["per_jenis"]}


@pytest.mark.parametrize("data, harapan", [
    ({"semester": 5, "sks_lulus": 72, "ipk": 3.2}, ["layak", "belum_layak", "layak"]),
    ({"semester": 5, "sks_lulus": 72, "ipk": 2.80}, ["belum_layak", "belum_layak", "layak"]),
    ({"semester": 4, "sks_lulus": 60, "ipk": 3.00}, ["layak", "belum_layak", "belum_layak"]),
    ({"semester": 5, "sks_lulus": 72, "ipk": 2.75}, ["belum_layak", "belum_layak", "layak"]),
    ({"sks_lulus": 100, "ipk": 3.00}, ["data_kurang", "layak", "data_kurang"]),
])
def test_kelayakan_tiap_jenis(data, harapan):
    assert status(data) == dict(zip(config.JENIS_MAGANG, harapan))


def test_kelayakan_jenis_disebut_hanya_jenis_itu():
    hasil = json.loads(buat_cek_kelayakan("Magang", [RISET]).invoke({"kegiatan": "Magang", "sks_lulus": 72}))
    assert [h["nama_kegiatan"] for h in hasil["per_jenis"]] == [RISET]


def test_data_kurang_dan_disclaimer_satu_kali():
    hasil = cek_kelayakan("Magang", {"sks_lulus": 72})
    teks, guard = terapkan_guard("Anda layak.", ["cek_kelayakan"] * 2, hasil_kelayakan=[hasil, hasil])
    assert teks == format_hasil_kelayakan([hasil]) and not guard
    assert teks.count("Mohon sebutkan semester saat ini; IPK agar") == teks.count("Mohon sebutkan") == 1
    assert teks.count("keputusan resmi") == 1
    assert teks.count("**Cek kelayakan") == 3


def test_tenggat_riset_tanpa_tanggal_hitungan():
    hasil = json.loads(buat_cek_tenggat("Magang", [RISET]).invoke(
        {"kegiatan": "Magang", "id_tahapan": "laporan_magang", "tanggal_acuan": "2026-10-20"}))
    teks, _ = terapkan_guard("Tenggatnya 3 November 2026.", ["cek_tenggat"], hasil_tenggat=[hasil])
    assert teks.startswith("Magang Riset: laporan paling lambat 1 bulan")
    assert "2026" not in teks and "Independen" not in teks


def test_tenggat_tanpa_jenis_diberi_catatan():
    hasil = hitung_tenggat("Magang", "laporan_magang", "2026-10-20", "2026-10-25")
    teks = format_hasil_tenggat([hasil])
    assert "Laporan Magang Keprofesian" in teks and "2026-11-03" in teks
    assert "Magang Riset: laporan paling lambat 1 bulan" in teks and "Studi/Proyek Independen: mengikuti" in teks
