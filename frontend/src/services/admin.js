import { auth, firebaseConfigured } from "../lib/firebase";

async function adminRequest(path, options = {}) {
  if (!firebaseConfigured || !auth?.currentUser) throw new Error("An administrator Firebase session is required.");
  const token = await auth.currentUser.getIdToken();
  const response = await fetch(path, {
    ...options,
    headers: { Accept: "application/json", "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...(options.headers || {}) },
  });
  const body = await response.text();
  let payload = {};
  try { payload = body ? JSON.parse(body) : {}; } catch { /* The proxy may return an HTML error page. */ }
  if (!response.ok) {
    const detail = payload.error || (body && !body.trim().startsWith("<") ? body.trim().slice(0, 240) : "");
    throw new Error(detail || `Administrator request failed with HTTP ${response.status}. Check that the backend is running on 127.0.0.1:8000.`);
  }
  return payload;
}

export async function loadAdminReports() {
  return adminRequest("/api/admin/community-reports");
}

export async function moderateAdminReport(reportId, decision, rejectionReason = "") {
  return adminRequest(`/api/admin/community-reports/${encodeURIComponent(reportId)}/moderate`, {
    method: "POST",
    body: JSON.stringify({ decision, rejectionReason }),
  });
}
