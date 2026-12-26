/* ============================================================
   admin.js — Admin Panel Handler (Auth, Upload, Document CRUD, Multi-Admin CRUD)
   ============================================================ */

// Sections & Auth Elements
const loginSection = document.getElementById("loginSection");
const dashboardSection = document.getElementById("dashboardSection");
const loginForm = document.getElementById("loginForm");
const usernameInput = document.getElementById("usernameInput");
const passwordInput = document.getElementById("passwordInput");
const btnLogout = document.getElementById("btnLogout");
const userBadge = document.getElementById("userBadge");
const navUsername = document.getElementById("navUsername");
const navRoleBadge = document.getElementById("navRoleBadge");

// Navigation Tabs & Panels
const tabDocsBtn = document.getElementById("tabDocsBtn");
const tabUsersBtn = document.getElementById("tabUsersBtn");
const panelDocs = document.getElementById("panelDocs");
const panelUsers = document.getElementById("panelUsers");

// Document Stats & Table
const statDocCount = document.getElementById("statDocCount");
const statChunkCount = document.getElementById("statChunkCount");
const docTableBody = document.getElementById("docTableBody");

// File Upload Elements
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("fileInput");
const progressContainer = document.getElementById("progressContainer");
const progressStatus = document.getElementById("progressStatus");
const progressPct = document.getElementById("progressPct");
const progressBarFill = document.getElementById("progressBarFill");
const dropzoneText = document.getElementById("dropzoneText");
const uploadForm = document.getElementById("uploadForm");
const judulInput = document.getElementById("judulInput");
const kategoriInput = document.getElementById("kategoriInput");
const btnUpload = document.getElementById("btnUpload");
const statPerKategori = document.getElementById("statPerKategori");
const DROPZONE_TEXT_AWAL = dropzoneText.innerHTML;
let selectedFile = null;
const gantiFileInput = document.getElementById("gantiFileInput");
let dokumenDiganti = null; // { id, judul, versi } dokumen yang sedang diganti

// User Management Stats & Table
const statTotalUsers = document.getElementById("statTotalUsers");
const statTotalSuperAdmin = document.getElementById("statTotalSuperAdmin");
const statTotalAdminRegular = document.getElementById("statTotalAdminRegular");
const userTableBody = document.getElementById("userTableBody");

// Modals & User Management Forms
const btnOpenAddUserModal = document.getElementById("btnOpenAddUserModal");
const addUserModal = document.getElementById("addUserModal");
const btnCloseAddUserModal = document.getElementById("btnCloseAddUserModal");
const btnCancelAddUser = document.getElementById("btnCancelAddUser");
const addUserForm = document.getElementById("addUserForm");
const newUsername = document.getElementById("newUsername");
const newPassword = document.getElementById("newPassword");
const newRole = document.getElementById("newRole");

const editUserModal = document.getElementById("editUserModal");
const btnCloseEditUserModal = document.getElementById("btnCloseEditUserModal");
const btnCancelEditUser = document.getElementById("btnCancelEditUser");
const editUserForm = document.getElementById("editUserForm");
const editUserId = document.getElementById("editUserId");
const editUsername = document.getElementById("editUsername");
const editRole = document.getElementById("editRole");
const editPassword = document.getElementById("editPassword");

let authToken = localStorage.getItem("ta_admin_token") || "";
let currentUser = null; // { id, username, role }

// ── Auth Helpers ─────────────────────────────────────────────
function getAuthHeaders() {
  return {
    "Authorization": `Bearer ${authToken}`,
  };
}

async function verifyAuth() {
  if (!authToken) {
    showLogin();
    return;
  }
  try {
    const res = await fetch(API_BASE + "/api/admin/check-session", {
      headers: getAuthHeaders(),
    });
    if (res.ok) {
      const data = await res.json();
      currentUser = {
        id: data.id,
        username: data.username,
        role: data.role,
      };
      showDashboard();
    } else {
      logout();
    }
  } catch {
    showLogin();
  }
}

function showLogin() {
  loginSection.style.display = "block";
  dashboardSection.style.display = "none";
  btnLogout.style.display = "none";
  userBadge.style.display = "none";
  currentUser = null;
}

function showDashboard() {
  loginSection.style.display = "none";
  dashboardSection.style.display = "block";
  btnLogout.style.display = "flex";
  userBadge.style.display = "inline-flex";

  if (currentUser) {
    navUsername.textContent = currentUser.username;
    navRoleBadge.textContent = currentUser.role === "superadmin" ? "Super Admin" : "Admin";
    navRoleBadge.className = `badge-role-pill ${currentUser.role === "superadmin" ? "badge-superadmin" : "badge-admin"}`;

    // Tampilkan tab kelola admin jika Super Admin
    if (currentUser.role === "superadmin") {
      tabUsersBtn.style.display = "inline-flex";
    } else {
      tabUsersBtn.style.display = "none";
      switchTab("docs");
    }
  }

  loadStats();
  loadModels();
  loadDocuments();
}

// ── Tab Navigation ───────────────────────────────────────────
function switchTab(tab) {
  if (tab === "docs") {
    tabDocsBtn.classList.add("active");
    tabUsersBtn.classList.remove("active");
    panelDocs.style.display = "block";
    panelUsers.style.display = "none";
  } else if (tab === "users") {
    tabUsersBtn.classList.add("active");
    tabDocsBtn.classList.remove("active");
    panelUsers.style.display = "block";
    panelDocs.style.display = "none";
    loadAdminUsers();
  }
}

tabDocsBtn.addEventListener("click", () => switchTab("docs"));
tabUsersBtn.addEventListener("click", () => switchTab("users"));

// ── Login Form ───────────────────────────────────────────────
loginForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = usernameInput.value.trim();
  const password = passwordInput.value;
  const btn = document.getElementById("btnLogin");

  btn.disabled = true;
  btn.textContent = "Memverifikasi...";

  try {
    const res = await fetch(API_BASE + "/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });

    const data = await res.json();
    if (res.ok && data.success) {
      authToken = data.token;
      localStorage.setItem("ta_admin_token", authToken);
      currentUser = {
        username: data.username,
        role: data.role,
      };
      passwordInput.value = "";
      showToast(`Berhasil masuk sebagai ${data.role === 'superadmin' ? 'Super Admin' : 'Admin'}.`);
      verifyAuth();
    } else {
      showToast(data.detail || "Password atau username salah.");
    }
  } catch (err) {
    showToast("Gagal menghubungi server: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Masuk";
  }
});

function logout() {
  if (authToken) {
    fetch(API_BASE + "/api/admin/logout", {
      method: "POST",
      headers: getAuthHeaders(),
    }).catch(() => {});
  }
  authToken = "";
  currentUser = null;
  localStorage.removeItem("ta_admin_token");
  showToast("Anda telah keluar.");
  showLogin();
}

btnLogout.addEventListener("click", logout);

// ── Document Stats & List ────────────────────────────────────
async function loadStats() {
  try {
    const res = await fetch(API_BASE + "/api/admin/stats", { headers: getAuthHeaders() });
    if (res.ok) {
      const data = await res.json();
      statDocCount.textContent = data.document_count || 0;
      statChunkCount.textContent = (data.total_chunks || 0).toLocaleString();
    }
    const healthRes = await fetch(API_BASE + "/api/health");
    if (healthRes.ok) {
      const healthData = await healthRes.json();
      const el = document.getElementById("statEmbedModel");
      if (el && healthData.ollama && healthData.ollama.embed_model) {
        el.textContent = healthData.ollama.embed_model;
      }
    }
  } catch (e) {
    console.error("Gagal memuat stats:", e);
  }
}

// ── Model LLM (berlaku untuk semua pengguna) ────────────────
const modelSelect = document.getElementById("modelSelect");

async function loadModels() {
  try {
    const res = await fetch(API_BASE + "/api/admin/models", { headers: getAuthHeaders() });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Gagal memuat model.");
    const models = data.models.includes(data.active) ? data.models : [data.active, ...data.models];
    modelSelect.innerHTML = models
      .map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`)
      .join("");
    modelSelect.value = data.active;
    modelSelect.dataset.active = data.active;
    modelSelect.disabled = false;
  } catch (e) {
    modelSelect.innerHTML = `<option>${escapeHtml(e.message)}</option>`;
    modelSelect.disabled = true;
  }
}

modelSelect.addEventListener("change", async () => {
  const model = modelSelect.value;
  modelSelect.disabled = true;
  try {
    const res = await fetch(API_BASE + "/api/admin/model", {
      method: "PUT",
      headers: { ...getAuthHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ model }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Gagal mengganti model.");
    modelSelect.dataset.active = model;
    showToast(`Model jawaban diganti ke ${model}.`);
  } catch (e) {
    modelSelect.value = modelSelect.dataset.active;
    showToast(e.message);
  } finally {
    modelSelect.disabled = false;
  }
});

async function loadDocuments() {
  try {
    const res = await fetch(API_BASE + "/api/admin/documents", { headers: getAuthHeaders() });
    if (!res.ok) {
      if (res.status === 401) logout();
      return;
    }
    const data = await res.json();
    const docs = data.documents || [];
    const kategoriList = data.kategori || [];

    isiPilihanKategori(kategoriList);
    tampilkanStatPerKategori(docs, kategoriList);

    // Dokumen lama (sebelum ada kolom kategori) dikumpulkan di bagian tersendiri agar tetap terlihat
    const bagian = [...kategoriList];
    if (docs.some(d => !kategoriList.includes(d.kategori))) bagian.push(null);

    docTableBody.innerHTML = "";
    bagian.forEach(kat => {
      const anggota = docs.filter(d => kat === null ? !kategoriList.includes(d.kategori) : d.kategori === kat);

      const header = document.createElement("tr");
      header.className = "kategori-row";
      header.innerHTML = `<td colspan="6">${escapeHtml(kat || "Tanpa Kategori")} <span>(${anggota.length})</span></td>`;
      docTableBody.appendChild(header);

      if (anggota.length === 0) {
        const kosong = document.createElement("tr");
        kosong.innerHTML = `<td colspan="6" style="color: var(--text-muted); padding-left: 32px;">Belum ada dokumen</td>`;
        docTableBody.appendChild(kosong);
        return;
      }

      anggota.forEach(doc => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><strong>${escapeHtml(doc.judul || "-")}</strong></td>
          <td>📄 ${escapeHtml(doc.name)}</td>
          <td>v${doc.versi || 1}</td>
          <td>${formatTanggal(doc.tanggal_pembaruan || doc.upload_date)}</td>
          <td>${doc.chunk_count || 0} chunks</td>
          <td>
            <button class="btn-edit btn-ganti" data-id="${doc.id}" data-name="${escapeHtml(doc.judul || doc.name)}" data-versi="${doc.versi || 1}">
              Ganti
            </button>
            <button class="btn-delete" data-id="${doc.id}" data-name="${escapeHtml(doc.judul || doc.name)}">
              Hapus
            </button>
          </td>
        `;
        docTableBody.appendChild(tr);
      });
    });

    docTableBody.querySelectorAll(".btn-ganti").forEach(btn => {
      btn.addEventListener("click", () => {
        dokumenDiganti = {
          id: btn.getAttribute("data-id"),
          judul: btn.getAttribute("data-name"),
          versi: Number(btn.getAttribute("data-versi")),
        };
        gantiFileInput.click();
      });
    });

    docTableBody.querySelectorAll(".btn-delete").forEach(btn => {
      btn.addEventListener("click", () => {
        const docId = btn.getAttribute("data-id");
        const docName = btn.getAttribute("data-name");
        deleteDoc(docId, docName);
      });
    });

  } catch (e) {
    docTableBody.innerHTML = `
      <tr>
        <td colspan="6" style="text-align:center; color: var(--danger); padding: 20px;">
          Gagal memuat daftar dokumen: ${escapeHtml(e.message)}
        </td>
      </tr>
    `;
  }
}

function formatTanggal(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleDateString("id-ID", {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"
  });
}

function isiPilihanKategori(kategoriList) {
  if (kategoriInput.options.length > 1) return; // sudah terisi; jangan reset pilihan admin
  kategoriList.forEach(k => kategoriInput.add(new Option(k, k)));
}

function tampilkanStatPerKategori(docs, kategoriList) {
  statPerKategori.innerHTML = kategoriList
    .map(k => `<span><strong>${docs.filter(d => d.kategori === k).length}</strong> ${escapeHtml(k)}</span>`)
    .join("");
}

// ── Ganti Dokumen (versi baru) ───────────────────────────────
gantiFileInput.addEventListener("change", () => {
  const file = gantiFileInput.files[0];
  gantiFileInput.value = "";
  if (file && dokumenDiganti) gantiDoc(dokumenDiganti, file);
  dokumenDiganti = null;
});

async function gantiDoc(doc, file) {
  const ext = file.name.substring(file.name.lastIndexOf(".")).toLowerCase();
  if (![".pdf", ".docx", ".txt"].includes(ext)) {
    showToast("Format file tidak didukung. Harap upload PDF, DOCX, atau TXT.");
    return;
  }
  const yakin = confirm(
    `Ganti dokumen "${doc.judul}"?

` +
    `File baru : ${file.name}
` +
    `Versi     : v${doc.versi} → v${doc.versi + 1}

` +
    `Versi lama dihapus setelah file baru berhasil diproses.`
  );
  if (!yakin) return;

  const tombol = docTableBody.querySelectorAll(".btn-ganti, .btn-delete");
  tombol.forEach(b => b.disabled = true);
  showToast(`Memproses versi baru "${doc.judul}"... (harap tunggu)`);

  const formData = new FormData();
  formData.append("file", file);

  try {
    const res = await fetch(`${API_BASE}/api/admin/documents/${doc.id}`, {
      method: "PUT",
      headers: getAuthHeaders(),
      body: formData,
    });
    const data = await res.json();
    if (res.ok) {
      showToast(`Sukses: ${data.message}`);
      loadStats();
      loadDocuments();
    } else {
      showToast(data.detail || "Gagal mengganti dokumen. Versi lama tidak berubah.");
    }
  } catch (e) {
    showToast("Error mengganti dokumen: " + e.message);
  } finally {
    tombol.forEach(b => b.disabled = false);
  }
}

async function deleteDoc(docId, docName) {
  if (!confirm(`Yakin ingin menghapus dokumen "${docName}" dari database? Tindakan ini tidak dapat dibatalkan.`)) {
    return;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/documents/${docId}`, {
      method: "DELETE",
      headers: getAuthHeaders(),
    });
    const data = await res.json();
    if (res.ok) {
      showToast(`Dokumen "${docName}" berhasil dihapus.`);
      loadStats();
      loadDocuments();
    } else {
      showToast(data.detail || "Gagal menghapus dokumen.");
    }
  } catch (e) {
    showToast("Error menghapus: " + e.message);
  }
}

// ── File Upload & Dropzone ────────────────────────────────────
dropzone.addEventListener("click", () => fileInput.click());

dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropzone.classList.add("dragover");
});

dropzone.addEventListener("dragleave", () => {
  dropzone.classList.remove("dragover");
});

dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  if (e.dataTransfer.files.length > 0) {
    pilihFile(e.dataTransfer.files[0]);
  }
});

fileInput.addEventListener("change", () => {
  if (fileInput.files.length > 0) {
    pilihFile(fileInput.files[0]);
  }
});

function pilihFile(file) {
  const allowed = [".pdf", ".docx", ".txt"];
  const ext = file.name.substring(file.name.lastIndexOf(".")).toLowerCase();
  fileInput.value = "";

  if (!allowed.includes(ext)) {
    showToast("Format file tidak didukung. Harap upload PDF, DOCX, atau TXT.");
    return;
  }
  selectedFile = file;
  dropzoneText.innerHTML = `<strong>📄 ${escapeHtml(file.name)}</strong> (klik untuk mengganti file)`;
  perbaruiTombolUnggah();
}

// Tombol unggah aktif hanya bila file, judul, dan kategori sudah terisi
function perbaruiTombolUnggah() {
  btnUpload.disabled = !(selectedFile && judulInput.value.trim() && kategoriInput.value);
}

judulInput.addEventListener("input", perbaruiTombolUnggah);
kategoriInput.addEventListener("change", perbaruiTombolUnggah);

uploadForm.addEventListener("submit", (e) => {
  e.preventDefault();
  if (btnUpload.disabled) return;
  uploadFile(selectedFile, judulInput.value.trim(), kategoriInput.value);
});

function resetFormUnggah() {
  selectedFile = null;
  uploadForm.reset();
  dropzoneText.innerHTML = DROPZONE_TEXT_AWAL;
  perbaruiTombolUnggah();
}

async function uploadFile(file, judul, kategori) {
  btnUpload.disabled = true;

  progressContainer.style.display = "block";
  progressStatus.textContent = `Mengunggah & memproses "${file.name}"...`;
  progressPct.textContent = "30%";
  progressBarFill.style.width = "30%";

  const formData = new FormData();
  formData.append("file", file);
  formData.append("judul", judul);
  formData.append("kategori", kategori);

  let pct = 35;
  const progressTimer = setInterval(() => {
    if (pct < 85) {
      pct += 10;
      progressPct.textContent = `${pct}%`;
      progressBarFill.style.width = `${pct}%`;
      if (pct > 50) progressStatus.textContent = "Membuat embedding & indexing ke vector store...";
    }
  }, 400);

  try {
    const res = await fetch(API_BASE + "/api/admin/upload", {
      method: "POST",
      headers: getAuthHeaders(),
      body: formData,
    });

    clearInterval(progressTimer);
    const data = await res.json();

    if (res.ok) {
      progressBarFill.style.width = "100%";
      progressPct.textContent = "100%";
      progressStatus.textContent = "Berhasil!";
      showToast(`Sukses: ${data.message}`);
      resetFormUnggah();
      loadStats();
      loadDocuments();
      setTimeout(() => {
        progressContainer.style.display = "none";
        progressBarFill.style.width = "0%";
      }, 1500);
    } else {
      progressContainer.style.display = "none";
      showToast(data.detail || "Gagal mengunggah dokumen.");
    }
  } catch (err) {
    clearInterval(progressTimer);
    progressContainer.style.display = "none";
    showToast("Error saat upload: " + err.message);
  } finally {
    perbaruiTombolUnggah();
  }
}

// ── Super Admin: User Management CRUD ────────────────────────
async function loadAdminUsers() {
  if (!currentUser || currentUser.role !== "superadmin") return;

  try {
    const res = await fetch(API_BASE + "/api/admin/users", { headers: getAuthHeaders() });
    if (!res.ok) {
      showToast("Gagal memuat daftar admin: Akses ditolak.");
      return;
    }
    const data = await res.json();
    const users = data.users || [];

    // Hitung statistik user
    statTotalUsers.textContent = users.length;
    statTotalSuperAdmin.textContent = users.filter(u => u.role === "superadmin").length;
    statTotalAdminRegular.textContent = users.filter(u => u.role === "admin").length;

    userTableBody.innerHTML = "";
    if (users.length === 0) {
      userTableBody.innerHTML = `
        <tr>
          <td colspan="5" style="text-align:center; color: var(--text-muted); padding: 32px;">
            Belum ada akun admin terdaftar.
          </td>
        </tr>
      `;
      return;
    }

    users.forEach(user => {
      const tr = document.createElement("tr");
      const isSelf = currentUser.id === user.id;

      const roleBadge = user.role === "superadmin"
        ? `<span class="badge-role badge-superadmin">Super Admin</span>`
        : `<span class="badge-role badge-admin">Admin</span>`;

      tr.innerHTML = `
        <td style="color: var(--text-muted); font-size: 0.8rem;">#${user.id}</td>
        <td>
          <strong>${escapeHtml(user.username)}</strong>
          ${isSelf ? '<span style="font-size: 0.72rem; color: var(--accent-blue); margin-left: 6px;">(Akun Anda)</span>' : ''}
        </td>
        <td>${roleBadge}</td>
        <td>${user.created_at || '-'}</td>
        <td>
          <button class="btn-edit" data-id="${user.id}" data-username="${escapeHtml(user.username)}" data-role="${user.role}">
            Ubah
          </button>
          ${
            isSelf
              ? '<button class="btn-delete" disabled style="opacity: 0.4; cursor: not-allowed;">Hapus</button>'
              : `<button class="btn-delete btn-delete-user" data-id="${user.id}" data-username="${escapeHtml(user.username)}">Hapus</button>`
          }
        </td>
      `;
      userTableBody.appendChild(tr);
    });

    // Attach listeners untuk Edit & Hapus
    userTableBody.querySelectorAll(".btn-edit").forEach(btn => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-id");
        const username = btn.getAttribute("data-username");
        const role = btn.getAttribute("data-role");
        openEditModal(id, username, role);
      });
    });

    userTableBody.querySelectorAll(".btn-delete-user").forEach(btn => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-id");
        const username = btn.getAttribute("data-username");
        deleteUser(id, username);
      });
    });

  } catch (err) {
    userTableBody.innerHTML = `
      <tr>
        <td colspan="5" style="text-align:center; color: var(--danger); padding: 20px;">
          Error memuat pengguna: ${escapeHtml(err.message)}
        </td>
      </tr>
    `;
  }
}

// Modal Tambah Admin
btnOpenAddUserModal.addEventListener("click", () => {
  addUserForm.reset();
  addUserModal.style.display = "flex";
});

function closeAddModal() {
  addUserModal.style.display = "none";
  addUserForm.reset();
}

btnCloseAddUserModal.addEventListener("click", closeAddModal);
btnCancelAddUser.addEventListener("click", closeAddModal);

addUserForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = newUsername.value.trim();
  const password = newPassword.value;
  const role = newRole.value;

  try {
    const res = await fetch(API_BASE + "/api/admin/users", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...getAuthHeaders(),
      },
      body: JSON.stringify({ username, password, role }),
    });

    const data = await res.json();
    if (res.ok) {
      showToast(`Sukses: Akun '${username}' (${role}) berhasil ditambahkan.`);
      closeAddModal();
      loadAdminUsers();
    } else {
      showToast(data.detail || "Gagal membuat akun admin.");
    }
  } catch (err) {
    showToast("Error: " + err.message);
  }
});

// Modal Edit Admin
function openEditModal(id, username, role) {
  editUserId.value = id;
  editUsername.value = username;
  editRole.value = role;
  editPassword.value = "";
  editUserModal.style.display = "flex";
}

function closeEditModal() {
  editUserModal.style.display = "none";
  editUserForm.reset();
}

btnCloseEditUserModal.addEventListener("click", closeEditModal);
btnCancelEditUser.addEventListener("click", closeEditModal);

editUserForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = editUserId.value;
  const role = editRole.value;
  const password = editPassword.value.trim();

  const payload = { role };
  if (password) {
    payload.password = password;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/users/${id}`, {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        ...getAuthHeaders(),
      },
      body: JSON.stringify(payload),
    });

    const data = await res.json();
    if (res.ok) {
      showToast("Data akun admin berhasil diperbarui.");
      closeEditModal();
      loadAdminUsers();
    } else {
      showToast(data.detail || "Gagal memperbarui akun.");
    }
  } catch (err) {
    showToast("Error: " + err.message);
  }
});

// Hapus Admin
async function deleteUser(id, username) {
  if (!confirm(`Yakin ingin menghapus akun admin "${username}"? Akun ini tidak akan dapat login lagi.`)) {
    return;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/users/${id}`, {
      method: "DELETE",
      headers: getAuthHeaders(),
    });

    const data = await res.json();
    if (res.ok) {
      showToast(`Akun "${username}" berhasil dihapus.`);
      loadAdminUsers();
    } else {
      showToast(data.detail || "Gagal menghapus akun.");
    }
  } catch (err) {
    showToast("Error: " + err.message);
  }
}

// ── Helpers ───────────────────────────────────────────────────
function escapeHtml(str) {
  if (!str) return "";
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function showToast(message) {
  const container = document.getElementById("toastContainer");
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transition = "opacity 0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 3000);
}

// Initialize check
verifyAuth();
