"""Vercel serverless handler: save or update merged CSV in Google Drive Price-Volume-Chart folder."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from backend.pv_drive_service import pv_save_merged


class handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            res = pv_save_merged(
                str(body.get("filename", "MERGED")),
                str(body.get("mode", "update")),
                list(body.get("headers", [])),
                list(body.get("rows", [])),
            )
            self._send_json(200, res)
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})
