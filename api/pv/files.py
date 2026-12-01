"""Vercel serverless handler: list CSV files in Google Drive Price-Volume-Chart folder."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from backend.pv_drive_service import pv_list_files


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
        try:
            self._send_json(200, pv_list_files())
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})
