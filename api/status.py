"""Vercel production adapter for the local data-status endpoint."""

from http.server import BaseHTTPRequestHandler
import json
import os

from backend.server import status_payload


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(status_payload()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", os.getenv("AUXILIUM_CORS_ORIGIN", "http://localhost:5173"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

