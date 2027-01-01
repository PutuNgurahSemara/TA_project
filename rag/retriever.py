"""
retriever.py — Mengambil chunk paling relevan berdasarkan query user
menggunakan LangChain Chroma Retriever.

Mendukung:
- retrieve(query_text, top_k, kategori) -> fungsi retrieval BERSAMA untuk mode linier dan
  tool retrieve_dokumen (mode agentic), agar hasil kedua mode bisa dibandingkan secara adil.
- get_langchain_retriever(top_k) -> instance BaseRetriever LangChain untuk chain lanjutan
"""

from typing import Any, Optional
from langchain_core.retrievers import BaseRetriever
from rag import vectorstore
from config import JENIS_MAGANG, TOP_K, RELEVANCE_MAX_DISTANCE
from db.database import get_all_documents


def kenali_jenis(teks: str) -> list[str]:
    """Jenis magang (kunci JENIS_MAGANG) yang disebut di dalam teks; list kosong = tidak disebut."""
    teks = teks.lower()
    return [jenis for jenis, kata in JENIS_MAGANG.items() if any(k in teks for k in kata)]


def _cari_per_jenis(query_text: str, top_k: int, jenis: list[str]) -> list[tuple]:
    """
    Kategori Magang: top_k potongan dari SETIAP dokumen, agar satu panduan tidak menutupi jenis lain.
    `jenis` membatasi dokumen yang dicari; kosong = semua. Return [(Document, jarak, metadata jenis)].
    """
    hasil = []
    for dok in get_all_documents():
        if dok["kategori"] != "Magang":
            continue
        # Dokumen tanpa kata kunci menjadi jenis tersendiri dengan nama sesuai judulnya
        jenis_dok = (kenali_jenis(dok["judul"]) or [dok["judul"]])[0]
        if jenis and jenis_dok not in jenis:
            continue
        potongan = vectorstore.similarity_search(query_text, top_k=top_k, filter={"doc_id": dok["id"]})
        for i, (doc, jarak) in enumerate(sorted(potongan, key=lambda r: r[1]), 1):
            hasil.append((doc, jarak, {"jenis": jenis_dok, "peringkat_dokumen": i}))
    return hasil


def get_langchain_retriever(top_k: int = TOP_K) -> BaseRetriever:
    """
    Mengembalikan instance BaseRetriever bawaan LangChain.
    Sangat berguna jika programmer berikutnya ingin membuat LCEL chain / LangGraph.
    """
    vs = vectorstore.get_vectorstore()
    return vs.as_retriever(
        search_type="similarity",
        search_kwargs={"k": top_k},
    )


def retrieve(
    query_text: str,
    top_k: int = TOP_K,
    kategori: Optional[str] = None,
    max_distance: float = RELEVANCE_MAX_DISTANCE,
    jenis: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """
    Cari top-k chunk paling relevan di ChromaDB (koleksi memakai metrik cosine).

    ChromaDB mengembalikan JARAK cosine (= 1 - kemiripan cosine), bukan skor kemiripan:
    makin kecil jaraknya, makin relevan potongannya. Potongan dengan jarak di atas
    `max_distance` (RELEVANCE_MAX_DISTANCE di config.py) dibuang.

    Args:
        query_text:   Pertanyaan user dalam bahasa natural
        top_k:        Jumlah maksimum chunk yang dikembalikan
        kategori:     "TA" | "KP" | "Magang" untuk menyaring metadata `kategori`; None = semua
        max_distance: Ambang jarak maksimum
        jenis:        Khusus kategori Magang: jenis yang disebut mahasiswa (kenali_jenis); kosong = semua
                      jenis. top_k berlaku per dokumen.

    Returns:
        List of {chunk_id, nama_dokumen, kategori, halaman, kutipan, jarak, peringkat},
        urut dari paling relevan (peringkat 1). List kosong jika tidak ada yang lolos ambang.
        Kategori Magang: ditambah {jenis, peringkat_dokumen}.
    """
    if kategori == "Magang":
        results = _cari_per_jenis(query_text, top_k, jenis or [])
    else:
        filter_meta = {"kategori": kategori} if kategori else None
        results = [(d, s, {}) for d, s in vectorstore.similarity_search(query_text, top_k=top_k, filter=filter_meta)]

    chunks: list[dict[str, Any]] = []
    for doc, score, tambahan in sorted(results, key=lambda r: r[1]):
        if score > max_distance:
            continue
        meta = doc.metadata or {}
        chunks.append(
            {
                "chunk_id":     doc.id or f"{meta.get('doc_id')}__chunk_{meta.get('chunk_index')}",
                "nama_dokumen": meta.get("source", "Unknown"),
                "kategori":     meta.get("kategori"),
                "halaman":      meta.get("page_num"),
                "kutipan":      doc.page_content,
                "jarak":        round(float(score), 4),
                "peringkat":    len(chunks) + 1,
                **tambahan,
            }
        )

    return chunks
