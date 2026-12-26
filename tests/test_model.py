"""Pemilihan model LLM oleh admin: hanya model lokal Ollama, berlaku global untuk get_llm."""

import pytest
from fastapi.testclient import TestClient

from db import database
from rag import generator


@pytest.fixture
def klien(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "uji.db"))
    database.initialize_db()
    from backend import main

    monkeypatch.setattr(main, "_model_lokal", lambda: ["llama3.2:3b", "qwen3.5:9b"])
    main.app.dependency_overrides[main.require_admin] = lambda: {"username": "uji"}
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_admin_ganti_model_dipakai_get_llm(klien):
    assert klien.put("/api/admin/model", json={"model": "llama3.2:3b"}).status_code == 200
    assert klien.get("/api/admin/models").json()["active"] == "llama3.2:3b"
    assert generator.get_llm().model == "llama3.2:3b"


def test_model_tidak_terpasang_ditolak(klien):
    before = generator.get_llm_model()
    assert klien.put("/api/admin/model", json={"model": "gpt-4"}).status_code == 400
    assert generator.get_llm_model() == before


def test_tanpa_login_ditolak(klien):
    from backend import main

    main.app.dependency_overrides.clear()
    assert klien.put("/api/admin/model", json={"model": "llama3.2:3b"}).status_code == 401
