import { addDoc, collection, serverTimestamp } from "firebase/firestore";
import { deleteObject, ref, uploadBytesResumable } from "firebase/storage";
import { auth, db, firebaseConfigured, storage } from "../lib/firebase";
import { normalizeRouteRequest } from "./routeRequest";

const REPORTS_KEY = "auxilium-community-reports";
const MANGALORE_BBOX = { west: 74.78, south: 12.80, east: 75.05, north: 13.00 };
const MAX_PHOTOS = 5;
const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const PHOTO_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const PHOTO_EXTENSIONS = new Set(["jpg", "jpeg", "png", "webp"]);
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
  return (report?.status === "published" || report?.status === "verified")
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
      const reports = Array.isArray(payload.reports) ? payload.reports.filter((item) => inMangaloreBbox(Number(item.latitude), Number(item.longitude))) : [];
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
    expiresAt: report.expiresAt || null,
  };
  if (!inMangaloreBbox(payload.latitude, payload.longitude)) throw new Error("Choose a report location inside the Mangalore map area.");
  const files = Array.isArray(report.photos) ? report.photos : [];
  if (files.length > MAX_PHOTOS) throw new Error(`You can attach up to ${MAX_PHOTOS} photos.`);
  if (firebaseConfigured && auth?.currentUser) {
    if (files.length && !storage) throw new Error("Photo storage is not configured.");
    const token = await auth.currentUser.getIdToken();
    const reportId = crypto.randomUUID();
    const uploaded = [];
    try {
      for (let index = 0; index < files.length; index += 1) {
        const file = files[index];
        const extension = file.name.split(".").pop()?.toLowerCase() || "";
        if (!PHOTO_TYPES.has(file.type) || !PHOTO_EXTENSIONS.has(extension)) throw new Error(`${file.name} is not a supported JPEG, PNG, or WebP image.`);
        if (file.size > MAX_PHOTO_BYTES) throw new Error(`${file.name} is larger than 5 MB.`);
        const safeName = `${String(index + 1).padStart(2, "0")}-${file.name.replace(/[^A-Za-z0-9._-]/g, "_").slice(-80)}`;
        const storagePath = `communityReports/${auth.currentUser.uid}/${reportId}/${safeName}`;
        await new Promise((resolve, reject) => {
          const task = uploadBytesResumable(ref(storage, storagePath), file, { contentType: file.type, customMetadata: { reportId } });
          task.on("state_changed", (snapshot) => {
            if (report.onUploadProgress) report.onUploadProgress(Math.round(((index + snapshot.bytesTransferred / Math.max(snapshot.totalBytes, 1)) / files.length) * 100));
          }, reject, resolve);
        });
        uploaded.push({ storagePath, originalName: file.name.replace(/[^A-Za-z0-9._ -]/g, "_").slice(0, 120), contentType: file.type, sizeBytes: file.size });
      }
    const response = await fetch(apiUrl("/api/community"), {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ ...payload, reportId, photos: uploaded }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || "The community update could not be submitted.");
      if (result.persistenceConfirmed !== true || !result.report?.id || result.report.status !== "pending") {
        throw new Error("The backend did not confirm that this report was persisted. Please try again.");
      }
      window.dispatchEvent(new CustomEvent("auxilium:community-report-submitted", { detail: { reportId: result.report.id } }));
      return result.report;
    } catch (error) {
      await Promise.all(uploaded.map((photo) => deleteObject(ref(storage, photo.storagePath)).catch(() => undefined)));
      throw error;
    }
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
