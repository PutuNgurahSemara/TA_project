"""Test Tahap 1: kategori, judul, dan versi dokumen (validasi unggah, metadata chunk, migrasi kolom)."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

import config
from db import database
from rag import pipeline, vectorstore


@pytest.fixture
def db_sementara(monkeypatch, tmp_path):
    """Arahkan SQLite ke file sementara agar data.db asli tidak tersentuh."""
    path = str(tmp_path / "uji.db")
    monkeypatch.setattr(database, "DB_PATH", path)
    return path


# ── Migrasi kolom ────────────────────────────────────────────────────────────

def test_migrasi_db_lama_tetap_terbaca(db_sementara):
    conn = sqlite3.connect(db_sementara)
    conn.execute(
        "CREATE TABLE documents (id TEXT PRIMARY KEY, name TEXT NOT NULL, file_path TEXT NOT NULL,"
        " upload_date TEXT NOT NULL, chunk_count INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute("INSERT INTO documents VALUES ('d1', 'lama.pdf', 'x.pdf', '2026-01-01', 3)")
    conn.commit()
    conn.close()

    database.initialize_db()
    database.initialize_db()  # dipanggil ulang tidak boleh gagal (kolom sudah ada)

    [doc] = database.get_all_documents()
    assert doc["name"] == "lama.pdf"
    assert doc["versi"] == 1
    assert doc["judul"] is None and doc["kategori"] is None


# ── Metadata chunk ───────────────────────────────────────────────────────────

class KoleksiPalsu:
    def __init__(self):
        self.metadatas = []

    def add(self, ids, documents, embeddings, metadatas):
        self.metadatas.extend(metadatas)


def test_ingest_menyimpan_kategori_dan_versi(monkeypatch, db_sementara):
    database.initialize_db()
    koleksi = KoleksiPalsu()
    monkeypatch.setattr(vectorstore, "get_vectorstore", lambda: None)
    monkeypatch.setattr(vectorstore, "get_collection", lambda: koleksi)
    monkeypatch.setattr(pipeline, "parse_document", lambda p: [{"text": "isi panduan " * 200, "page_num": 1}])
    monkeypatch.setattr(pipeline, "embed_batch", lambda teks: [[0.0]] * len(teks))

    # Nama file berisi "KP" untuk memastikan kategori tidak lagi ditebak dari nama file
    n = pipeline.ingest_document("x.pdf", "d1", "Panduan KP.pdf", judul="Panduan Insos", kategori="Insos")

    assert n == len(koleksi.metadatas) > 0
    for m in koleksi.metadatas:
        assert m["kategori"] == "Insos" and m["versi"] == 1
        assert {"doc_id", "source", "page_num", "chunk_index"} <= m.keys()
    [doc] = database.get_all_documents()
    assert (doc["judul"], doc["kategori"], doc["versi"]) == ("Panduan Insos", "Insos", 1)
    assert doc["tanggal_pembaruan"]


# ── Validasi form unggah ─────────────────────────────────────────────────────

@pytest.fixture
def klien(monkeypatch, db_sementara, tmp_path):
    from backend import main

    database.initialize_db()
    monkeypatch.setattr(config, "DOCS_DIR", str(tmp_path / "docs"))
    main.app.dependency_overrides[main.require_admin] = lambda: {"username": "uji"}
    yield main, TestClient(main.app)
    main.app.dependency_overrides.clear()


def unggah(c, **form):
    return c.post("/api/admin/upload", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}, data=form)


@pytest.mark.parametrize("form", [
    {"kategori": "TA"},                       # tanpa judul
    {"judul": "   ", "kategori": "TA"},       # judul spasi saja
    {"judul": "x" * 201, "kategori": "TA"},   # judul terlalu panjang
    {"judul": "Panduan"},                     # tanpa kategori
    {"judul": "Panduan", "kategori": "Umum"}, # kategori tidak valid
])
def test_unggah_form_tidak_valid_400(klien, monkeypatch, form):
    main, c = klien
    monkeypatch.setattr(main, "ingest_document", lambda **kw: pytest.fail("ingest tidak boleh dipanggil"))
    r = unggah(c, **form)
    assert r.status_code == 400


def test_unggah_valid_meneruskan_judul_kategori(klien, monkeypatch):
    main, c = klien
    diterima = {}
    monkeypatch.setattr(main, "ingest_document", lambda **kw: diterima.update(kw) or 4)
    r = unggah(c, judul=" Panduan Insos ", kategori="Insos")
    assert r.status_code == 200
    assert (diterima["judul"], diterima["kategori"]) == ("Panduan Insos", "Insos")


def test_unggah_pdf_tanpa_teks_400(klien, monkeypatch):
    main, c = klien

    def gagal(**kw):
        raise ValueError("Dokumen tidak mengandung teks yang bisa diekstrak.")

    monkeypatch.setattr(main, "ingest_document", gagal)
    r = unggah(c, judul="Pindaian", kategori="TA")
    assert r.status_code == 400
    assert "hasil pemindaian" in r.json()["detail"]


BUKAN_PDF = [
    ("a.docx", b"PK\x03\x04 isi docx"),
    ("a.txt", b"isi teks"),
    ("samaran.pdf", b"PK\x03\x04 isi docx"),  # .docx yang diganti nama
]


@pytest.mark.parametrize("nama, isi", BUKAN_PDF)
def test_unggah_bukan_pdf_400_tanpa_sisa_berkas(klien, monkeypatch, tmp_path, nama, isi):
    main, c = klien
    monkeypatch.setattr(main, "ingest_document", lambda **kw: pytest.fail("ingest tidak boleh dipanggil"))
    r = c.post("/api/admin/upload", files={"file": (nama, isi)}, data={"judul": "Panduan", "kategori": "TA"})
    assert r.status_code == 400 and r.json()["detail"] == "Hanya berkas PDF yang diterima."
    assert not list(tmp_path.glob("docs/*"))


@pytest.mark.parametrize("nama, isi", BUKAN_PDF)
def test_ganti_bukan_pdf_400_versi_lama_utuh(klien, monkeypatch, tmp_path, nama, isi):
    main, c = klien
    lama = tmp_path / "lama.pdf"
    lama.write_bytes(b"%PDF-1.4 lama")
    database.add_document_record("d1", "lama.pdf", str(lama), 3, "Panduan", "KP", 1)
    sebelum = database.get_document("d1")
    monkeypatch.setattr(main, "ganti_dokumen", lambda **kw: pytest.fail("ganti tidak boleh dipanggil"))
    r = c.put("/api/admin/documents/d1", files={"file": (nama, isi)})
    assert r.status_code == 400 and r.json()["detail"] == "Hanya berkas PDF yang diterima."
    assert lama.read_bytes() == b"%PDF-1.4 lama" and database.get_document("d1") == sebelum
    assert not list(tmp_path.glob("docs/*"))


def test_berkas_pdf_tersimpan_utuh(klien, monkeypatch):
    """Pembacaan penanda %PDF- tidak boleh memotong awal berkas yang disimpan."""
    main, c = klien
    tersimpan = {}

    def ingest_palsu(**kw):
        with open(kw["file_path"], "rb") as f:
            tersimpan["isi"] = f.read()
        return 1

    monkeypatch.setattr(main, "ingest_document", ingest_palsu)
    assert unggah(c, judul="Panduan", kategori="IS Capstone").status_code == 200
    assert tersimpan["isi"] == b"%PDF-1.4"


def test_daftar_dokumen_menyertakan_kategori_resmi(klien):
    _, c = klien
    r = c.get("/api/admin/documents")
    assert r.status_code == 200
    assert r.json()["kategori"] == config.KATEGORI_DOKUMEN


# ── Tahap 3: ganti dokumen dengan versi terbaru ──────────────────────────────

class VektorPalsu:
    """Pengganti ChromaDB: mendukung add (koleksi), get(where=doc_id), delete(ids), dan pencarian."""

    def __init__(self):
        self.data: dict[str, tuple[str, dict]] = {}  # id -> (teks, metadata)
        self._collection = self

    def add(self, ids, documents, embeddings, metadatas):
        for i, t, m in zip(ids, documents, metadatas):
            assert i not in self.data, f"ID chunk bentrok: {i}"
            self.data[i] = (t, m)

    def get(self, where, include=None):
        doc_id = where["doc_id"]
        ids = [i for i, (_, m) in self.data.items() if m.get("doc_id") == doc_id]
        return {"ids": ids, "metadatas": [self.data[i][1] for i in ids]}

    def delete(self, ids):
        for i in ids:
            self.data.pop(i, None)

    def cari(self, query_text, top_k=5, filter=None):
        from langchain_core.documents import Document
        return [(Document(id=i, page_content=t, metadata=m), 0.1) for i, (t, m) in self.data.items()][:top_k]


@pytest.fixture
def vektor(monkeypatch, db_sementara):
    database.initialize_db()
    vp = VektorPalsu()
    monkeypatch.setattr(vectorstore, "get_vectorstore", lambda: vp)
    monkeypatch.setattr(vectorstore, "similarity_search", vp.cari)
    monkeypatch.setattr(pipeline, "embed_batch", lambda teks: [[0.0]] * len(teks))
    return vp


def pasang_isi(monkeypatch, teks):
    monkeypatch.setattr(pipeline, "parse_document", lambda p: [{"text": (teks + " ") * 40, "page_num": 1}] if teks else [])


def test_ganti_sukses_hanya_versi_baru_yang_tersisa(monkeypatch, vektor):
    from rag.retriever import retrieve

    pasang_isi(monkeypatch, "isi versi satu")
    pipeline.ingest_document("v1.pdf", "d1", "lama.pdf", judul="Panduan KP", kategori="KP")
    # chunk lama dari sebelum Tahap 1 (tanpa metadata versi) juga harus ikut terhapus
    vektor.data["d1__chunk_9"] = ("chunk warisan", {"doc_id": "d1", "kategori": "KP"})
    upload_awal = database.get_document("d1")["upload_date"]

    pasang_isi(monkeypatch, "isi versi dua")
    pipeline.ganti_dokumen("d1", "v2.pdf", "baru.pdf", judul="Panduan KP", kategori="KP", versi_baru=2)

    assert {m["versi"] for _, m in vektor.data.values()} == {2}
    hasil = retrieve("apa saja", kategori=None)
    assert hasil and all("versi dua" in h["kutipan"] for h in hasil)
    doc = database.get_document("d1")
    assert (doc["versi"], doc["name"], doc["file_path"], doc["kategori"]) == (2, "baru.pdf", "v2.pdf", "KP")
    assert doc["upload_date"] == upload_awal


def test_ganti_gagal_versi_lama_utuh(monkeypatch, vektor):
    pasang_isi(monkeypatch, "isi versi satu")
    pipeline.ingest_document("v1.pdf", "d1", "lama.pdf", judul="Panduan", kategori="TA")
    sebelum = dict(vektor.data)

    pasang_isi(monkeypatch, "")  # file baru tanpa teks
    with pytest.raises(ValueError):
        pipeline.ganti_dokumen("d1", "v2.pdf", "pindaian.pdf", judul="Panduan", kategori="TA", versi_baru=2)

    assert vektor.data == sebelum
    doc = database.get_document("d1")
    assert (doc["versi"], doc["name"]) == (1, "lama.pdf")


def test_hapus_menghapus_semua_versi(monkeypatch, vektor):
    pasang_isi(monkeypatch, "isi")
    pipeline.ingest_document("v1.pdf", "d1", "a.pdf", judul="A", kategori="TA")
    pipeline.ingest_document("v1.pdf", "d2", "b.pdf", judul="B", kategori="TA")
    vektor.data["d1__v2__chunk_0"] = ("sisa versi lain", {"doc_id": "d1", "versi": 2})

    pipeline.delete_document("d1")

    assert all(m["doc_id"] == "d2" for _, m in vektor.data.values())
    assert database.get_document("d1") is None


def test_endpoint_ganti(klien, monkeypatch, tmp_path):
    main, c = klien
    lama = tmp_path / "lama.pdf"
    lama.write_bytes(b"%PDF lama")
    database.add_document_record("d1", "lama.pdf", str(lama), 3, "Panduan", "KP", 1)
    kirim = lambda doc_id="d1", **form: c.put(
        f"/api/admin/documents/{doc_id}", files={"file": ("baru.pdf", b"%PDF-1.4", "application/pdf")}, data=form
    )

    assert kirim("tidak-ada").status_code == 404

    def gagal(**kw):
        raise ValueError("tanpa teks")
    monkeypatch.setattr(main, "ganti_dokumen", gagal)
    r = kirim()
    assert r.status_code == 400 and "hasil pemindaian" in r.json()["detail"]
    assert lama.exists()

    diterima = {}
    monkeypatch.setattr(main, "ganti_dokumen", lambda **kw: diterima.update(kw) or 5)
    r = kirim()
    assert r.status_code == 200 and r.json()["versi"] == 2
    assert (diterima["kategori"], diterima["judul"], diterima["versi_baru"]) == ("KP", "Panduan", 2)
    assert not lama.exists()
