# AUXILIUM Demo Guide

## Before the demonstration

```powershell
cd D:\AUXILIUM
.\scripts\demo_preflight.ps1
.\scripts\start_backend.ps1
```

If production URLs have been configured in the environment, also run:

```powershell
.\scripts\demo_preflight.ps1 -Production
```

In a second terminal:

```powershell
cd D:\AUXILIUM
npm --prefix frontend run dev
```

Open the Vite URL. Do not run Mapillary or Gemini ingestion during the demo. Do not regenerate OSM or evidence datasets.

## Five-to-seven-minute sequence

1. **Overview — 30 seconds.** Explain that AUXILIUM combines OSM routing, reviewed accessibility evidence and trusted community conditions.
2. **Profile — 45 seconds.** Sign in with Google or use local demo mode, then show General, Wheelchair and Walking support profiles.
3. **Route — 90 seconds.** Select two points inside Mangalore. Show route alternatives, distance, duration, accessibility score and explicit warnings.
4. **Evidence — 45 seconds.** Explain that OSM paths are the routing base and AI observations remain unverified until human review.
5. **Community report — 60 seconds.** Open Report condition, choose current location or a point on the map, submit a report without a photo. Explain that it starts pending and is excluded from the public map.
6. **Admin moderation — 90 seconds.** With an authorized admin account, open `#admin`, load pending reports, show location/photo metadata, approve or reject one report, then refresh the public feed. Do not use an ordinary account for this step.
7. **Security/limitations — 30 seconds.** Explain that Firebase Admin verifies tokens and claims, pending/rejected/expired reports are excluded, and production is claimed only after smoke testing.

When demonstrating search, use an establishment/address to show the exact marker and a locality/road to show the approximate-area treatment. For live location, click the control deliberately; manual map selection does not request GPS permission. Profile changes are sent with the route request, and the route panel communicates warnings when the available evidence is unknown or unverified.

## Expected outputs

- `demo_preflight.ps1` reports PASS/WARNING/FAIL without printing secrets.
- `/api/health` returns HTTP 200.
- `/api/community` reports `source: firebase` and `available: true` when trusted live data is configured; otherwise it clearly reports unavailable/local fallback.
- Route requests return alternatives when selected points are connected to the OSM graph.
- Ordinary users cannot access the administrator endpoint.

## Safe fallback

If Firebase or the network is unavailable, use local demo mode and explain that it is a browser-local fallback, not live cloud authentication or trusted moderation. Do not claim live reports were loaded. If the backend is unavailable, demonstrate UI only and label route/community actions unavailable.

## Examiner questions

**Is Gemini output treated as truth?** No. It is structured visual evidence with `needs_review`; unknown observations remain unknown and do not prove accessibility.

**Why can a community report affect routing?** Only active trusted `published` or `verified` reports are eligible. They add bounded warnings/costs near route segments; they do not become OSM or AI evidence.

**Can a user approve their own report?** No. The backend verifies the Firebase ID token and server-issued `admin: true` claim. Client-supplied roles/statuses are ignored.

**What happens without Firebase?** The app can run in local demo mode. Trusted live community data is not falsely reported as available.

**Why is route accessibility not guaranteed?** OSM coverage, visual evidence, report freshness and real-world conditions are incomplete; the system communicates evidence and uncertainty rather than making an absolute guarantee.

**Do profiles always produce different routes?** Not necessarily. The graph applies profile-specific edge costs/restrictions, but the same route may remain optimal when no comparable alternative exists. The project contains real steps data with different profile costs; do not claim a route changed unless the displayed alternatives actually differ.

**Where does production run?** The repository is configured for a Vercel Vite frontend with root `api/` adapters. A production URL and live smoke test are not recorded here, so this must be stated as unverified until deployment is checked.
