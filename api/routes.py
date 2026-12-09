"""Vercel production adapter for the existing AUXILIUM routing graph."""

from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path

from backend.community import (
    AuthenticationError,
    AuthorizationError,
    ReportAlreadyReviewedError,
    ReportNotFoundError,
    create_firebase_report,
    firestore_to_json,
    load_all_firebase_reports,
    load_all_firebase_route_requests,
    load_trusted_community_reports,
    moderate_firebase_report,
    moderate_firebase_route_request,
    resolve_firebase_report,
    delete_firebase_report,
)
from backend.routing import PROFILES
from backend.server import GRAPH, _point, status_payload

ROOT = Path(__file__).resolve().parents[1]
COMMUNITY_REPORTS_FILE = ROOT / "data-pipeline/output/community_reports.json"


def serialize_route_with_community(route, start, destination, profile, snap_warnings, reports, source, warning):
    payload = GRAPH.serialize_route(route, start, destination, profile, snap_warnings, reports)
    if warning:
        payload["warnings"].append(warning)
    payload["communityDataStatus"] = source
    return payload


class handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        body = json.dumps(firestore_to_json(payload), allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", os.getenv("AUXILIUM_CORS_ORIGIN", "http://localhost:5173"))
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        if self.path == "/api/status":
            self._send(200, status_payload())
            return
        if self.path == "/api/community":
            try:
                reports, source, warning = load_trusted_community_reports(COMMUNITY_REPORTS_FILE)
                self._send(200, {
                    "reports": reports,
                    "source": source,
                    "available": source == "firebase",
                    "warning": warning,
                })
            except Exception:
                self._send(503, {"error": "Trusted community data is temporarily unavailable."})
            return
        if self.path == "/api/admin/community-reports":
            try:
                authorization = self.headers.get("Authorization", "")
                token = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
                from backend.community import verify_admin_token
                verify_admin_token(token)
                reports, available, warning = load_all_firebase_reports()
                if not available:
                    self._send(503, {"error": warning or "Trusted Firebase data is unavailable."})
                    return
                self._send(200, {"reports": reports, "source": "firebase"})
            except AuthenticationError as error:
                self._send(401, {"error": str(error)})
            except AuthorizationError as error:
                self._send(403, {"error": str(error)})
            except Exception:
                self._send(503, {"error": "Administrator report service is temporarily unavailable."})
            return
        if self.path == "/api/admin/route-requests":
            try:
                from backend.community import verify_admin_token
                authorization = self.headers.get("Authorization", "")
                token = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
                verify_admin_token(token)
                requests, available, warning = load_all_firebase_route_requests()
                if not available:
                    self._send(503, {"error": warning or "Trusted Firebase route-request data is unavailable."})
                    return
                self._send(200, {
                    "requests": requests,
                    "source": "firebase",
                    "warning": warning,
                    "documentCount": len(requests),
                    "pendingCount": sum(1 for item in requests if item.get("status") == "pending"),
                })
            except AuthenticationError as error:
                self._send(401, {"error": str(error)})
            except AuthorizationError as error:
                self._send(403, {"error": str(error)})
            except Exception:
                self._send(503, {"error": "Administrator route-request service is temporarily unavailable."})
            return
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 32_000:
                raise ValueError("Request is too large")
            raw_body = self.rfile.read(size)
            # Resolve is intentionally a body-less POST.  Treat an empty
            # body as an empty object while retaining strict JSON parsing
            # for operations that require a payload.
            request = json.loads(raw_body) if raw_body.strip() else {}
            is_report_mod = self.path.startswith("/api/admin/community-reports/") and self.path.endswith("/moderate")
            is_route_mod = self.path.startswith("/api/admin/route-requests/") and self.path.endswith("/moderate")
            is_report_resolve = self.path.startswith("/api/admin/community-reports/") and self.path.endswith("/resolve")
            if is_report_mod or is_route_mod or is_report_resolve:
                from backend.community import verify_admin_token
                authorization = self.headers.get("Authorization", "")
                token = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
                verify_admin_token(token)
                if is_report_resolve:
                    item_id = self.path[len("/api/admin/community-reports/"):-len("/resolve")].strip("/")
                    result = resolve_firebase_report(token, item_id)
                    self._send(200, {"report": result})
                elif is_report_mod:
                    item_id = self.path[len("/api/admin/community-reports/"):-len("/moderate")].strip("/")
                    result = moderate_firebase_report(token, item_id, request.get("decision"), request.get("rejectionReason"))
                    self._send(200, {"report": result})
                else:
                    item_id = self.path[len("/api/admin/route-requests/"):-len("/moderate")].strip("/")
                    result = moderate_firebase_route_request(token, item_id, request.get("decision"), request.get("rejectionReason"))
                    self._send(200, {"request": result})
                return
            if self.path == "/api/community":
                authorization = self.headers.get("Authorization", "")
                token = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
                report = create_firebase_report(token, request)
                self._send(201, {"report": report, "persistenceConfirmed": True})
                return
            if self.path != "/api/routes":
                self._send(404, {"error": "Not found"})
                return
            profile = request.get("profile", "general")
            if profile not in PROFILES:
                raise ValueError("profile must be general, wheelchair, or walking_difficulty")
            count = request.get("alternatives", 3)
            if not isinstance(count, int) or not 1 <= count <= 3:
                raise ValueError("alternatives must be an integer from 1 to 3")
            start = _point(request.get("start"), "start")
            destination = _point(request.get("destination"), "destination")
            start_node, start_snap = GRAPH.nearest_node(start)
            destination_node, destination_snap = GRAPH.nearest_node(destination)
            snap_warnings = []
            if start_snap > 100:
                snap_warnings.append(f"Start snapped {round(start_snap)} m to mapped pedestrian data")
            if destination_snap > 100:
                snap_warnings.append(f"Destination snapped {round(destination_snap)} m to mapped pedestrian data")
            reports, report_source, report_warning = load_trusted_community_reports(COMMUNITY_REPORTS_FILE)
            routes = GRAPH.alternatives(start_node, destination_node, profile, count, reports)
            valid_routes = [serialize_route_with_community(route, start, destination, profile, snap_warnings, reports, report_source, report_warning)
                for route in routes if GRAPH.validate_route(route, start_node, destination_node)[0]]
            if not valid_routes:
                self._send(422, {"error": "No complete pedestrian route was found for this profile"})
                return
            self._send(200, {"routes": valid_routes, "requested": {"start": start, "destination": destination}})
        except AuthenticationError as error:
            self._send(401, {"error": str(error)})
        except AuthorizationError as error:
            self._send(403, {"error": str(error)})
        except ReportNotFoundError as error:
            self._send(404, {"error": str(error)})
        except ReportAlreadyReviewedError as error:
            self._send(409, {"error": str(error)})
        except (ValueError, json.JSONDecodeError) as error:
            self._send(400, {"error": str(error)})
        except Exception as error:
            self._send(500, {"error": f"Routing service error: {error}"})

    def do_DELETE(self):
        prefix = "/api/admin/community-reports/"
        if not self.path.startswith(prefix) or self.path.endswith("/moderate") or self.path.endswith("/resolve"):
            self._send(404, {"error": "Not found"})
            return
        try:
            authorization = self.headers.get("Authorization", "")
            token = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
            report_id = self.path[len(prefix):].strip("/")
            result = delete_firebase_report(token, report_id)
            self._send(200, {"report": result})
        except AuthenticationError as error:
            self._send(401, {"error": str(error)})
        except AuthorizationError as error:
            self._send(403, {"error": str(error)})
        except ReportNotFoundError as error:
            self._send(404, {"error": str(error)})
        except ValueError as error:
            self._send(400, {"error": str(error)})
        except Exception:
            self._send(503, {"error": "Community report deletion service is temporarily unavailable."})
