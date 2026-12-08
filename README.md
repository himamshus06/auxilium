# AUXILIUM

AUXILIUM is an accessibility-aware pedestrian routing demo for Mangalore. It combines an OSM pedestrian graph with Mapillary/Gemini observations and community-reported conditions. AI observations remain unverified until human review.

## Architecture

- `frontend/` — React, Vite, React Leaflet, Firebase client authentication and Storage uploads.
- `backend/` — Python routing graph, trusted Firebase Admin community loading and protected moderation endpoints.
- `api/` — Vercel serverless adapters for the same routing/community API surface.
- `data-pipeline/` — OSM extraction, Mapillary inventory, Gemini analysis, evidence validation and review artifacts.
- Firebase Auth — Google sign-in and ID tokens.
- Firestore — user profiles, community reports, route requests and review decisions.
- Firebase Storage — optional report photo evidence.

Vercel is configured to build the frontend and serve the root `api/` adapters. The local Python server is used for development. No production URL or live production smoke-test result is recorded in this repository, so deployment reachability is currently UNVERIFIED.

## Local setup (Windows PowerShell)

Prerequisites: Node.js/npm, Python 3.11+ recommended, Firebase CLI only when deploying rules, and a Firebase project configured for Google sign-in, Firestore and optionally Storage.

```powershell
cd D:\AUXILIUM
if (-not (Test-Path .venv\Scripts\python.exe)) { py -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend ci
```

Create `backend/.env` from `backend/.env.example`. It is backend-only and must contain `FIREBASE_ADMIN_PROJECT_ID` and either a valid `GOOGLE_APPLICATION_CREDENTIALS` path or configured Application Default Credentials. Never put service-account JSON, private keys or `GOOGLE_APPLICATION_CREDENTIALS` in frontend variables.

Create `frontend/.env.local` from `frontend/.env.example` with public Firebase web-app values. Leave `VITE_ROUTING_API_URL` empty for the local Vite `/api` proxy. Set it only for a separately deployed backend.

Start services in two terminals:

```powershell
.\scripts\start_backend.ps1
npm --prefix frontend run dev
```

Open the Vite URL shown by npm. Firebase-disabled local demo mode is useful for UI demonstrations but is not production authentication or trusted cloud moderation.

## Preflight and health checks

Run the safe, read-only preflight before a demonstration:

```powershell
.\scripts\demo_preflight.ps1
```

It reports PASS, WARNING or FAIL, does not print secrets and never stops processes. Manual checks:

For optional production smoke checks, set `AUXILIUM_PRODUCTION_FRONTEND_URL` and `AUXILIUM_PRODUCTION_API_URL`, then run:

```powershell
.\scripts\demo_preflight.ps1 -Production
```

```powershell
Invoke-WebRequest http://127.0.0.1:8000/api/health
Invoke-WebRequest http://127.0.0.1:8000/api/status
Invoke-WebRequest http://127.0.0.1:8000/api/community
```

The community response is trusted only when it reports `source: firebase` and `available: true`. Local JSON is an explicit development fallback only.

## User and moderation workflow

1. Sign in with Google or open local demo mode.
2. Choose General, Wheelchair or Walking support.
3. Click the map once for start and again for destination, or use bounded Mangalore search.
4. Review route alternatives, accessibility warnings and trusted community conditions.
5. Use current location after granting browser GPS permission.
6. Submit a report with a required location; photos are optional and require Firebase Storage.

Reports start as pending. Only trusted published/verified reports appear on the public map and affect backend route warnings/costs. Pending, rejected and expired reports are excluded.

Location search requests English results from Nominatim. Exact addresses and establishments retain an exact destination marker; locality/road/area results use provider-supplied bounds when available and clearly show that routing uses the returned centre point. Manual map selections remain exact. Live location is opt-in and reports a request, success, denial or failure state rather than continuously claiming an update is in progress. Missing-route requests validate both points and show a confirmed submission message.

Admin allowlisted emails belong only in backend `AUXILIUM_ADMIN_EMAILS`. Bootstrap claims with trusted Admin credentials:

```powershell
& .\.venv\Scripts\python.exe -m backend.bootstrap_admin --dry-run
& .\.venv\Scripts\python.exe -m backend.bootstrap_admin --apply
```

After claims change, sign out and sign in again. The frontend is only a presentation gate; every admin endpoint verifies the Firebase ID token and `admin: true` server-side. The backend returns 401 for missing/invalid authentication and 403 for authenticated non-admin users.

## Data and evidence policy

OSM paths are the routing base. Mapillary/Gemini observations are structured evidence, not automatic accessibility truth. Unknown and unverified observations remain `needs_review`; they cannot alone prove a route is accessible. Community reports affect route warnings and bounded costs only after trusted publication/verification and never become AI/OSM evidence.

Mobility profiles are sent to the backend on every route request. General uses baseline pedestrian travel time; Wheelchair avoids verified inaccessible edges and penalizes stairs, difficult surfaces, steep inclines and unknown attributes; Walking support applies lower penalties to stairs, inclines and uneven surfaces. In the current Mangalore graph, `osm_way_1459470346` is a real unverified `steps` edge whose computed cost differs by profile. This demonstrates profile-aware edge evaluation, but does not by itself prove that every final origin/destination pair will select a different route.

The Mangalore inventory contains 541 discovered Mapillary images with persisted analysis progress. Do not reprocess or regenerate that data for a normal demo.

## Firebase and deployment

Set public `VITE_FIREBASE_*` values in `frontend/.env.local` or Vercel environment variables. Keep Firebase Admin credentials server-side only. Deploy rules when appropriate:

```powershell
firebase deploy --only firestore:rules,storage
```

Repository Vercel settings are:

- Root directory: repository root
- Framework: Vite
- Install: `npm --prefix frontend ci`
- Build: `npm --prefix frontend run build`
- Output: `frontend/dist`
- API adapters: root `api/`

For a same-origin Vercel deployment, leave `VITE_ROUTING_API_URL` empty. Configure Firebase Authorized Domains with the final Vercel hostname. This repository does not contain a verified Vercel URL, production environment values or a separately hosted Python backend; those remain BLOCKED until deployment owner configuration and smoke testing are completed.

## Testing

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s backend/tests -p 'test*.py' -v
& .\.venv\Scripts\python.exe -m unittest discover -s data-pipeline/tests -p 'test*.py' -v
& .\.venv\Scripts\python.exe -m compileall -q backend api
npm --prefix frontend run lint
npm --prefix frontend run build
git diff --check
```

The frontend build may report a bundle-size warning; that is a performance warning, not a failed build.

## Troubleshooting

- Port 8000 conflict: stop the intended old AUXILIUM backend, then rerun `scripts/start_backend.ps1`; it refuses to overwrite an existing listener.
- API 502: verify `/api/health`, restart the backend, and keep the Vite proxy on `127.0.0.1:8000`.
- API 401/403: sign in again and verify the server-issued claim. Do not trust a frontend role.
- Firebase Admin unavailable: check backend-only project/credential configuration without printing credential contents.
- Storage upload error: verify Storage, bucket configuration, rules and ownership of the upload path.
- Live community unavailable: inspect `/api/community`; local fallback is expected only when trusted Firebase is genuinely unavailable.
- Admin moderation transaction error: restart the backend after code changes; moderation uses a fresh Firestore transactional wrapper for every decision.

## Known limitations and future work

- Production Vercel/API/Firebase end-to-end verification is not complete in this repository.
- Gemini output and human review remain separate; AI output is not a confirmed accessibility guarantee.
- Nominatim search depends on network availability and usage policy.
- GPS, Firebase Auth, Storage and Google sign-in require browser permissions and configured domains.
- Future work includes browser E2E tests, production monitoring and API rate limiting.
