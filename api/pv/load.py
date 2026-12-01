"""Vercel serverless handler: load a CSV file from Google Drive Price-Volume-Chart folder."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit
from backend.pv_drive_service import pv_load_file


class handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        fname = parse_qs(urlsplit(self.path).query).get("file", [""])[0]
        if not fname:
            return self._send_json(400, {"error": "Missing file parameter"})
        try:
            self._send_json(200, pv_load_file(fname))
        except FileNotFoundError as exc:
            self._send_json(404, {"error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})
