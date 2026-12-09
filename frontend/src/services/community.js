import { addDoc, collection, serverTimestamp } from "firebase/firestore";
import { auth, db, firebaseConfigured } from "../lib/firebase";
import { normalizeRouteRequest } from "./routeRequest";

const REPORTS_KEY = "auxilium-community-reports";
const MANGALORE_BBOX = { west: 74.78, south: 12.80, east: 75.05, north: 13.00 };
const API_BASE = (import.meta.env.VITE_ROUTING_API_URL || "").replace(/\/$/, "");

function apiUrl(path) {
  return `${API_BASE}${path}`;
}

function readLocal(key) {
  try { return JSON.parse(localStorage.getItem(key) || "[]"); } catch { return []; }
}

function inMangaloreBbox(latitude, longitude) {
  return Number.isFinite(latitude) && Number.isFinite(longitude)
    && latitude >= MANGALORE_BBOX.south && latitude <= MANGALORE_BBOX.north
    && longitude >= MANGALORE_BBOX.west && longitude <= MANGALORE_BBOX.east;
}

function publicReport(report) {
  return (report?.status === "approved" || report?.status === "published" || report?.status === "verified")
    && inMangaloreBbox(Number(report.latitude), Number(report.longitude));
}

export function subscribeCommunityReports(onChange, onError, onStatus) {
  let active = true;
  const load = async () => {
    try {
      const response = await fetch(apiUrl("/api/community"), { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error(`Community service returned HTTP ${response.status} at ${apiUrl("/api/community")}.`);
      const payload = await response.json();
      if (!active) return;
      const reports = Array.isArray(payload.reports) ? payload.reports.filter(publicReport) : [];
      onChange(reports);
      if (payload.available === true && payload.source === "firebase") {
        onStatus?.({ source: "firebase", available: true, warning: null });
        onError?.(null);
      } else {
        const warning = payload.warning || `Community source is ${payload.source || "unavailable"}.`;
        onStatus?.({ source: payload.source || "unavailable", available: false, warning });
        onError?.(new Error(warning));
      }
    } catch (error) {
      if (!active) return;
      console.warn("Trusted live community updates unavailable; using local map data.", error);
      onChange(readLocal(REPORTS_KEY).filter(publicReport));
      onStatus?.({ source: "local_fallback", available: false, warning: error.message });
      onError?.(error);
    }
  };
  load();
  const timer = window.setInterval(load, 30000);
  return () => { active = false; window.clearInterval(timer); };
}

export async function submitCommunityReport(report) {
  const payload = {
    type: report.type,
    title: report.title.trim(),
    details: report.details.trim(),
    severity: report.severity,
    latitude: Number(report.latitude),
    longitude: Number(report.longitude),
  };
  if (!inMangaloreBbox(payload.latitude, payload.longitude)) throw new Error("Choose a report location inside the Mangalore map area.");
  if (firebaseConfigured && auth?.currentUser) {
    const token = await auth.currentUser.getIdToken();
    const reportId = crypto.randomUUID();
    const response = await fetch(apiUrl("/api/community"), {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ ...payload, reportId }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || "The community update could not be submitted.");
      if (result.persistenceConfirmed !== true || !result.report?.id || result.report.status !== "pending") {
        throw new Error("The backend did not confirm that this report was persisted. Please try again.");
      }
      window.dispatchEvent(new CustomEvent("auxilium:community-report-submitted", { detail: { reportId: result.report.id } }));
      return result.report;
  }
  throw new Error("Sign in with Google to submit a report to the community moderation queue.");
}

export async function submitRouteRequest(request) {
  const normalized = normalizeRouteRequest(request);
  const payload = {
    ...normalized,
    status: "pending",
    createdBy: auth?.currentUser?.uid || "local-demo",
  };
  if (firebaseConfigured && db && auth?.currentUser) {
    const reference = await addDoc(collection(db, "routeRequests"), { ...payload, createdAt: serverTimestamp() });
    if (import.meta.env.DEV) {
      console.info("AUXILIUM route request persisted", {
        projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
        collection: "routeRequests",
        documentId: reference.id,
        uidPrefix: `${auth.currentUser.uid.slice(0, 8)}…`,
        status: payload.status,
      });
    }
    window.dispatchEvent(new CustomEvent("auxilium:route-request-submitted", { detail: { requestId: reference.id } }));
    return { id: reference.id, ...payload };
  }
  throw new Error("Sign in with Google to submit a route request to the administrator queue.");
}
