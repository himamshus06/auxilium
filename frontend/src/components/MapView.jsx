import { useCallback, useEffect, useRef, useState } from "react";
import { Circle, CircleMarker, MapContainer, Marker, Polyline, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import L from "leaflet";
import markerIcon from "leaflet/dist/images/marker-icon.png";
import markerIconRetina from "leaflet/dist/images/marker-icon-2x.png";
import markerShadow from "leaflet/dist/images/marker-shadow.png";
import "leaflet/dist/leaflet.css";
import { loadReviewDecisions, saveReviewDecision } from "../services/reviews";
import { submitCommunityReport, submitRouteRequest, subscribeCommunityReports } from "../services/community";

L.Icon.Default.mergeOptions({ iconUrl: markerIcon, iconRetinaUrl: markerIconRetina, shadowUrl: markerShadow });

const startIcon = L.divIcon({ className: "map-pin map-pin-start", html: "<span class='map-pin-dot'>A</span><span class='map-pin-label'>Start</span>", iconSize: [78, 42], iconAnchor: [18, 38] });
const destinationIcon = L.divIcon({ className: "map-pin map-pin-destination", html: "<span class='map-pin-dot'>B</span><span class='map-pin-label'>Destination</span>", iconSize: [112, 42], iconAnchor: [18, 38] });
const reportPointIcon = L.divIcon({ className: "map-pin map-pin-report", html: "<span class='map-pin-dot'>+</span><span class='map-pin-label'>Report location</span>", iconSize: [128, 42], iconAnchor: [18, 38] });
const inMangaloreBbox = (latitude, longitude) => Number.isFinite(latitude) && Number.isFinite(longitude)
  && latitude >= 12.80 && latitude <= 13.00 && longitude >= 74.78 && longitude <= 75.05;

function LocationSelector({ onLocationPick, reportSelectionMode, onReportLocationPick }) {
  useMapEvents({ click: (event) => {
    const point = [event.latlng.lat, event.latlng.lng];
    if (reportSelectionMode) onReportLocationPick(point);
    else onLocationPick(point);
  } });
  return null;
}

function MapViewportController({ focusPoint }) {
  const map = useMap();
  useEffect(() => {
    if (focusPoint) map.flyTo(focusPoint, Math.max(map.getZoom(), 16), { duration: 0.6 });
  }, [focusPoint, map]);
  return null;
}

function LocationTracker({ enabled, onLocation, onError }) {
  useEffect(() => {
    if (!enabled || !navigator.geolocation) {
      if (enabled) onError("Location sharing is not supported by this browser.");
      return undefined;
    }
    const watchId = navigator.geolocation.watchPosition(
      ({ coords }) => onLocation({ point: [coords.latitude, coords.longitude], accuracy: coords.accuracy }),
      (error) => onError(error.code === 1 ? "Location permission was denied. Allow it in the browser to use live location." : error.code === 2 ? "Your location is currently unavailable." : error.code === 3 ? "Location request timed out. Try live location again." : "Unable to read your location."),
      { enableHighAccuracy: true, maximumAge: 10_000, timeout: 15_000 },
    );
    return () => navigator.geolocation.clearWatch(watchId);
  }, [enabled, onError, onLocation]);
  return null;
}

function DestinationSearch({ onSelect, onClear, hasSelection }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function search(event) {
    event.preventDefault();
    const text = query.trim();
    if (text.length < 3) {
      setError("Enter at least 3 characters.");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({
        q: text,
        format: "jsonv2",
        limit: "5",
        bounded: "1",
        "accept-language": "en",
        countrycodes: "in",
        viewbox: "74.78,13.00,75.05,12.80",
      });
      const response = await fetch(`https://nominatim.openstreetmap.org/search?${params}`, { headers: { "Accept-Language": "en" } });
      if (!response.ok) throw new Error("Destination search is temporarily unavailable.");
      const data = await response.json();
      const next = data.map((item) => {
        const type = String(item.type || "").toLowerCase();
        const addressType = String(item.addresstype || "").toLowerCase();
        const approximateTypes = new Set(["city", "town", "village", "suburb", "neighbourhood", "quarter", "hamlet", "locality", "county", "state", "region", "municipality", "road", "residential", "highway"]);
        const precision = approximateTypes.has(type) || approximateTypes.has(addressType) ? "approximate" : "exact";
        const rawBounds = Array.isArray(item.boundingbox) ? item.boundingbox.map(Number) : [];
        const hasBounds = rawBounds.length === 4 && rawBounds.every(Number.isFinite) && rawBounds[0] <= rawBounds[1] && rawBounds[2] <= rawBounds[3];
        const bounds = hasBounds ? [[rawBounds[0], rawBounds[2]], [rawBounds[1], rawBounds[3]]] : null;
        const center = [Number(item.lat), Number(item.lon)];
        const radiusMeters = precision === "approximate" && bounds
          ? Math.max(...bounds.flatMap(([latitude, longitude]) => [distanceMeters(center, [latitude, longitude])]))
          : null;
        return { label: item.display_name, latitude: center[0], longitude: center[1], precision, bounds, radiusMeters };
      })
        .filter((item) => Number.isFinite(item.latitude) && Number.isFinite(item.longitude)
          && item.latitude >= 12.80 && item.latitude <= 13.00 && item.longitude >= 74.78 && item.longitude <= 75.05);
      setResults(next);
      if (!next.length) setError("No destination found inside the Mangalore study area.");
    } catch (searchError) {
      setResults([]);
      setError(searchError.message || "Destination search failed.");
    } finally {
      setLoading(false);
    }
  }

  return <div className="destination-search">
    <form onSubmit={search}>
      <input aria-label="Search destination" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search a Mangalore destination" />
      <button type="submit" disabled={loading}>{loading ? "…" : "Search"}</button>
      {(hasSelection || query || results.length > 0 || error) && <button type="button" className="clear-control search-clear" onClick={onClear} aria-label="Clear search" title="Clear search">×</button>}
    </form>
    {error && <p role="status">{error}</p>}
    {results.length > 0 && <ul aria-label="Destination search results">{results.map((result) => <li key={`${result.latitude}-${result.longitude}-${result.label}`}><button type="button" onClick={() => { onSelect(result); setResults([]); setQuery(result.label); }}>{result.label}</button></li>)}</ul>}
  </div>;
}

function distanceMeters(pointA, pointB) {
  const earthRadius = 6371000;
  const latitude = (pointB[0] - pointA[0]) * Math.PI / 180;
  const longitude = (pointB[1] - pointA[1]) * Math.PI / 180;
  const averageLatitude = (pointA[0] + pointB[0]) * Math.PI / 360;
  const x = longitude * Math.cos(averageLatitude);
  const y = latitude;
  return earthRadius * Math.sqrt(x * x + y * y);
}

function pointToSegmentMeters(point, start, end) {
  const latitudeScale = 111320;
  const longitudeScale = latitudeScale * Math.cos(point[0] * Math.PI / 180);
  const x = (point[1] - start[1]) * longitudeScale;
  const y = (point[0] - start[0]) * latitudeScale;
  const dx = (end[1] - start[1]) * longitudeScale;
  const dy = (end[0] - start[0]) * latitudeScale;
  const length = dx * dx + dy * dy;
  const t = length ? Math.max(0, Math.min(1, (x * dx + y * dy) / length)) : 0;
  return Math.hypot(x - t * dx, y - t * dy);
}

function routeCommunityReports(route, reports) {
  return reports.filter((report) => route.points?.some((point, index) => {
    if (distanceMeters(point, [report.latitude, report.longitude]) <= 70) return true;
    const nextPoint = route.points[index + 1];
    return nextPoint && pointToSegmentMeters([report.latitude, report.longitude], point, nextPoint) <= 70;
  }));
}

function OSMPathOverlay({ paths }) {
  const map = useMap();
  const [, setViewportVersion] = useState(0);
  const bounds = map.getBounds().pad(0.2);
  const visiblePaths = paths.filter((feature) => {
    const coordinates = feature.geometry?.type === "LineString" ? feature.geometry.coordinates : feature.geometry?.type === "MultiLineString" ? feature.geometry.coordinates.flat() : [];
    return coordinates.some(([lon, lat]) => bounds.contains([lat, lon]));
  }).slice(0, 2500);
  useEffect(() => {
    const updateVisiblePaths = () => setViewportVersion((version) => version + 1);
    map.on("moveend zoomend", updateVisiblePaths);
    return () => map.off("moveend zoomend", updateVisiblePaths);
  }, [map]);
  return visiblePaths.flatMap((feature) => {
    const geometry = feature.geometry || {};
    const lines = geometry.type === "LineString" ? [geometry.coordinates] : geometry.type === "MultiLineString" ? geometry.coordinates : [];
    return lines.filter((line) => Array.isArray(line) && line.length > 1).map((line, index) => <Polyline key={`${feature.id || "osm"}-${index}`} positions={line.map(([lon, lat]) => [lat, lon])} interactive={false} pathOptions={{ color: "#7c8798", weight: 2, opacity: 0.35 }} />);
  });
}

function MapView({ profile, canReview = false, onRouteChange }) {
  const [start, setStart] = useState(null);
  const [destination, setDestination] = useState(null);
  const [destinationDetails, setDestinationDetails] = useState(null);
  const [searchSelected, setSearchSelected] = useState(false);
  const [searchResetToken, setSearchResetToken] = useState(0);
  const [routes, setRoutes] = useState([]);
  const [selectedRouteIndex, setSelectedRouteIndex] = useState(0);
  const [tracking, setTracking] = useState(false);
  const [locationLoading, setLocationLoading] = useState(false);
  const [currentLocation, setCurrentLocation] = useState(null);
  const [mapFocusPoint, setMapFocusPoint] = useState(null);
  const [locationError, setLocationError] = useState("");
  const [routeError, setRouteError] = useState("");
  const [routeLoading, setRouteLoading] = useState(false);
  const [reviewSyncError, setReviewSyncError] = useState("");
  const [communityReports, setCommunityReports] = useState([]);
  const [communityError, setCommunityError] = useState("");
  const [communitySuccess, setCommunitySuccess] = useState("");
  const [communityPanel, setCommunityPanel] = useState(null);
  const [reportSelectingPoint, setReportSelectingPoint] = useState(false);
  const [reportPoint, setReportPoint] = useState(null);
  const [reportForm, setReportForm] = useState({ type: "construction", title: "", details: "", severity: "medium", latitude: "", longitude: "", expiresAt: "" });
  const [reportPhotos, setReportPhotos] = useState([]);
  const [photoUploadProgress, setPhotoUploadProgress] = useState(0);
  const [photoError, setPhotoError] = useState("");
  const [requestDetails, setRequestDetails] = useState("");
  const [communitySaving, setCommunitySaving] = useState(false);
  const [routeRequestSaving, setRouteRequestSaving] = useState(false);
  const [evidence, setEvidence] = useState([]);
  const [osmPaths, setOsmPaths] = useState([]);
  const [reviewDecisions, setReviewDecisions] = useState(() => {
    try {
      const stored = JSON.parse(localStorage.getItem("auxilium-review-decisions") || "{}");
      return Object.fromEntries(Object.entries(stored).map(([id, value]) => [id, typeof value === "string" ? { decision: value, notes: "" } : value]));
    } catch { return {}; }
  });
  const initialReviewDecisions = useRef(reviewDecisions);
  const locationRequestInFlight = useRef(false);
  const validReportLocation = inMangaloreBbox(Number(reportForm.latitude), Number(reportForm.longitude));
  const canSubmitReport = !communitySaving && Boolean(reportForm.title.trim()) && Boolean(reportForm.details.trim()) && validReportLocation;

  useEffect(() => {
    let active = true;
    loadReviewDecisions().then((remote) => {
      if (!active) return;
      const local = initialReviewDecisions.current;
      Object.entries(local).filter(([id]) => !remote[id]).forEach(([id, value]) => { saveReviewDecision(id, value.decision, value.notes); });
      if (!Object.keys(remote).length) return;
      setReviewDecisions((local) => {
        const merged = { ...local };
        Object.entries(remote).forEach(([id, value]) => { merged[id] = { ...local[id], ...value, notes: value.notes || local[id]?.notes || "" }; });
        localStorage.setItem("auxilium-review-decisions", JSON.stringify(merged));
        return merged;
      });
    }).catch(() => {
      if (active) setReviewSyncError("Cloud review sync is unavailable; using local decisions.");
    });
    return () => { active = false; };
  }, []);

  useEffect(() => subscribeCommunityReports(
    setCommunityReports,
    (error) => setCommunityError(error ? `Live community updates unavailable; showing local map data. (${error.message})` : ""),
  ), []);

  async function reviewEvidence(evidenceId, decision, notes = reviewDecisions[evidenceId]?.notes || "") {
    if (!canReview) {
      setReviewSyncError("Only authorized reviewers can change evidence decisions.");
      return;
    }
    const next = { ...reviewDecisions, [evidenceId]: { decision, notes } };
    setReviewDecisions(next);
    localStorage.setItem("auxilium-review-decisions", JSON.stringify(next));
    try { await saveReviewDecision(evidenceId, decision, notes); } catch { /* local demo remains available offline */ }
  }

  function updateReviewNotes(evidenceId, notes) {
    const next = { ...reviewDecisions, [evidenceId]: { decision: reviewDecisions[evidenceId]?.decision || "pending", notes } };
    setReviewDecisions(next);
    localStorage.setItem("auxilium-review-decisions", JSON.stringify(next));
  }

  useEffect(() => {
    let active = true;
    fetch("/data/mangalore_mapillary_accessibility.geojson")
      .then((response) => response.ok ? response.json() : null)
      .then((data) => {
        if (!active) return;
        const unique = new Map();
        for (const feature of data?.features || []) {
          const coordinates = feature?.geometry?.coordinates;
          if (feature?.geometry?.type !== "Point" || !Array.isArray(coordinates) || coordinates.length !== 2) continue;
          const id = feature.id || `${coordinates[0]}:${coordinates[1]}`;
          if (!unique.has(id)) unique.set(id, feature);
        }
        setEvidence([...unique.values()]);
      })
      .catch(() => { if (active) setEvidence([]); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    fetch("/data/pedestrian_paths.geojson")
      .then((response) => response.ok ? response.json() : null)
      .then((data) => { if (active) setOsmPaths(data?.features || []); })
      .catch(() => { if (active) setOsmPaths([]); });
    return () => { active = false; };
  }, []);

  const handleLocationUpdate = useCallback((location) => {
    setCurrentLocation(location);
    setLocationLoading(false);
    setMapFocusPoint(location.point);
    setLocationError("");
  }, []);
  const handleLocationError = useCallback((message) => {
    setLocationLoading(false);
    setLocationError(message);
    setTracking(false);
  }, []);

  const rankRoutes = useCallback((candidateRoutes) => candidateRoutes.map((route) => {
    const backendReports = Array.isArray(route.communityReports) ? route.communityReports : [];
    const localReports = routeCommunityReports(route, communityReports);
    const alerts = new Map([...backendReports, ...localReports].map((report) => [report.id, report]));
    return { ...route, communityAlerts: [...alerts.values()] };
  }), [communityReports]);

  const fetchRoute = useCallback(async (startLocation, destinationLocation, signal) => {
    setRouteLoading(true);
    setRouteError("");
    try {
      const apiBase = (import.meta.env.VITE_ROUTING_API_URL || "").replace(/\/$/, "");
      const response = await fetch(`${apiBase}/api/routes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal,
        body: JSON.stringify({
          start: { lat: startLocation[0], lon: startLocation[1] },
          destination: { lat: destinationLocation[0], lon: destinationLocation[1] },
          profile,
          alternatives: 3,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "No route was found.");
      const nextRoutes = rankRoutes((data.routes || []).map((route) => ({
        ...route,
        points: route.geometry.coordinates.map(([lon, lat]) => [lat, lon]),
      })));
      setRoutes(nextRoutes);
      setSelectedRouteIndex(0);
      onRouteChange(nextRoutes[0] || null);
    } catch (error) {
      if (error.name === "AbortError") return;
      setRoutes([]);
      setRouteError(error.message);
      onRouteChange(null);
    } finally {
      setRouteLoading(false);
    }
  }, [onRouteChange, profile, rankRoutes]);

  useEffect(() => {
    if (!start || !destination) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(() => fetchRoute(start, destination, controller.signal), 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [destination, fetchRoute, start]);

  function handleLocationPick(location) {
    if (!start || destination) {
      setStart(location);
      setDestination(null);
      setDestinationDetails(null);
      setSearchSelected(false);
      setSearchResetToken((token) => token + 1);
      setRoutes([]);
      setRouteError("");
      onRouteChange(null);
    } else {
      setDestination(location);
      setDestinationDetails({ precision: "exact" });
      setSearchSelected(false);
    }
  }

  function selectRoute(index) {
    const selectedRoute = routes[index];
    if (!selectedRoute) return;
    setSelectedRouteIndex(index);
    onRouteChange(selectedRoute);
  }

  function useCurrentLocationAsStart() {
    if (!currentLocation) return;
    setStart(currentLocation.point);
    setDestination(null);
    setDestinationDetails(null);
    setSearchSelected(false);
    setSearchResetToken((token) => token + 1);
    setRoutes([]);
    onRouteChange(null);
  }

  function openReportPanel() {
    const point = currentLocation?.point || destination || start || null;
    setReportPoint(point);
    setReportSelectingPoint(false);
    setReportForm((form) => ({ ...form, latitude: point ? point[0].toFixed(6) : "", longitude: point ? point[1].toFixed(6) : "" }));
    setCommunityPanel("report");
  }

  function startReportPointSelection() {
    setCommunityPanel("report");
    setReportSelectingPoint(true);
    setCommunityError("Click the map to choose the report location.");
  }

  function selectSearchedDestination(result) {
    const point = [result.latitude, result.longitude];
    if (!start && currentLocation) setStart(currentLocation.point);
    setDestination(point);
    setDestinationDetails(result);
    setSearchSelected(true);
    setMapFocusPoint(point);
    setRoutes([]);
    setRouteError("");
    onRouteChange(null);
  }

  function clearStartPoint() {
    setStart(null);
    setRoutes([]);
    setSelectedRouteIndex(0);
    setRouteError("");
    onRouteChange(null);
  }

  function clearDestinationPoint() {
    setDestination(null);
    setDestinationDetails(null);
    setSearchSelected(false);
    setSearchResetToken((token) => token + 1);
    setRoutes([]);
    setSelectedRouteIndex(0);
    setRouteError("");
    onRouteChange(null);
  }

  function clearSearchSelection() {
    if (searchSelected) clearDestinationPoint();
    else setSearchResetToken((token) => token + 1);
  }

  function applyReportPoint(point) {
    if (!point) return;
    setReportPoint(point);
    setReportSelectingPoint(false);
    setMapFocusPoint(point);
    setReportForm((form) => ({ ...form, latitude: point[0].toFixed(6), longitude: point[1].toFixed(6) }));
    setCommunityError("");
  }

  function clearReportLocation() {
    setReportPoint(null);
    setReportForm((form) => ({ ...form, latitude: "", longitude: "" }));
    setMapFocusPoint(null);
  }

  function handlePhotoSelection(event) {
    const selected = [...event.target.files];
    if (reportPhotos.length + selected.length > 5) {
      setCommunityError("You can attach up to 5 photos.");
      setPhotoError("You can attach up to 5 photos.");
      event.target.value = "";
      return;
    }
    const existing = new Set(reportPhotos.map(({ file }) => `${file.name}:${file.size}:${file.lastModified}`));
    const additions = [];
    for (const file of selected) {
      const extension = file.name.split(".").pop()?.toLowerCase() || "";
      if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || !["jpg", "jpeg", "png", "webp"].includes(extension)) {
        setPhotoError(`${file.name} is not a supported JPEG, PNG, or WebP image.`);
        continue;
      }
      if (file.size > 5 * 1024 * 1024) {
        setPhotoError(`${file.name} is larger than 5 MB.`);
        continue;
      }
      const key = `${file.name}:${file.size}:${file.lastModified}`;
      if (!existing.has(key)) additions.push({ file, preview: URL.createObjectURL(file) });
      existing.add(key);
    }
    setReportPhotos((photos) => [...photos, ...additions]);
    if (additions.length && !selected.some((file) => file.size > 5 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(file.type))) setPhotoError("");
    event.target.value = "";
  }

  function removePhoto(index) {
    setReportPhotos((photos) => {
      const next = [...photos];
      URL.revokeObjectURL(next[index].preview);
      next.splice(index, 1);
      return next;
    });
  }

  function useCurrentLocationForReport() {
    if (currentLocation?.point) {
      applyReportPoint(currentLocation.point);
      return;
    }
    if (!navigator.geolocation) {
      setCommunityError("Current location is not supported by this browser.");
      return;
    }
    if (locationRequestInFlight.current) return;
    locationRequestInFlight.current = true;
    setCommunityError("Requesting your current location…");
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        const point = [coords.latitude, coords.longitude];
        setCurrentLocation({ point, accuracy: coords.accuracy });
        setMapFocusPoint(point);
        applyReportPoint(point);
      },
      (error) => {
        const message = error.code === 1 ? "Location permission was denied. Allow it in the browser or choose a map point." : error.code === 2 ? "Your location is currently unavailable." : error.code === 3 ? "Location request timed out. Try again or choose a map point." : "Unable to read your location.";
        setCommunityError(message);
      },
      { enableHighAccuracy: true, maximumAge: 10_000, timeout: 15_000 },
    );
    window.setTimeout(() => { locationRequestInFlight.current = false; }, 15_500);
  }

  function openRouteRequestPanel() {
    setCommunityPanel("route-request");
    if (!start || !destination) setCommunityError("Select a start and destination on the map before requesting a missing route.");
  }

  async function handleReportSubmit(event) {
    event.preventDefault();
    setCommunitySaving(true);
    setCommunityError("");
    if (photoError) {
      setCommunityError(photoError);
      setCommunitySaving(false);
      return;
    }
    if (!validReportLocation) {
      setCommunityError("Choose a valid report location using your current location or a map point.");
      setCommunitySaving(false);
      return;
    }
    try {
      await submitCommunityReport({ ...reportForm, photos: reportPhotos.map(({ file }) => file), onUploadProgress: setPhotoUploadProgress });
      setCommunitySuccess("Report submitted successfully! Pending admin verification.");
      setCommunityPanel(null);
      setReportPoint(null);
      setReportSelectingPoint(false);
      setReportForm({ type: "construction", title: "", details: "", severity: "medium", latitude: reportForm.latitude, longitude: reportForm.longitude, expiresAt: "" });
      reportPhotos.forEach(({ preview }) => URL.revokeObjectURL(preview));
      setReportPhotos([]);
      setPhotoError("");
      setPhotoUploadProgress(0);
    } catch (error) {
      setCommunityError(error.message || "The update could not be submitted.");
    } finally { setCommunitySaving(false); }
  }

  async function handleRouteRequestSubmit(event) {
    event.preventDefault();
    if (!start || !destination) {
      setCommunityError("Select a start and destination on the map before requesting a missing route.");
      return;
    }
    if (!requestDetails.trim()) {
      setCommunityError("Explain why this missing route is needed.");
      return;
    }
    setRouteRequestSaving(true);
    setCommunityError("");
    try {
      await submitRouteRequest({ details: requestDetails, profile, start: { latitude: start[0], longitude: start[1] }, destination: { latitude: destination[0], longitude: destination[1] } });
      setRequestDetails("");
      setCommunityPanel(null);
      setCommunitySuccess("Route request submitted successfully.");
    } catch (error) {
      setCommunityError(error.message || "The route request could not be submitted.");
    } finally { setRouteRequestSaving(false); }
  }

  return <div className="map-canvas">
    <MapContainer center={[12.9015, 74.8132]} zoom={15} className="leaflet-map" zoomControl={false}>
      <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
      <LocationSelector onLocationPick={handleLocationPick} reportSelectionMode={reportSelectingPoint} onReportLocationPick={applyReportPoint} />
      <MapViewportController focusPoint={mapFocusPoint} />
      <LocationTracker enabled={tracking} onLocation={handleLocationUpdate} onError={handleLocationError} />
      {start && <Marker position={start} icon={startIcon}><Popup>Start location</Popup></Marker>}
      {destination && destinationDetails?.precision !== "approximate" && <Marker position={destination} icon={destinationIcon}><Popup>Exact destination</Popup></Marker>}
      {destination && destinationDetails?.precision === "approximate" && destinationDetails.radiusMeters ? <Circle center={destination} radius={destinationDetails.radiusMeters} pathOptions={{ color: "#a52a2a", fillColor: "#a52a2a", fillOpacity: 0.1, weight: 2, dashArray: "6 5" }}><Popup>Approximate destination area. Routing uses the geocoder-provided centre point.</Popup></Circle> : null}
      {destination && destinationDetails?.precision === "approximate" && !destinationDetails.radiusMeters && <CircleMarker center={destination} radius={10} pathOptions={{ color: "#fff", weight: 3, fillColor: "#a52a2a", fillOpacity: 0.9 }}><Popup>Approximate destination centre. The provider did not supply an area boundary.</Popup></CircleMarker>}
      {reportPoint && <Marker position={reportPoint} icon={reportPointIcon}><Popup>Selected report location</Popup></Marker>}
      {currentLocation && <>
        <Circle center={currentLocation.point} radius={currentLocation.accuracy} pathOptions={{ color: "#2351d8", fillColor: "#2351d8", fillOpacity: 0.12, weight: 1 }} />
        <CircleMarker center={currentLocation.point} radius={8} pathOptions={{ color: "#fff", weight: 3, fillColor: "#2351d8", fillOpacity: 1 }}><Popup>Your live location</Popup></CircleMarker>
      </>}
      <OSMPathOverlay paths={osmPaths} />
      {communityReports.map((report) => <CircleMarker key={report.id} center={[report.latitude, report.longitude]} radius={8} pathOptions={{ color: report.severity === "high" ? "#a52a2a" : "#b87500", fillColor: report.severity === "high" ? "#d65a5a" : "#f0b44d", fillOpacity: 0.9 }}>
        <Popup><strong>Community update</strong><br />{report.title}<br /><small>{report.details}</small><br />Severity: {report.severity}<br /><em>Reported by a community member</em></Popup>
      </CircleMarker>)}
      {evidence.map((feature) => {
        const [longitude, latitude] = feature.geometry.coordinates;
        const properties = feature.properties || {};
        const isGemini = properties.source === "gemini_ai";
        const review = reviewDecisions[feature.id] || { decision: "pending", notes: "" };
        return <CircleMarker key={feature.id} center={[latitude, longitude]} radius={isGemini ? 6 : 7} pathOptions={{ color: isGemini ? "#7046b8" : "#c47b00", fillColor: isGemini ? "#a884db" : "#f2b84b", fillOpacity: 0.9 }}>
          <Popup>
            <strong>{isGemini ? "Gemini visual observation" : "Mapillary detection"}</strong><br />
            Category: {properties.feature_name || properties.evidence_type || "unknown"}<br />
            Value: {properties.predicted_value || properties.raw_value || "unknown"}<br />
            {properties.confidence !== undefined && <>Confidence: {Math.round(Number(properties.confidence) * 100)}%<br /></>}
            {properties.mapillary_image_id && <>Image ID: {properties.mapillary_image_id}<br /></>}
            {properties.model && <>Model: {properties.model}<br /></>}
            OSM path: {properties.path_id || "not associated"}<br />
            Status: {properties.verification_status || "needs_review"}<br />
            Review: {review.decision}<br />
            {canReview ? <><input aria-label="Reviewer notes" placeholder="Reviewer notes" value={review.notes || ""} onChange={(event) => updateReviewNotes(feature.id, event.target.value)} onBlur={(event) => reviewEvidence(feature.id, review.decision, event.target.value)} /><br />
            <span className="evidence-review-actions">
              <button type="button" onClick={() => reviewEvidence(feature.id, "confirmed")}>Accept</button>
              <button type="button" onClick={() => reviewEvidence(feature.id, "rejected")}>Reject</button>
              <button type="button" onClick={() => reviewEvidence(feature.id, "needs_more_evidence")}>Flag</button>
            </span><br /></> : <em>Review actions are available to authorized reviewers only.</em>}
            <em>Evidence requires human verification; it is not a confirmed accessibility fact.</em>
          </Popup>
        </CircleMarker>;
      })}
      {routes.map((route, index) => <Polyline key={`${index}-${route.distance}`} positions={route.points} eventHandlers={{ click: () => selectRoute(index) }} pathOptions={{ color: index === selectedRouteIndex ? "#2351d8" : "#68758a", weight: index === selectedRouteIndex ? 7 : 4, opacity: index === selectedRouteIndex ? 0.9 : 0.52 }} />)}
    </MapContainer>
    <div className="location-controls">
      <DestinationSearch key={searchResetToken} onSelect={selectSearchedDestination} hasSelection={searchSelected} onClear={clearSearchSelection} />
      {(start || destination) && <div className="selected-point-controls" aria-label="Selected route points">
        {start && <div className="selected-point"><span>Start selected</span><button type="button" className="clear-control" onClick={clearStartPoint} aria-label="Clear start point" title="Clear start point">×</button></div>}
        {destination && <div className="selected-point"><span>{destinationDetails?.precision === "approximate" ? "Approximate destination selected" : "Destination selected"}</span><button type="button" className="clear-control" onClick={clearDestinationPoint} aria-label="Clear destination" title="Clear destination">×</button></div>}
      </div>}
      <button type="button" className={tracking ? "location-button tracking" : "location-button"} onClick={() => { setLocationError(""); setTracking((active) => { setLocationLoading(!active); return !active; }); }} aria-pressed={tracking}>{tracking ? "Stop live location" : "Use live location"}</button>
      {currentLocation && <button type="button" className="location-button secondary" onClick={useCurrentLocationAsStart}>Set as route start</button>}
      <button type="button" className="location-button secondary" onClick={openReportPanel}>Report a condition</button>
      <button type="button" className="location-button secondary" onClick={openRouteRequestPanel}>Request a missing route</button>
      <p className="location-status" aria-live="polite">{routeLoading ? "Calculating accessible route…" : routeError || reviewSyncError || locationError || (locationLoading ? "Requesting your location…" : tracking ? "Live location active" : currentLocation ? "Location available" : "Location sharing is off")}</p>
    </div>
    {destinationDetails?.precision === "approximate" && <p className="destination-precision" role="status">Approximate destination area. The route uses the provider's centre point.</p>}
    {routes.length > 1 && <section className="route-options" aria-label="Alternative routes">
      <p>Route options</p>
      {routes.map((route, index) => <button key={`${index}-${route.distance}`} type="button" className={index === selectedRouteIndex ? "route-option selected" : "route-option"} onClick={() => selectRoute(index)} aria-pressed={index === selectedRouteIndex}>
        <strong>Route {index + 1}{route.communityAlerts?.length ? " · Reported issue" : ""}</strong><span>{(route.distance / 1000).toFixed(2)} km · {Math.round(route.duration / 60)} min</span>
      </button>)}
    </section>}
    {communityError && <p className="community-error" role="alert">{communityError}</p>}
    {communitySuccess && <p className="community-success" role="status">{communitySuccess}</p>}
    {communityPanel === "report" && <section className="community-panel" aria-label="Report a community update">
      <button className="community-close" type="button" onClick={() => setCommunityPanel(null)} aria-label="Close">×</button>
      <p className="eyebrow">Crowd-sourced update</p><h2>Tell other travellers</h2>
      <form onSubmit={handleReportSubmit} className="community-form">
        <label>Update type<select value={reportForm.type} onChange={(event) => setReportForm({ ...reportForm, type: event.target.value })}><option value="construction">Construction work</option><option value="blocked">Path blocked</option><option value="surface_hazard">Surface hazard</option><option value="missing_accessibility">Accessibility issue</option><option value="other">Other</option></select></label>
        <label>Short title<input required value={reportForm.title} onChange={(event) => setReportForm({ ...reportForm, title: event.target.value })} placeholder="Road work near the crossing" /></label>
        <label>What should people know?<textarea required value={reportForm.details} onChange={(event) => setReportForm({ ...reportForm, details: event.target.value })} placeholder="Describe what is happening and which users may be affected." /></label>
        <div className="community-location-actions"><button type="button" className="text-button" onClick={useCurrentLocationForReport}>Use my current location</button><button type="button" className="text-button" onClick={startReportPointSelection}>Choose a point on the map</button></div>
        {reportSelectingPoint && <p className="community-copy" role="status">Click anywhere on the map to place the report marker.</p>}
        {validReportLocation ? <div className="report-location-preview"><strong>Report location selected</strong><span>{Number(reportForm.latitude).toFixed(6)}, {Number(reportForm.longitude).toFixed(6)}</span><button type="button" className="text-button" onClick={clearReportLocation}>Clear and choose again</button></div> : <p className="community-copy">A report location is required. It is separate from your route start and destination.</p>}
        <div className="community-coordinate-grid"><label>Latitude<input required type="number" step="any" value={reportForm.latitude} onChange={(event) => { setReportPoint(null); setReportForm({ ...reportForm, latitude: event.target.value }); }} /></label><label>Longitude<input required type="number" step="any" value={reportForm.longitude} onChange={(event) => { setReportPoint(null); setReportForm({ ...reportForm, longitude: event.target.value }); }} /></label></div>
        <label>Severity<select value={reportForm.severity} onChange={(event) => setReportForm({ ...reportForm, severity: event.target.value })}><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select></label>
        <label>Optional photos<input type="file" accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp" multiple onChange={handlePhotoSelection} /></label>
        {reportPhotos.length > 0 && <div className="photo-preview-grid">{reportPhotos.map(({ file, preview }, index) => <div className="photo-preview" key={`${file.name}-${file.lastModified}`}><img src={preview} alt={`Selected evidence ${index + 1}`} /><button type="button" onClick={() => removePhoto(index)} aria-label={`Remove ${file.name}`}>×</button></div>)}</div>}
        {communitySaving && reportPhotos.length > 0 && <p className="community-copy" role="status">Uploading photos: {photoUploadProgress}%</p>}
        <button className="primary-button" type="submit" disabled={!canSubmitReport}>{communitySaving ? "Submitting…" : "Submit update"}</button>
      </form>
    </section>}
    {communityPanel === "route-request" && <section className="community-panel" aria-label="Request a missing route">
      <button className="community-close" type="button" onClick={() => setCommunityPanel(null)} aria-label="Close">×</button>
      <p className="eyebrow">Crowd-sourced request</p><h2>Add a route</h2>
      <p className="community-copy">Request a pedestrian connection that is missing from the current map. Select the start and destination first.</p>
      <form onSubmit={handleRouteRequestSubmit} className="community-form"><label>Why is this route needed?<textarea required value={requestDetails} onChange={(event) => setRequestDetails(event.target.value)} placeholder="There is a walkable connection through this area." /></label><button className="primary-button" type="submit" disabled={routeRequestSaving}>{routeRequestSaving ? "Submitting…" : "Submit route request"}</button></form>
    </section>}
    <p className="map-attribution">Map data © OpenStreetMap contributors · Evidence © Mapillary · Gemini observations are AI-generated and require human verification.</p>
  </div>;
}

export default MapView;
