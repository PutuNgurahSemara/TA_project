"""
generator.py — Membangun prompt dan memanggil LLM Ollama menggunakan LangChain ChatOllama
untuk menghasilkan jawaban berbasis konteks RAG.

Mendukung:
- ChatOllama dari library resmi langchain_ollama
- LCEL pipeline standar (ChatPromptTemplate | ChatOllama | StrOutputParser)
- Generator streaming token real-time
"""

from typing import Any, Generator, Optional
from langchain_ollama import ChatOllama
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from config import JENIS_MAGANG, OLLAMA_BASE_URL, LLM_MODEL
from db.database import get_setting

# ── System Prompt ─────────────────────────────────────────────────────────────
PENOLAKAN_STANDAR = (
    "Maaf, saya hanya dapat menjawab pertanyaan seputar Tugas Akhir, Kerja Praktik, "
    "Magang, Inovasi Sosial, dan IS Capstone berdasarkan dokumen pedoman yang tersedia."
)
CAKUPAN = "Tugas Akhir (TA), Kerja Praktik (KP), Magang, Inovasi Sosial (Insos), dan IS Capstone"
TIDAK_DITEMUKAN = "Maaf, informasi tersebut tidak ditemukan dalam dokumen yang tersedia."

SYSTEM_PROMPT = f"""Kamu adalah asisten AI yang menjawab pertanyaan mahasiswa tentang {CAKUPAN} berdasarkan dokumen pedoman.

ATURAN WAJIB:
1. Jawab HANYA berdasarkan informasi yang ada dalam konteks dokumen yang diberikan.
2. Jika informasi tidak ditemukan dalam konteks, jawab persis: "{TIDAK_DITEMUKAN}"
3. Jika pertanyaan di luar cakupan TA, KP, Magang, Insos, dan IS Capstone, jawab persis: "{PENOLAKAN_STANDAR}"
4. JANGAN mengarang, menambah, atau mengasumsikan informasi di luar konteks.
5. Sertakan nama dokumen dan kutipan singkat sumber pada jawaban, contoh: (Sumber: <nama dokumen>, hal. <n>: "<kutipan>").
6. Jawab dalam Bahasa Indonesia yang jelas, ringkas, dan profesional.
7. Jika menyebutkan daftar jenis, kategori, klasifikasi, atau poin-poin, SELALU gunakan format bullet list markdown (- ...) atau nomor (1., 2., ...) secara konsisten untuk setiap item agar terstruktur rapi.
"""



def keterangan_kategori(kategori: Optional[str]) -> str:
    """Baris tambahan system prompt: kategori dokumen yang sedang dipilih mahasiswa (None = semua)."""
    if not kategori:
        return (
            "\nKATEGORI DIPILIH: Semua kategori dokumen. "
            "Jika pertanyaan tentang magang, akhiri jawaban dengan saran memilih kategori Magang "
            "untuk melihat ketentuan semua jenis magang."
        )
    return (
        f"\nKATEGORI DIPILIH: {kategori}. Dokumen yang dicari hanya dari kategori {kategori}. "
        "Jika pertanyaan jelas tentang kategori lain, sarankan mahasiswa mengganti pilihan kategori."
    )


def instruksi_magang(jenis: list[str]) -> str:
    """Baris tambahan system prompt kategori Magang; `jenis` = jenis yang disebut mahasiswa (kosong = semua)."""
    if jenis:
        return f"\nJENIS MAGANG: mahasiswa menanyakan {' dan '.join(jenis)}. Jawab untuk jenis itu saja."
    return (
        "\nJENIS MAGANG: kategori Magang terdiri dari beberapa jenis dengan panduan masing-masing ("
        + ", ".join(JENIS_MAGANG) + "), dan mahasiswa tidak menyebut jenisnya. Untuk pertanyaan informasi:\n"
        "- Jawab untuk SETIAP jenis secara terpisah, dengan nama jenis sebagai judul, dan sertakan sumber masing-masing.\n"
        "- Jenis setiap potongan dokumen tertulis pada keterangan jenis-nya. JANGAN mencampur ketentuan antarjenis.\n"
        "- Jika panduan suatu jenis tidak memuat informasinya, tulis bahwa informasi itu tidak ditemukan di panduan jenis tersebut."
    )


_llm: Optional[ChatOllama] = None


def get_llm_model() -> str:
    """Model LLM aktif: pilihan admin (tabel settings), atau LLM_MODEL dari config bila belum diatur."""
    return get_setting("llm_model") or LLM_MODEL


def get_llm() -> ChatOllama:
    """
    Singleton ChatOllama dari LangChain; dibuat ulang bila admin mengganti model.
    """
    global _llm
    model = get_llm_model()
    if _llm is None or _llm.model != model:
        _llm = ChatOllama(
            base_url=OLLAMA_BASE_URL,
            model=model,
            reasoning=False,
            temperature=0.1,
            top_p=0.9,
            num_predict=2048,
            num_ctx=8192,  # bawaan Ollama 4096 memotong konteks Magang (3 × k potongan)
        )
    return _llm


def format_chunks_context(chunks: list[dict[str, Any]]) -> str:
    """
    Format list chunk menjadi string konteks terstruktur.
    """
    if not chunks:
        return "Tidak ada potongan dokumen yang relevan (tidak ditemukan di dokumen)."

    parts = []
    for i, chunk in enumerate(chunks, 1):
        parts.append(
            f"[Dokumen {i} | {'Jenis: ' + chunk['jenis'] + ' | ' if chunk.get('jenis') else ''}File: {chunk.get('nama_dokumen', 'Unknown')} | Hal. {chunk.get('halaman') or '-'}]\n"
            f"{chunk.get('kutipan', '')}"
        )
    return "\n\n---\n\n".join(parts)


def build_prompt(question: str, chunks: list[dict[str, Any]]) -> str:
    """
    Susun user prompt RAG dengan konteks chunk dan pertanyaan user.
    """
    context_text = format_chunks_context(chunks)
    return (
        f"KONTEKS DOKUMEN:\n"
        f"{'='*60}\n"
        f"{context_text}\n"
        f"{'='*60}\n\n"
        f"PERTANYAAN: {question}\n\n"
        f"Langsung berikan jawaban berdasarkan konteks dokumen di atas secara jelas dan terstruktur:"
    )


def get_rag_chain():
    """
    Menyediakan chain LCEL standar (LangChain Expression Language)
    untuk kebutuhan pengembang berikutnya / integrasi aplikasi besar.
    """
    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", "KONTEKS DOKUMEN:\n============================================================\n{context}\n============================================================\n\nPERTANYAAN: {question}\n\nLangsung berikan jawaban berdasarkan konteks dokumen di atas secara jelas dan terstruktur:"),
    ])
    llm = get_llm()
    return prompt | llm | StrOutputParser()


def riwayat_ke_messages(riwayat: Optional[list[dict[str, str]]]) -> list:
    """Ubah riwayat sesi [{peran: "user"|"asisten", isi}] menjadi pesan LangChain."""
    return [
        HumanMessage(content=r["isi"]) if r["peran"] == "user" else AIMessage(content=r["isi"])
        for r in (riwayat or [])
    ]


def generate_answer_stream(
    question: str,
    chunks: list[dict[str, Any]],
    riwayat: Optional[list[dict[str, str]]] = None,
    kategori: Optional[str] = None,
    jenis: Optional[list[str]] = None,
) -> Generator[str, None, None]:
    """
    Panggil LLM Ollama via LangChain secara streaming, yield token jawaban satu per satu.
    `kategori` (None = semua) dan `jenis` magang yang disebut mahasiswa dicantumkan di system prompt.

    Yields:
        Token/kata jawaban secara real-time
    """
    llm = get_llm()
    user_content = build_prompt(question, chunks)
    sistem = SYSTEM_PROMPT + keterangan_kategori(kategori)
    if kategori == "Magang":
        sistem += instruksi_magang(jenis or [])
    messages = [
        SystemMessage(content=sistem),
        *riwayat_ke_messages(riwayat),
        HumanMessage(content=user_content),
    ]

    try:
        for chunk in llm.stream(messages):
            token = chunk.content if isinstance(chunk.content, str) else str(chunk.content)
            if token:
                yield token
    except Exception as e:
        err_msg = str(e)
        if "Connection" in err_msg or "Failed to establish" in err_msg:
            yield "\n\n❌ **Error**: Tidak bisa terhubung ke Ollama. Pastikan Ollama sedang berjalan."
        else:
            yield f"\n\n❌ **Error**: {err_msg}"


def generate_answer(question: str, chunks: list[dict[str, Any]]) -> str:
    """Generate jawaban lengkap (non-streaming). Berguna untuk testing."""
    return "".join(generate_answer_stream(question, chunks))
