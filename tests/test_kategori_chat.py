"""Test Tahap 4: mahasiswa memilih kategori sebelum bertanya (filter di mode linier & agentic)."""

import json

import pytest
from fastapi.testclient import TestClient

import config
from db import database
from rag import agent, pipeline
from rag.tools import RetrieveDokumenInput

AMBANG = config.RELEVANCE_MAX_DISTANCE


@pytest.fixture
def isi_toko(toko):
    toko.tambah("kp1", "KP", AMBANG - 0.2)
    toko.tambah("ta1", "TA", AMBANG - 0.3)
    toko.tambah("in1", "Insos", AMBANG - 0.25)
    return toko


# ── Mode linier ──────────────────────────────────────────────────────────────

@pytest.fixture
def generator_palsu(monkeypatch):
    diterima = {}

    def palsu(q, c, riwayat=None, kategori=None, jenis=None):
        diterima["kategori"] = kategori
        return iter(["ok"])

    monkeypatch.setattr(pipeline, "generate_answer_stream", palsu)
    return diterima


def test_linier_kategori_kp_hanya_chunk_kp(isi_toko, generator_palsu):
    hasil = pipeline.query_rag("syarat", mode="linier", kategori="KP")
    assert isi_toko.panggilan[-1]["filter"] == {"kategori": "KP"}
    assert hasil["hasil_retrieval"] and all(h["kategori"] == "KP" for h in hasil["hasil_retrieval"])
    assert generator_palsu["kategori"] == "KP"


def test_linier_semua_tanpa_filter(isi_toko, generator_palsu):
    hasil = pipeline.query_rag("syarat", mode="linier", kategori="Semua")
    assert isi_toko.panggilan[-1]["filter"] is None
    assert {h["kategori"] for h in hasil["hasil_retrieval"]} == {"KP", "TA", "Insos"}
    assert generator_palsu["kategori"] is None


# ── Mode agentic ─────────────────────────────────────────────────────────────

class AgenPalsu:
    """Agen palsu yang memanggil retrieve_dokumen sungguhan (tool hasil suntikan kode)."""

    def __init__(self, tools, system_prompt):
        self.tools = {t.name: t for t in tools}
        self.system_prompt = system_prompt

    def invoke(self, masukan, config=None):
        from langchain_core.messages import AIMessage, ToolMessage

        args = {"query": "syarat"}
        hasil = self.tools["retrieve_dokumen"].invoke(args)
        return {"messages": masukan["messages"] + [
            AIMessage(content="", tool_calls=[{"name": "retrieve_dokumen", "args": args, "id": "t1"}]),
            ToolMessage(content=hasil, name="retrieve_dokumen", tool_call_id="t1"),
            AIMessage(content="Jawaban dari dokumen."),
        ]}


@pytest.fixture
def agen_palsu(monkeypatch):
    dibuat = {}

    def buat(model, tools, system_prompt):
        dibuat["agen"] = AgenPalsu(tools, system_prompt)
        return dibuat["agen"]

    monkeypatch.setattr(agent, "create_agent", buat)
    monkeypatch.setattr(agent, "get_llm", lambda: object())
    return dibuat


def test_agentic_semua_tanpa_filter(isi_toko, agen_palsu):
    pipeline.query_rag("syarat", mode="agentic", kategori="Semua")
    assert isi_toko.panggilan[-1]["filter"] is None
    assert "Semua kategori" in agen_palsu["agen"].system_prompt


def test_skema_retrieve_hanya_query():
    assert list(RetrieveDokumenInput.model_fields) == ["query"]


@pytest.mark.parametrize("mode", ["linier", "agentic"])
def test_top_k_berlaku_di_kedua_mode(toko, generator_palsu, agen_palsu, mode):
    for i in range(6):
        toko.tambah(f"ta{i}", "TA", AMBANG - 0.1)
    hasil = pipeline.query_rag("syarat", top_k=3, mode=mode, kategori="TA")
    assert toko.panggilan[-1]["top_k"] == 3 and len(hasil["hasil_retrieval"]) == 3


@pytest.mark.parametrize("kategori", ["KP", "Insos"])
def test_agentic_kategori_disuntik_kode(isi_toko, agen_palsu, kategori):
    hasil = pipeline.query_rag("syarat", mode="agentic", kategori=kategori)
    assert isi_toko.panggilan[-1]["filter"] == {"kategori": kategori}
    assert hasil["hasil_retrieval"] and all(h["kategori"] == kategori for h in hasil["hasil_retrieval"])
    assert f"KATEGORI DIPILIH: {kategori}" in agen_palsu["agen"].system_prompt


# ── Validasi nilai kategori di endpoint chat ─────────────────────────────────

@pytest.fixture
def klien(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "uji.db"))
    from backend import main

    database.initialize_db()
    monkeypatch.setattr(config, "CHAT_ACCESS_KEY", "")
    monkeypatch.setattr(config, "EVAL_LOGGING", True)
    main.chat_limiter.records.clear()  # rate limit per IP tidak boleh terbawa antar-test
    return main, TestClient(main.app)


@pytest.mark.parametrize("body", [
    {"question": "syarat KP?"},                      # tanpa kategori
    {"question": "syarat KP?", "kategori": "Umum"},  # nilai tidak valid
    {"question": "syarat KP?", "kategori": "kp"},    # huruf harus persis
])
def test_chat_kategori_tidak_valid_422(klien, body):
    _, c = klien
    assert c.post("/api/chat", json=body).status_code == 422


def test_chat_kategori_diteruskan_dan_dicatat(klien, monkeypatch):
    main, c = klien
    diterima = {}

    def query_palsu(q, top_k=None, riwayat=None, kategori=None):
        diterima["kategori"] = kategori
        return {"answer_stream": iter(["ok"]), "sources": [], "chunks_found": 0, "mode": "linier",
                "tool_dipanggil": ["retrieve_dokumen"], "hasil_retrieval": [], "guard_aktif": False}

    monkeypatch.setattr(main, "query_rag", query_palsu)
    r = c.post("/api/chat", json={"question": "Apa itu IS Capstone?", "kategori": "IS Capstone"})
    assert r.status_code == 200 and "event: done" in r.text
    assert diterima["kategori"] == "IS Capstone"

    with database._get_conn() as conn:
        assert conn.execute("SELECT kategori FROM eval_log").fetchone()["kategori"] == "IS Capstone"


def test_health_mengirim_pilihan_kategori(klien, monkeypatch):
    _, c = klien
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **kw: (_ for _ in ()).throw(requests.RequestException()))
    assert c.get("/api/health").json()["kategori_chat"] == ["TA", "KP", "Magang", "Insos", "IS Capstone", "Semua"]
