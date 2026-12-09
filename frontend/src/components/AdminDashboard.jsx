import { useEffect, useState } from "react";
import { deleteAdminReport, loadAdminReports, loadAdminRouteRequests, moderateAdminReport, moderateAdminRouteRequest, resolveAdminReport } from "../services/admin";

function dateLabel(value) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString();
}

export default function AdminDashboard({ onClose }) {
  const [reports, setReports] = useState([]);
  const [routeRequests, setRouteRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyId, setBusyId] = useState("");
  const [hasLoaded, setHasLoaded] = useState(false);
  const [routeRequestError, setRouteRequestError] = useState("");
  const [routeRequestNotice, setRouteRequestNotice] = useState("");

  async function refresh() {
    setLoading(true);
    setError("");
    setRouteRequestError("");
    try {
      const [reportResult, routeResult] = await Promise.allSettled([loadAdminReports(), loadAdminRouteRequests()]);
      if (reportResult.status === "fulfilled") {
        setReports(Array.isArray(reportResult.value.reports) ? reportResult.value.reports : []);
        setHasLoaded(true);
      } else {
        setError(reportResult.reason?.message || "Administrator report service is unavailable.");
      }
      if (routeResult.status === "fulfilled") {
        const payload = routeResult.value;
        if (payload.source !== "firebase" || !Array.isArray(payload.requests)) {
          setRouteRequestError("The administrator route-request response was not a trusted Firebase result.");
        } else {
          setRouteRequests(payload.requests);
        }
      } else {
        setRouteRequestError(routeResult.reason?.message || "Administrator route-request service is unavailable.");
      }
    } finally { setLoading(false); }
  }

  useEffect(() => {
    const initialLoad = window.setTimeout(refresh, 0);
    const handleSubmitted = () => refresh();
    const timer = window.setInterval(refresh, 30_000);
    window.addEventListener("auxilium:community-report-submitted", handleSubmitted);
    window.addEventListener("auxilium:route-request-submitted", handleSubmitted);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(initialLoad);
      window.removeEventListener("auxilium:community-report-submitted", handleSubmitted);
      window.removeEventListener("auxilium:route-request-submitted", handleSubmitted);
    };
  }, []);

  async function moderate(report, decision) {
    let rejectionReason = "";
    if (decision === "reject") {
      rejectionReason = window.prompt("Rejection reason:", "") || "";
    }
    const action = decision === "approve" ? "approve" : "reject";
    if (!window.confirm(`Confirm ${action} this report?`)) return;
    setBusyId(report.id);
    setError("");
    try {
      await moderateAdminReport(report.id, decision, rejectionReason);
      setNotice(`Report ${decision === "approve" ? "approved" : "rejected"} successfully.`);
      await refresh();
    } catch (requestError) { setError(requestError.message); } finally { setBusyId(""); }
  }

  async function resolve(report) {
    if (!window.confirm("Mark this approved report as resolved? It will disappear from the public map.")) return;
    setBusyId(report.id);
    setError("");
    try {
      await resolveAdminReport(report.id);
      setNotice("Report marked as resolved.");
      await refresh();
    } catch (requestError) { setError(requestError.message); } finally { setBusyId(""); }
  }

  async function remove(report) {
    if (!window.confirm("Permanently delete this report? This cannot be undone.")) return;
    setBusyId(report.id);
    setError("");
    try {
      await deleteAdminReport(report.id);
      setNotice("Report deleted permanently.");
      await refresh();
    } catch (requestError) { setError(requestError.message); } finally { setBusyId(""); }
  }

  async function moderateRouteRequest(request, decision) {
    let rejectionReason = "";
    if (decision === "reject") {
      rejectionReason = window.prompt("Discard reason:", "") || "";
    }
    const action = decision === "approve" ? "allow" : "discard";
    if (!window.confirm(`Confirm ${action} this route request?`)) return;
    setBusyId(request.id);
    setError("");
    setRouteRequestError("");
    setRouteRequestNotice("");
    try {
      const payload = await moderateAdminRouteRequest(request.id, decision, rejectionReason);
      const updated = payload?.request;
      if (updated?.id) {
        setRouteRequests((prev) => prev.map((item) => (item.id === updated.id ? { ...item, ...updated } : item)));
      }
      const message = `Route request ${decision === "approve" ? "allowed" : "discarded"} successfully.`;
      setNotice(message);
      setRouteRequestNotice(message);
      await refresh();
    } catch (requestError) {
      setError(requestError.message);
      setRouteRequestError(requestError.message);
    } finally { setBusyId(""); }
  }

  const pending = reports.filter((report) => report.status === "pending");
  const approved = reports.filter((report) => report.status === "approved" || report.status === "published" || report.status === "verified");
  const rejected = reports.filter((report) => report.status === "rejected");
  const reviewed = reports.filter((report) => report.status !== "pending");
  const isPendingRouteRequest = (request) => !request.status || request.status === "pending";
  const pendingRouteRequests = routeRequests.filter(isPendingRouteRequest);
  return <main className="admin-page">
    <header className="profile-page-header">
      <button className="text-button" type="button" onClick={onClose}>← Back to map</button>
      <div className="brand"><span>AUXILIUM</span><small>Administrator moderation</small></div>
      <button className="secondary-button profile-logout" type="button" onClick={refresh}>Refresh</button>
    </header>
    <section className="admin-content">
      <p className="eyebrow">Protected administrator area</p>
      <h1>Community reports</h1>
      <p className="profile-page-intro">Only reports approved here are available to the public map and trusted routing service.</p>
      {error && <div className="admin-error" role="alert"><p className="form-error">{error}</p><button className="secondary-button" type="button" onClick={refresh} disabled={loading}>Retry</button></div>}
      {notice && <p className="admin-notice" role="status">{notice}</p>}
      {loading ? <p>Loading reports…</p> : error && !hasLoaded ? <div className="admin-unavailable"><h2>Reports unavailable</h2><p>Counts are not shown because the administrator API did not return trusted Firestore data.</p></div> : <>
        <div className="admin-overview" aria-label="Moderation overview"><div><span>Pending</span><strong>{pending.length}</strong></div><div><span>Approved</span><strong>{approved.length}</strong></div><div><span>Rejected</span><strong>{rejected.length}</strong></div><div><span>Reviewed</span><strong>{reviewed.length}</strong></div></div>
        <h2>Pending ({pending.length})</h2>
        <div className="admin-report-list">{pending.length ? pending.map((report) => {
          const latitude = Number(report.latitude);
          const longitude = Number(report.longitude);
          const photos = Array.isArray(report.photos) ? report.photos : [];
          const location = Number.isFinite(latitude) && Number.isFinite(longitude) ? `${latitude.toFixed(6)}, ${longitude.toFixed(6)}` : "Location unavailable";
          return <article className="admin-report" key={report.id}>
          <div className="admin-report-heading"><h3>{report.title || "Community report"}</h3><span>{report.severity}</span></div>
          <p>{report.details || "No description"}</p>
          <small>{report.type || "other"} · submitted {dateLabel(report.createdAt)} · {location} · {Number.isFinite(latitude) && Number.isFinite(longitude) && <a href={`https://www.openstreetmap.org/?mlat=${encodeURIComponent(latitude)}&mlon=${encodeURIComponent(longitude)}#map=18/${encodeURIComponent(latitude)}/${encodeURIComponent(longitude)}`} target="_blank" rel="noreferrer">Open location</a>}</small>
          {photos.length ? <div className="admin-photo-section"><strong>Photo evidence ({photos.length})</strong><div className="admin-photo-grid">{photos.map((photo, index) => photo?.url ? <a href={photo.url} target="_blank" rel="noreferrer" key={photo.storagePath || index}><img src={photo.url} alt={photo.originalName || `Report evidence ${index + 1}`} /></a> : <span className="admin-photo-error" key={photo?.storagePath || index}>{photo?.error || "Photo is unavailable."}</span>)}</div></div> : <p className="admin-no-photo">No photo attachments.</p>}
          <div className="admin-report-actions"><button className="primary-button" type="button" disabled={busyId === report.id} onClick={() => moderate(report, "approve")}>Approve</button><button className="secondary-button" type="button" disabled={busyId === report.id} onClick={() => moderate(report, "reject")}>Reject</button><button className="secondary-button" type="button" disabled={busyId === report.id} onClick={() => remove(report)}>Delete</button></div>
        </article>;
        }) : <p>No pending reports.</p>}</div>
        <h2>Review history ({reviewed.length})</h2>
        <div className="admin-report-list">{reviewed.map((report) => { const active = report.status === "approved" || report.status === "published" || report.status === "verified"; return <article className="admin-report history" key={report.id}><div className="admin-report-heading"><h3>{report.title || "Community report"}</h3><span>{report.status}</span></div><p>{report.rejectionReason || (report.status === "resolved" ? "Resolved report" : "Reviewed report")}</p><small>{report.status === "resolved" ? `Resolved ${dateLabel(report.resolvedAt)}` : `Reviewed ${dateLabel(report.reviewedAt)}`} · reviewer recorded server-side</small><div className="admin-report-actions">{active && <button className="secondary-button" type="button" disabled={busyId === report.id} onClick={() => resolve(report)}>Mark as Resolved</button>}<button className="secondary-button" type="button" disabled={busyId === report.id} onClick={() => remove(report)}>Delete</button></div></article>; })}</div>
        <h2>Missing route requests</h2>
        {routeRequestNotice && <p className="admin-notice" role="status">{routeRequestNotice}</p>}
        {routeRequestError ? <div className="admin-unavailable" role="alert"><p>{routeRequestError}</p><button className="secondary-button" type="button" onClick={refresh} disabled={loading}>Retry route requests</button></div> : <>
          <p className="profile-page-intro">Pending requests: {pendingRouteRequests.length} · Total submitted: {routeRequests.length}</p>
          <div className="admin-report-list">{routeRequests.length ? routeRequests.map((request) => {
            const start = request.start || {};
            const destination = request.destination || {};
            const pointLabel = (point) => Number.isFinite(Number(point.latitude)) && Number.isFinite(Number(point.longitude)) ? `${Number(point.latitude).toFixed(6)}, ${Number(point.longitude).toFixed(6)}` : "Location unavailable";
            const isPending = isPendingRouteRequest(request);
            return <article className={`admin-report${isPending ? "" : " history"}`} key={request.id}>
              <div className="admin-report-heading"><h3>Missing route request</h3><span>{request.status || "pending"}</span></div>
              <p>{request.details || "No description"}</p>
              <small>Profile: {request.profile || "general"} · submitted {dateLabel(request.createdAt)}</small>
              <small>Start: {pointLabel(start)} · Destination: {pointLabel(destination)}</small>
              {!isPending && request.rejectionReason && <small>Discard reason: {request.rejectionReason}</small>}
              {isPending && <div className="admin-report-actions"><button className="primary-button" type="button" disabled={busyId === request.id} onClick={() => moderateRouteRequest(request, "approve")}>Allow</button><button className="secondary-button" type="button" disabled={busyId === request.id} onClick={() => moderateRouteRequest(request, "reject")}>Discard</button></div>}
            </article>;
          }) : <p>No route requests have been submitted.</p>}</div>
        </>}
      </>}
    </section>
  </main>;
}
