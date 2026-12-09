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
    if (response.status === 404 && path === "/api/admin/route-requests") {
      throw new Error("The route-request administrator endpoint was not found. Restart the backend or redeploy the Vercel API entrypoint.");
    }
    const detail = payload.error || (body && !body.trim().startsWith("<") ? body.trim().slice(0, 240) : "");
    throw new Error(detail || `Administrator request failed with HTTP ${response.status}. Check that the backend is running on 127.0.0.1:8000.`);
  }
  return payload;
}

export async function loadAdminReports() {
  return adminRequest("/api/admin/community-reports");
}

export async function loadAdminRouteRequests() {
  const payload = await adminRequest("/api/admin/route-requests");
  if (import.meta.env.DEV) {
    console.info("AUXILIUM admin route-request read", {
      projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
      collection: "routeRequests",
      documentCount: payload.documentCount,
      pendingCount: payload.pendingCount,
      returnedCount: Array.isArray(payload.requests) ? payload.requests.length : null,
    });
  }
  return payload;
}

export async function moderateAdminReport(reportId, decision, rejectionReason = "") {
  return adminRequest(`/api/admin/community-reports/${encodeURIComponent(reportId)}/moderate`, {
    method: "POST",
    body: JSON.stringify({ decision, rejectionReason }),
  });
}

export async function resolveAdminReport(reportId) {
  return adminRequest(`/api/admin/community-reports/${encodeURIComponent(reportId)}/resolve`, { method: "POST" });
}

export async function deleteAdminReport(reportId) {
  return adminRequest(`/api/admin/community-reports/${encodeURIComponent(reportId)}`, { method: "DELETE" });
}

export async function moderateAdminRouteRequest(requestId, decision, rejectionReason = "") {
  return adminRequest(`/api/admin/route-requests/${encodeURIComponent(requestId)}/moderate`, {
    method: "POST",
    body: JSON.stringify({ decision, rejectionReason }),
  });
}
