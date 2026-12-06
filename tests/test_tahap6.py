"""Test Tahap 6: pembersihan teks PDF dan antrean pemanggilan LLM."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

import config
from db import database
from rag.parser import bersihkan_halaman


# ── Pembersihan nomor halaman & header/footer ────────────────────────────────

def halaman(n: int, isi: str) -> dict:
    return {
        "text": f"Panduan Kerja Praktik ITK 2025\n{isi}\n| No | Syarat |\n| :--- | :--- |\n| 12 | 72 SKS |\n{n}",
        "page_num": n,
        "source": "kp.pdf",
    }


def test_nomor_halaman_dan_header_berulang_dibuang_tabel_utuh():
    hasil = bersihkan_halaman([halaman(n, f"Isi halaman {n}.") for n in range(1, 5)])
    for i, h in enumerate(hasil, start=1):
        baris = h["text"].splitlines()
        assert "Panduan Kerja Praktik ITK 2025" not in baris
        assert str(i) not in baris
        assert f"Isi halaman {i}." in baris
        # baris tabel tetap utuh, termasuk sel yang hanya berisi angka dan baris pemisah berulang
        assert "| 12 | 72 SKS |" in baris and "| :--- | :--- |" in baris


@pytest.mark.parametrize("baris", ["12", "- 12 -", "Halaman 12", "Hal. 3 dari 40", "12/40"])
def test_pola_nomor_halaman(baris):
    [h] = bersihkan_halaman([{"text": f"Isi.\n{baris}", "page_num": 1, "source": "a.pdf"}])
    assert h["text"] == "Isi."


def test_header_tidak_dibuang_bila_tidak_lebih_dari_separuh_halaman():
    pages = [{"text": f"{'Judul Bab' if n < 2 else 'Lain'}\nIsi {n}", "page_num": n, "source": "a.pdf"}
             for n in range(4)]  # muncul di 2 dari 4 halaman = tepat separuh, bukan lebih
    assert all(h["text"].startswith(("Judul Bab", "Lain")) for h in bersihkan_halaman(pages))


def test_dokumen_pendek_tidak_terkikis():
    pages = [{"text": "Judul Sama\nIsi berbeda " + str(n), "page_num": n, "source": "a.pdf"} for n in range(2)]
    assert all("Judul Sama" in h["text"] for h in bersihkan_halaman(pages))


def test_baris_sama_di_tengah_halaman_tidak_dibuang():
    teks = "Panduan KP\na\nb\nc\nPanduan KP\nd\ne\nf\n{n}"
    pages = [{"text": teks.format(n=n), "page_num": n, "source": "a.pdf"} for n in range(1, 4)]
    for h in bersihkan_halaman(pages):
        assert h["text"].splitlines().count("Panduan KP") == 1  # yang di tepi atas dibuang, di tengah tetap


# ── Antrean (semaphore) ──────────────────────────────────────────────────────

@pytest.fixture
def klien(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "uji.db"))
    from backend import main

    database.initialize_db()
    monkeypatch.setattr(config, "CHAT_ACCESS_KEY", "")
    monkeypatch.setattr(config, "EVAL_LOGGING", False)
    monkeypatch.setattr(main, "llm_semaphore", threading.Semaphore(1))
    main.chat_limiter.records.clear()
    return main, TestClient(main.app)


def test_tiga_permintaan_bersamaan_berurutan_tanpa_error(klien, monkeypatch):
    main, c = klien
    kunci = threading.Lock()
    status = {"aktif": 0, "maks": 0}

    def query_lambat(q, top_k=None, riwayat=None, kategori=None):
        def stream():
            with kunci:
                status["aktif"] += 1
                status["maks"] = max(status["maks"], status["aktif"])
            time.sleep(0.3)
            with kunci:
                status["aktif"] -= 1
            yield "ok"
        return {"answer_stream": stream(), "sources": [], "chunks_found": 0, "mode": "linier",
                "tool_dipanggil": [], "hasil_retrieval": [], "guard_aktif": False}

    monkeypatch.setattr(main, "query_rag", query_lambat)
    hasil = [None] * 3

    def kirim(i):
        hasil[i] = c.post("/api/chat", json={"question": f"tanya {i}", "kategori": "KP"})

    utas = [threading.Thread(target=kirim, args=(i,)) for i in range(3)]
    for u in utas:
        u.start()
    for u in utas:
        u.join()

    assert all(r.status_code == 200 and "event: done" in r.text and "event: error" not in r.text for r in hasil)
    assert status["maks"] == 1  # tidak pernah lebih dari satu pemanggilan LLM bersamaan
    assert sum("Menunggu antrean" in r.text for r in hasil) >= 1


def test_status_awal_netral_di_mode_agentic(klien, monkeypatch):
    main, c = klien
    monkeypatch.setattr(config, "RETRIEVAL_MODE", "agentic")
    monkeypatch.setattr(main, "query_rag", lambda q, **kw: {
        "answer_stream": iter(["ok"]), "sources": [], "chunks_found": 0, "mode": "agentic",
        "tool_dipanggil": [], "hasil_retrieval": [], "guard_aktif": False})
    r = c.post("/api/chat", json={"question": "Halo", "kategori": "KP"})
    assert "Memproses pertanyaan..." in r.text and "Mencari konteks" not in r.text


def test_header_dengan_nomor_halaman_menempel_dibuang():
    pages = [{"text": f"Panduan KP ITK - {n}\nIsi halaman {n}.", "page_num": n, "source": "a.pdf"} for n in range(1, 4)]
    assert [h["text"] for h in bersihkan_halaman(pages)] == [f"Isi halaman {n}." for n in range(1, 4)]
