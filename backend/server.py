"""Minimal dependency-free HTTP API for AUXILIUM routing."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .community import (
    AuthenticationError,
    AuthorizationError,
    ReportAlreadyReviewedError,
    ReportNotFoundError,
    create_firebase_report,
    firebase_admin_config_status,
    load_all_firebase_reports,
    load_all_firebase_route_requests,
    load_trusted_community_reports,
    moderate_firebase_report,
    moderate_firebase_route_request,
    resolve_firebase_report,
    delete_firebase_report,
    firestore_to_json,
)
from .routing import PROFILES, load_graph


ROOT = Path(__file__).resolve().parents[1]
GRAPH = load_graph(ROOT / "data-pipeline/output/pedestrian_paths.geojson", ROOT / "data-pipeline/output/mangalore_mapillary_accessibility.geojson")
COMMUNITY_REPORTS_FILE = ROOT / "data-pipeline/output/community_reports.json"
COVERAGE_FILE = ROOT / "data-pipeline/output/mangalore_ai_coverage_report.json"


def status_payload():
    try:
        coverage = json.loads(COVERAGE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        coverage = {}
    return {
        "service": "auxilium-routing",
        "graph_nodes": len(GRAPH.coordinates),
        "graph_edges": sum(len(edges) for edges in GRAPH.adjacency.values()),
        "community_data_mode": "firebase_admin_or_local_fixture",
        "firebase_admin": firebase_admin_config_status(),
        "coverage": coverage,
    }


def _point(value, name):
    if isinstance(value, dict):
        lat, lon = value.get("lat"), value.get("lon")
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        lat, lon = value
    else:
        raise ValueError(f"{name} must contain lat and lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"{name} coordinates are invalid")
    return (float(lon), float(lat))


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        body = json.dumps(firestore_to_json(payload), allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", os.getenv("AUXILIUM_CORS_ORIGIN", "http://localhost:5173"))
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # Client disconnected before the response finished writing.
            return

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", os.getenv("AUXILIUM_CORS_ORIGIN", "http://localhost:5173"))
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.end_headers()

    def do_GET(self):
        if self.path == "/api/health":
            self._send(200, {"ok": True, "nodes": len(GRAPH.coordinates), "edges": sum(len(edges) for edges in GRAPH.adjacency.values())})
            return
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
                token = self._bearer_token()
                from .community import verify_admin_token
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
                from .community import verify_admin_token
                verify_admin_token(self._bearer_token())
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

    def _bearer_token(self):
        authorization = self.headers.get("Authorization", "")
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise AuthenticationError("Authentication is required.")
        return authorization[7:].strip()

    def do_POST(self):
        is_report_mod = self.path.startswith("/api/admin/community-reports/") and self.path.endswith("/moderate")
        is_route_mod = self.path.startswith("/api/admin/route-requests/") and self.path.endswith("/moderate")
        is_report_resolve = self.path.startswith("/api/admin/community-reports/") and self.path.endswith("/resolve")
        if is_report_mod or is_route_mod or is_report_resolve:
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size > 8_000:
                    raise ValueError("Request is too large")
                raw_body = self.rfile.read(size)
                # Resolve is intentionally a body-less POST.  Treat an empty
                # body as an empty object while retaining strict JSON parsing
                # for operations that require a payload.
                request = json.loads(raw_body) if raw_body.strip() else {}
                if is_report_resolve:
                    item_id = self.path[len("/api/admin/community-reports/"):-len("/resolve")].strip("/")
                    result = resolve_firebase_report(self._bearer_token(), item_id)
                    self._send(200, {"report": result})
                elif is_report_mod:
                    item_id = self.path[len("/api/admin/community-reports/"):-len("/moderate")].strip("/")
                    result = moderate_firebase_report(self._bearer_token(), item_id, request.get("decision"), request.get("rejectionReason"))
                    self._send(200, {"report": result})
                else:
                    item_id = self.path[len("/api/admin/route-requests/"):-len("/moderate")].strip("/")
                    result = moderate_firebase_route_request(self._bearer_token(), item_id, request.get("decision"), request.get("rejectionReason"))
                    self._send(200, {"request": result})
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
                self._send(503, {"error": f"Moderation service unavailable: {error}"})
            return
        if self.path not in {"/api/routes", "/api/community"}:
            self._send(404, {"error": "Not found"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 32_000:
                raise ValueError("Request is too large")
            request = json.loads(self.rfile.read(size))
            if self.path == "/api/community":
                report = create_firebase_report(self._bearer_token(), request)
                self._send(201, {"report": report, "persistenceConfirmed": True})
                return
            profile = request.get("profile", "general")
            if profile not in PROFILES:
                raise ValueError("profile must be general, wheelchair, or walking_difficulty")
            count = request.get("alternatives", 3)
            if not isinstance(count, int) or not 1 <= count <= 3:
                raise ValueError("alternatives must be an integer from 1 to 3")
            start, destination = _point(request.get("start"), "start"), _point(request.get("destination"), "destination")
            start_node, start_snap = GRAPH.nearest_node(start)
            destination_node, destination_snap = GRAPH.nearest_node(destination)
            snap_warnings = []
            if start_snap > 100:
                snap_warnings.append(f"Start snapped {round(start_snap)} m to mapped pedestrian data")
            if destination_snap > 100:
                snap_warnings.append(f"Destination snapped {round(destination_snap)} m to mapped pedestrian data")
            reports, report_source, report_warning = load_trusted_community_reports(COMMUNITY_REPORTS_FILE)
            routes = GRAPH.alternatives(start_node, destination_node, profile, count, reports)
            if not routes:
                self._send(422, {"error": "No pedestrian route was found for this profile"})
                return
            valid_routes = []
            for route in routes:
                valid, _ = GRAPH.validate_route(route, start_node, destination_node)
                if valid:
                    payload = GRAPH.serialize_route(route, start, destination, profile, snap_warnings, reports)
                    if report_warning:
                        payload["warnings"].append(report_warning)
                        payload["communityDataStatus"] = report_source
                    else:
                        payload["communityDataStatus"] = report_source
                    valid_routes.append(payload)
            if not valid_routes:
                self._send(422, {"error": "No complete pedestrian route was found for this profile"})
                return
            self._send(200, {"routes": valid_routes, "requested": {"start": start, "destination": destination}})
        except AuthenticationError as error:
            self._send(401, {"error": str(error)})
        except AuthorizationError as error:
            self._send(403, {"error": str(error)})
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
            report_id = self.path[len(prefix):].strip("/")
            result = delete_firebase_report(self._bearer_token(), report_id)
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


if __name__ == "__main__":
    port = int(os.getenv("AUXILIUM_ROUTING_PORT", "8000"))
    print(f"AUXILIUM routing API listening on http://localhost:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
