"""
backend/main.py — FastAPI Application untuk Chatbot RAG Tugas Akhir.

Menyediakan:
  - REST API untuk Chat (SSE streaming response dari Ollama qwen3.5:9b)
  - REST API untuk Admin (Autentikasi, Upload Dokumen, Manajemen Dokumen, Statistik)
  - Static file serving untuk Frontend (HTML, CSS, JS) di port tetap 8000
"""

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

import config
from auth import (
    create_session_token,
    get_session_user,
    revoke_session_token,
    verify_admin_credentials,
    generate_hash,
)
from db.database import (
    add_eval_log,
    delete_document_record,
    get_all_documents,
    get_document,
    get_stats,
    initialize_db,
    get_all_admins,
    get_admin_by_id,
    get_admin_by_username,
    create_admin,
    update_admin,
    delete_admin,
    count_superadmins,
    set_setting,
)
from rag.generator import get_llm_model
from rag.pipeline import delete_document, ganti_dokumen, ingest_document, query_rag
from backend.security import InMemoryRateLimiter, get_client_ip

# Antrean: batasi pemanggilan LLM yang berjalan bersamaan (KN-06); permintaan lain menunggu
llm_semaphore = threading.Semaphore(config.LLM_MAX_CONCURRENT)

# Inisialisasi DB SQLite saat startup
initialize_db()

# Inisialisasi FastAPI tanpa mengekspos dokumentasi Swagger / OpenAPI ke publik
app = FastAPI(
    title="Chatbot RAG API",
    description="Backend API untuk Chatbot RAG Tugas Akhir",
    version="2.0.0",
    docs_url=None,     # Matikan Swagger UI di /docs
    redoc_url=None,    # Matikan Redoc di /redoc
    openapi_url=None,  # Matikan schema di /openapi.json
)

# Inisialisasi Rate Limiter berbasis IP (mendukung Cloudflare)
chat_limiter = InMemoryRateLimiter(
    requests_limit=config.RATE_LIMIT_CHAT_PER_MINUTE,
    window_seconds=60,
)
login_limiter = InMemoryRateLimiter(
    requests_limit=5,
    window_seconds=60,
)


# CORS Middleware (mendukung jika frontend dibuka dari origin berbeda)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,  # auth memakai header Bearer, bukan cookie
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_cache_control_headers(request: Request, call_next):
    """Cegah caching browser yang membuat kode JS/CSS lama tetap aktif."""
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static") or path in ["/", "/admin"]:
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


# ── Dependency: Admin Auth ───────────────────────────────────────────────────

def require_admin(authorization: Optional[str] = Header(None)) -> dict:
    """Validasi Bearer token pada header Authorization dan kembalikan profil user."""
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Header Authorization dibutuhkan.",
        )
    
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Format Authorization harus: Bearer <token>",
        )
    
    token = parts[1]
    user = get_session_user(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesi tidak valid atau telah kedaluwarsa. Silakan login kembali.",
        )
    return user


def require_superadmin(user: dict = Depends(require_admin)) -> dict:
    """Validasi bahwa akun yang sedang login memiliki hak akses Super Admin."""
    if user.get("role") != "superadmin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak. Fitur ini hanya dapat diakses oleh Super Admin.",
        )
    return user


# ── Schemas ──────────────────────────────────────────────────────────────────

class PesanRiwayat(BaseModel):
    peran: Literal["user", "asisten"]
    isi: str = Field(max_length=4000)


# Pilihan kategori di chat: kategori dokumen + "Semua" (tanpa filter kategori)
KATEGORI_CHAT = [*config.KATEGORI_DOKUMEN, "Semua"]


class ChatRequest(BaseModel):
    question: str
    # Kategori pilihan mahasiswa (wajib); divalidasi terhadap config agar satu sumber kebenaran
    kategori: str
    top_k: Optional[int] = Field(config.TOP_K, ge=1, le=20)
    # Id pertanyaan uji untuk log evaluasi (opsional, tidak dikirim oleh frontend biasa)
    id_pertanyaan: Optional[str] = Field(None, max_length=100)
    # Riwayat percakapan sesi ini saja (dari memori tab browser); tidak pernah disimpan
    riwayat: list[PesanRiwayat] = Field(default_factory=list, max_length=6)

    @field_validator("kategori")
    @classmethod
    def _kategori_valid(cls, v: str) -> str:
        if v not in KATEGORI_CHAT:
            raise ValueError(f"Kategori harus salah satu dari: {', '.join(KATEGORI_CHAT)}.")
        return v


class LoginRequest(BaseModel):
    username: str
    password: str


class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "admin"  # "superadmin" atau "admin"


class ModelRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=200)


class UpdateUserRequest(BaseModel):
    role: Optional[str] = None
    password: Optional[str] = None


# ── Health & Status Endpoints ────────────────────────────────────────────────

@app.get("/api/health")
def get_health():
    """Cek kesehatan sistem dan koneksi dependensi."""
    import requests

    ollama_ok = False
    try:
        r = requests.get(f"{config.OLLAMA_BASE_URL}/api/tags", timeout=3)
        ollama_ok = r.status_code == 200
    except Exception:
        ollama_ok = False

    stats = get_stats()

    return {
        "status": "online",
        "ollama": {
            "connected": ollama_ok,
            "llm_model": get_llm_model(),
            "embed_model": config.EMBED_MODEL,
        },
        "database": {
            "documents_count": stats["document_count"],
            "total_chunks": stats["total_chunks"],
        },
        "security": {
            "access_key_required": bool(config.CHAT_ACCESS_KEY),
        },
        "kategori_chat": KATEGORI_CHAT,
    }


# ── Chat Endpoint (Streaming SSE) ────────────────────────────────────────────

@app.post("/api/chat")
def chat_stream(req: ChatRequest, request: Request):
    """
    Streaming response RAG menggunakan Server-Sent Events (SSE).
    Dilengkapi Rate Limiting dan proteksi Access Key opsional.
    """
    waktu_mulai = time.perf_counter()
    client_ip = get_client_ip(request)

    # 1. Rate Limiting Protection (Anti-Spam / Anti-Overload)
    allowed, retry_after = chat_limiter.is_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Terlalu banyak permintaan dari IP Anda. Mohon tunggu {retry_after} detik sebelum bertanya lagi.",
            headers={"Retry-After": str(retry_after)},
        )

    # 2. Access Key Verification (jika diaktifkan di .env)
    if config.CHAT_ACCESS_KEY:
        client_key = request.headers.get("x-access-key", "").strip()
        if client_key != config.CHAT_ACCESS_KEY:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Kode akses chat tidak valid atau belum diisi.",
            )

    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Pertanyaan tidak boleh kosong.")

    def event_generator():
        # Bila slot LLM penuh, beri tahu klien lalu tunggu giliran (tidak ada permintaan yang ditolak)
        if not llm_semaphore.acquire(blocking=False):
            status_antre = json.dumps({"stage": "queued", "message": "Menunggu antrean..."})
            yield f"event: status\ndata: {status_antre}\n\n"
            llm_semaphore.acquire()
        try:
            yield from _proses_chat()
        finally:
            llm_semaphore.release()

    def _proses_chat():
        try:
            # 1. Status awal; di mode agentic agen belum tentu memanggil retrieval
            if config.RETRIEVAL_MODE == "agentic":
                status_init = json.dumps({"stage": "processing", "message": "Memproses pertanyaan..."})
            else:
                status_init = json.dumps({"stage": "retrieving", "message": "Mencari konteks di database..."})
            yield f"event: status\ndata: {status_init}\n\n"

            rag_res = query_rag(
                question,
                top_k=req.top_k or config.TOP_K,
                riwayat=[r.model_dump() for r in req.riwayat],
                kategori=req.kategori,
            )
            sources = rag_res.get("sources", [])
            chunks_found = rag_res.get("chunks_found", 0)

            # 2. Beritahu status setelah dokumen ditemukan
            status_retrieved = json.dumps({
                "stage": "generating",
                "message": f"Ditemukan {chunks_found} referensi relevan. Merumuskan jawaban...",
            })
            yield f"event: status\ndata: {status_retrieved}\n\n"

            # Kirim sitasi sumber
            sources_payload = json.dumps({
                "sources": sources,
                "chunks_found": chunks_found,
            })
            yield f"event: sources\ndata: {sources_payload}\n\n"

            # Stream token jawaban dari model
            token_count = 0
            for token in rag_res["answer_stream"]:
                token_count += 1
                token_payload = json.dumps({"token": token})
                yield f"event: token\ndata: {token_payload}\n\n"

            # Dicatat sebelum "done": klien bisa menutup koneksi tepat setelah menerimanya
            if config.EVAL_LOGGING:
                add_eval_log(
                    id_pertanyaan=req.id_pertanyaan,
                    mode=rag_res["mode"],
                    kategori=req.kategori,
                    tool_dipanggil=rag_res["tool_dipanggil"],
                    hasil_retrieval=rag_res["hasil_retrieval"],
                    latensi_ms=round((time.perf_counter() - waktu_mulai) * 1000),
                    guard_aktif=rag_res["guard_aktif"],
                )

            # Kirim sinyal selesai
            done_payload = json.dumps({"token_count": token_count})
            yield f"event: done\ndata: {done_payload}\n\n"

        except Exception as e:
            err_payload = json.dumps({"error": str(e)})
            yield f"event: error\ndata: {err_payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Admin Endpoints ──────────────────────────────────────────────────────────

@app.post("/api/admin/login")
def admin_login(body: LoginRequest, request: Request):
    """Login admin menggunakan verifikasi SQLite dengan proteksi brute-force per IP."""
    client_ip = get_client_ip(request)
    allowed, retry_after = login_limiter.is_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Terlalu banyak percobaan login yang gagal. Silakan tunggu {retry_after} detik.",
            headers={"Retry-After": str(retry_after)},
        )

    user = verify_admin_credentials(body.username, body.password)
    if user:
        token = create_session_token(user)
        return {
            "success": True,
            "token": token,
            "username": user["username"],
            "role": user["role"],
        }
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Username atau password admin salah.",
    )


@app.post("/api/admin/logout")
def admin_logout(authorization: Optional[str] = Header(None)):
    """Logout admin dan hapus sesi."""
    if authorization:
        parts = authorization.split()
        if len(parts) == 2:
            revoke_session_token(parts[1])
    return {"success": True, "message": "Berhasil logout."}


@app.get("/api/admin/check-session")
def check_session(user: dict = Depends(require_admin)):
    """Cek apakah sesi admin masih valid dan return profil user."""
    return {"valid": True, "id": user["id"], "username": user["username"], "role": user["role"]}


# ── Super Admin User Management Endpoints ─────────────────────────────────────

@app.get("/api/admin/users")
def list_admin_users(_: dict = Depends(require_superadmin)):
    """Ambil daftar semua admin (khusus Super Admin)."""
    return {"users": get_all_admins()}


@app.post("/api/admin/users")
def add_admin_user(body: CreateUserRequest, _: dict = Depends(require_superadmin)):
    """Tambah akun admin atau superadmin baru (khusus Super Admin)."""
    username = body.username.strip()
    if not username or len(username) < 3:
        raise HTTPException(status_code=400, detail="Username minimal 3 karakter.")
    if not body.password or len(body.password) < 4:
        raise HTTPException(status_code=400, detail="Password minimal 4 karakter.")
    if body.role not in ["superadmin", "admin"]:
        raise HTTPException(status_code=400, detail="Role harus 'superadmin' atau 'admin'.")

    if get_admin_by_username(username):
        raise HTTPException(status_code=400, detail=f"Username '{username}' sudah terdaftar.")

    pwd_hash = generate_hash(body.password)
    new_user = create_admin(username, pwd_hash, body.role)
    return {"success": True, "message": f"Akun '{username}' ({body.role}) berhasil ditambahkan.", "user": new_user}


@app.put("/api/admin/users/{user_id}")
def edit_admin_user(user_id: int, body: UpdateUserRequest, current_user: dict = Depends(require_superadmin)):
    """Ubah role atau password akun admin (khusus Super Admin)."""
    target = get_admin_by_id(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Akun admin tidak ditemukan.")

    new_role = None
    if body.role is not None:
        if body.role not in ["superadmin", "admin"]:
            raise HTTPException(status_code=400, detail="Role harus 'superadmin' atau 'admin'.")
        if target["id"] == current_user["id"] and body.role != "superadmin":
            if count_superadmins() <= 1:
                raise HTTPException(status_code=400, detail="Tidak dapat mengubah role karena hanya tersisa 1 Super Admin.")
        new_role = body.role

    new_hash = None
    if body.password is not None and body.password.strip():
        if len(body.password) < 4:
            raise HTTPException(status_code=400, detail="Password minimal 4 karakter.")
        new_hash = generate_hash(body.password)

    update_admin(user_id, role=new_role, password_hash=new_hash)
    return {"success": True, "message": f"Akun '{target['username']}' berhasil diperbarui."}


@app.delete("/api/admin/users/{user_id}")
def remove_admin_user(user_id: int, current_user: dict = Depends(require_superadmin)):
    """Hapus akun admin (khusus Super Admin)."""
    target = get_admin_by_id(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Akun admin tidak ditemukan.")

    if target["id"] == current_user["id"]:
        raise HTTPException(status_code=400, detail="Anda tidak dapat menghapus akun Anda sendiri.")

    if target["role"] == "superadmin" and count_superadmins() <= 1:
        raise HTTPException(status_code=400, detail="Tidak dapat menghapus satu-satunya Super Admin.")

    delete_admin(user_id)
    return {"success": True, "message": f"Akun '{target['username']}' berhasil dihapus."}


# ── Model LLM (Admin & Superadmin) ──────────────────────────────────────────

def _model_lokal() -> list[str]:
    """Daftar model chat yang terpasang di Ollama lokal (model embedding disembunyikan)."""
    import requests

    try:
        r = requests.get(f"{config.OLLAMA_BASE_URL}/api/tags", timeout=5)
        r.raise_for_status()
    except Exception:
        raise HTTPException(status_code=503, detail="Tidak bisa terhubung ke Ollama.")
    embed = config.EMBED_MODEL.split(":")[0]
    return sorted(m["name"] for m in r.json().get("models", []) if m["name"].split(":")[0] != embed)


@app.get("/api/admin/models")
def list_models(_: dict = Depends(require_admin)):
    """Model yang bisa dipilih admin beserta model yang sedang aktif."""
    return {"models": _model_lokal(), "active": get_llm_model()}


@app.put("/api/admin/model")
def set_model(body: ModelRequest, _: dict = Depends(require_admin)):
    """Ganti model LLM untuk semua pengguna; hanya model yang terpasang di Ollama lokal."""
    if body.model not in _model_lokal():
        raise HTTPException(status_code=400, detail="Model tidak tersedia di Ollama lokal.")
    set_setting("llm_model", body.model)
    return {"success": True, "active": body.model}


# ── Document Endpoints (Accessible by Admin & Superadmin) ─────────────────────

@app.get("/api/admin/stats")
def admin_stats(_: dict = Depends(require_admin)):
    """Ambil statistik sistem untuk dashboard admin."""
    return get_stats()


@app.get("/api/admin/documents")
def list_documents(_: dict = Depends(require_admin)):
    """Daftar seluruh dokumen beserta daftar kategori resmi (dipakai form & pengelompokan di UI)."""
    return {"documents": get_all_documents(), "kategori": config.KATEGORI_DOKUMEN}


def _validasi_judul(judul: str) -> str:
    """Judul wajib diisi, maksimal 200 karakter. Return judul yang sudah di-strip."""
    judul = judul.strip()
    if not judul:
        raise HTTPException(status_code=400, detail="Judul dokumen wajib diisi.")
    if len(judul) > 200:
        raise HTTPException(status_code=400, detail="Judul dokumen maksimal 200 karakter.")
    return judul


def _nama_dan_ekstensi(file: UploadFile) -> tuple[str, str]:
    """Ambil nama file aman dan ekstensinya; tolak tipe selain PDF/DOCX/TXT."""
    # Buang komponen direktori (mis. "../../x.pdf") dari nama kiriman klien
    filename = Path((file.filename or "").replace("\\", "/")).name
    ext = Path(filename).suffix.lower()
    if ext not in [".pdf", ".docx", ".txt"]:
        raise HTTPException(
            status_code=400,
            detail=f"Tipe file '{ext}' tidak didukung. Harap upload PDF, DOCX, atau TXT.",
        )
    return filename, ext


def _simpan_file(file: UploadFile, file_path: str) -> None:
    """Tulis unggahan ke disk dan tolak bila melebihi batas ukuran."""
    os.makedirs(config.DOCS_DIR, exist_ok=True)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    if os.path.getsize(file_path) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Ukuran file melebihi batas {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )


def _hapus_file(file_path: Optional[str]) -> None:
    """Hapus file bila ada; kegagalan diabaikan."""
    if file_path and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass


def _galat_proses(e: Exception, ext: str) -> HTTPException:
    """Petakan error saat memproses dokumen ke HTTPException."""
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, ValueError):
        # Dokumen tanpa teks (mis. PDF hasil pindaian) adalah kesalahan masukan, bukan error server
        detail = (
            "PDF tidak memiliki teks yang dapat diekstraksi (kemungkinan hasil pemindaian)."
            if ext == ".pdf" else str(e)
        )
        return HTTPException(status_code=400, detail=detail)
    return HTTPException(status_code=500, detail=f"Gagal memproses dokumen: {str(e)}")


@app.post("/api/admin/upload")
def upload_document(
    file: UploadFile = File(...),
    judul: str = Form(""),
    kategori: str = Form(""),
    _: dict = Depends(require_admin),
):
    """
    Upload dokumen (PDF, DOCX, TXT) beserta judul & kategori, lalu jalankan pipeline ingest RAG.
    """
    # Form kosong divalidasi manual agar balasannya 400 berbahasa Indonesia (bukan 422 bawaan)
    judul = _validasi_judul(judul)
    if kategori not in config.KATEGORI_DOKUMEN:
        raise HTTPException(
            status_code=400,
            detail=f"Kategori harus salah satu dari: {', '.join(config.KATEGORI_DOKUMEN)}.",
        )
    filename, ext = _nama_dan_ekstensi(file)

    doc_id = str(uuid.uuid4())
    file_path = os.path.join(config.DOCS_DIR, f"{doc_id}{ext}")

    try:
        _simpan_file(file, file_path)
        chunk_count = ingest_document(
            file_path=file_path,
            doc_id=doc_id,
            doc_name=filename,
            judul=judul,
            kategori=kategori,
        )
    except Exception as e:
        _hapus_file(file_path)
        raise _galat_proses(e, ext)

    return {
        "success": True,
        "message": f"Dokumen '{filename}' berhasil diindeks ke dalam {chunk_count} chunk.",
        "doc_id": doc_id,
        "name": filename,
        "judul": judul,
        "kategori": kategori,
        "versi": 1,
        "chunk_count": chunk_count,
    }


@app.put("/api/admin/documents/{doc_id}")
def replace_document(
    doc_id: str,
    file: UploadFile = File(...),
    judul: str = Form(""),
    _: dict = Depends(require_admin),
):
    """
    Ganti dokumen dengan versi terbaru. doc_id dan kategori tetap; versi naik satu.
    Judul opsional (kosong = judul lama). Bila pemrosesan gagal, versi lama tidak berubah.
    """
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")
    if doc.get("kategori") not in config.KATEGORI_DOKUMEN:
        raise HTTPException(
            status_code=400,
            detail="Dokumen ini belum memiliki kategori. Hapus lalu unggah ulang dengan kategori.",
        )
    judul = _validasi_judul(judul) if judul.strip() else (doc.get("judul") or doc["name"])
    filename, ext = _nama_dan_ekstensi(file)

    versi_lama = doc.get("versi") or 1
    versi_baru = versi_lama + 1
    file_path = os.path.join(config.DOCS_DIR, f"{doc_id}_v{versi_baru}{ext}")

    try:
        _simpan_file(file, file_path)
        chunk_count = ganti_dokumen(
            doc_id=doc_id,
            file_path=file_path,
            doc_name=filename,
            judul=judul,
            kategori=doc["kategori"],
            versi_baru=versi_baru,
        )
    except Exception as e:
        _hapus_file(file_path)
        raise _galat_proses(e, ext)

    if doc.get("file_path") != file_path:
        _hapus_file(doc.get("file_path"))

    return {
        "success": True,
        "message": f"Dokumen '{judul}' diganti: versi {versi_lama} → {versi_baru} ({chunk_count} chunk).",
        "doc_id": doc_id,
        "name": filename,
        "judul": judul,
        "kategori": doc["kategori"],
        "versi": versi_baru,
        "chunk_count": chunk_count,
    }


@app.delete("/api/admin/documents/{doc_id}")
def remove_document(doc_id: str, _: dict = Depends(require_admin)):
    """Hapus dokumen dari ChromaDB dan database SQLite."""
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")

    try:
        # Hapus vector & database record
        delete_document(doc_id)

        # Hapus file fisik jika masih ada
        file_path = doc.get("file_path")
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

        return {"success": True, "message": f"Dokumen '{doc['name']}' berhasil dihapus."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal menghapus dokumen: {str(e)}")


# ── Frontend HTML Routes & Static Files ──────────────────────────────────────

@app.get("/")
def serve_chat_page():
    """Halaman Utama User Chat (Tampilan Gemini)."""
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"message": "Frontend belum di-deploy."}, status_code=404)
    return FileResponse(index_file)


@app.get("/admin")
def serve_admin_page():
    """Halaman Admin Panel Dokumen."""
    admin_file = FRONTEND_DIR / "admin.html"
    if not admin_file.exists():
        return JSONResponse({"message": "Admin page belum di-deploy."}, status_code=404)
    return FileResponse(admin_file)


# Mount static assets (css, js, images)
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
