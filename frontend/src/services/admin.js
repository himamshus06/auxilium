import { auth, firebaseConfigured } from "../lib/firebase";

async function adminRequest(path, options = {}) {
  if (!firebaseConfigured || !auth?.currentUser) throw new Error("An administrator Firebase session is required.");
  const token = await auth.currentUser.getIdToken();
  const response = await fetch(path, {
    ...options,
    headers: { Accept: "application/json", "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...(options.headers || {}) },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Administrator request failed with HTTP ${response.status}.`);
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
