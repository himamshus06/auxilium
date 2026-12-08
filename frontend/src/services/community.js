import { addDoc, collection, serverTimestamp } from "firebase/firestore";
import { deleteObject, ref, uploadBytesResumable } from "firebase/storage";
import { auth, db, firebaseConfigured, storage } from "../lib/firebase";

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

function writeLocal(key, value) {
  localStorage.setItem(key, JSON.stringify(value));
}

function normalizedTime(value) {
  if (value && typeof value.toDate === "function") return value.toDate().toISOString();
  if (value && typeof value.seconds === "number") return new Date(value.seconds * 1000).toISOString();
  return value || null;
}

function normalizedReport(id, data) {
  return { id, ...data, latitude: Number(data.latitude), longitude: Number(data.longitude), createdAt: normalizedTime(data.createdAt), expiresAt: normalizedTime(data.expiresAt) };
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
      return result.report;
    } catch (error) {
      await Promise.all(uploaded.map((photo) => deleteObject(ref(storage, photo.storagePath)).catch(() => undefined)));
      throw error;
    }
  }
  if (files.length) throw new Error("Photo uploads require a signed-in Firebase account.");
  const localReport = normalizedReport(`local-${Date.now()}`, { ...payload, status: "pending", createdBy: "local-demo", createdAt: new Date().toISOString() });
  writeLocal(REPORTS_KEY, [localReport, ...readLocal(REPORTS_KEY)]);
  return localReport;
}

export async function submitRouteRequest(request) {
  if (!inMangaloreBbox(Number(request.start.latitude), Number(request.start.longitude))
    || !inMangaloreBbox(Number(request.destination.latitude), Number(request.destination.longitude))) {
    throw new Error("Both route points must be inside the Mangalore map area.");
  }
  const payload = {
    details: request.details.trim(),
    start: { latitude: Number(request.start.latitude), longitude: Number(request.start.longitude) },
    destination: { latitude: Number(request.destination.latitude), longitude: Number(request.destination.longitude) },
    status: "pending",
    createdBy: auth?.currentUser?.uid || "local-demo",
  };
  if (firebaseConfigured && db && auth?.currentUser) {
    const reference = await addDoc(collection(db, "routeRequests"), { ...payload, createdAt: serverTimestamp() });
    return { id: reference.id, ...payload };
  }
  const key = "auxilium-route-requests";
  const localRequest = { id: `local-${Date.now()}`, ...payload, createdAt: new Date().toISOString() };
  writeLocal(key, [localRequest, ...readLocal(key)]);
  return localRequest;
}
