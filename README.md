# AUXILIUM

AUXILIUM is an accessibility-aware pedestrian routing demo for Mangalore. It combines OSM pedestrian paths with Mapillary and Gemini accessibility observations, while keeping AI evidence subject to human review.

## Run locally

From the repository root, start the routing API. This uses the project `.venv`, loads the gitignored `backend/.env`, and refuses to start a second listener on port 8000:

```powershell
.\scripts\start_backend.ps1
```

In another terminal, start the frontend:

```bash
cd frontend
npm install
npm run dev
```

The backend-only `backend/.env` must contain `FIREBASE_ADMIN_PROJECT_ID=auxilium-d1311` and a valid `GOOGLE_APPLICATION_CREDENTIALS` path. Restart the backend after changing it; Firebase Admin initialization is intentionally process-scoped.

Open the local Vite URL shown in the terminal. Select two points on the map to request a route.

## Main components

- `frontend/` — React, Vite and Leaflet map application.
- `backend/` — accessibility-aware pedestrian graph and route API.
- `data-pipeline/` — OSM extraction, Mapillary/Gemini evidence, matching and review artifacts.
- `api/` — Vercel production adapters for `/api/routes` and `/api/health`.
- `firestore.rules` — owner-scoped Firebase Auth and review access rules.

## Profiles

- **General** uses valid pedestrian paths without accessibility filtering.
- **Wheelchair** excludes confirmed barriers and cautiously ranks unknown conditions.
- **Walking support** applies walking-specific costs for stairs, inclines and difficult surfaces.

AI observations remain unverified until a human reviewer accepts, rejects or flags them.

## Community updates and route requests

Signed-in users can report construction, blocked paths, surface hazards and other local conditions from the map. New reports start as pending; published or verified reports are displayed as map markers and applied by the backend to route costs and warnings. Users can also select a start and destination and submit a request for a missing pedestrian connection.

Community reports are stored in the Firestore `communityReports` collection and missing-route requests in `routeRequests`. Deploy `firestore.rules` after enabling Firebase so authenticated submissions are accepted. Local demo mode stores submissions in browser storage.

Community conditions are also passed to the routing backend. The server trust policy accepts only active `published` or `verified` reports, ignores `pending`, `rejected` and expired reports, deduplicates report IDs, and applies bounded severity/category/age costs within 70 metres of a route segment. These are route warnings and recommendation costs only; they never become confirmed accessibility evidence. For offline development, place a JSON array (or `{ "reports": [] }`) at `data-pipeline/output/community_reports.json`. The frontend request feed remains supported when Firebase is unavailable.

Reviewer controls are enabled only for Firebase users with the server-issued `reviewer` or `admin` custom claim. Set those claims through a trusted administrative process; do not add a role field from the browser or user profile. The optional backend Firebase Admin integration uses `GOOGLE_APPLICATION_CREDENTIALS` or application default credentials and reads the `communityReports` collection server-side. Without Admin credentials, the backend explicitly reports unavailable trusted community data and does not use browser-supplied moderation status for routing.

Administrator moderation is claim-protected. Configure the two approved administrator emails only in the backend environment variable `AUXILIUM_ADMIN_EMAILS` (comma-separated; never in `frontend/.env*`), then run `python -m backend.bootstrap_admin --dry-run` followed by `python -m backend.bootstrap_admin --apply` using the intended Firebase Admin credentials. Users must sign out and back in after claims change so Firebase issues a fresh ID token. The protected dashboard is served through `/api/admin/community-reports`; the backend returns 401 without a token and 403 without the trusted `admin: true` claim. To revoke a claim, remove the email from the backend secret and run `python -m backend.bootstrap_admin --revoke <email> --apply`.

## Firebase

Set these variables in `frontend/.env.local` or the deployment environment:

```text
VITE_FIREBASE_API_KEY=
VITE_FIREBASE_AUTH_DOMAIN=
VITE_FIREBASE_PROJECT_ID=
VITE_FIREBASE_STORAGE_BUCKET=
VITE_FIREBASE_MESSAGING_SENDER_ID=
VITE_FIREBASE_APP_ID=
```

Without Firebase configuration, the app opens in local demo mode and stores review decisions in browser storage. Deploy rules after configuring Firebase:

```bash
firebase deploy --only firestore:rules
```

## Vercel deployment

Keep the Vercel Root Directory at the repository root. Use:

```text
Framework Preset: Vite
Install Command: npm --prefix frontend ci
Build Command: npm --prefix frontend run build
Output Directory: frontend/dist
```

The root `api/` directory provides the production routing endpoints. Leave `VITE_ROUTING_API_URL` unset when frontend and API share the same Vercel deployment.

## Tests

```bash
python -m unittest discover -s backend/tests -v
python -m unittest discover -s data-pipeline/tests -v
cd frontend && npm run build && npm run lint
```

The 50 metre evidence-to-OSM matching threshold is defined in `data-pipeline/accessibility_quality.py` and should remain unchanged.
