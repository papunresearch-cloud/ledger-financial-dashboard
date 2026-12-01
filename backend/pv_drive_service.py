"""Lightweight Google Drive v3 REST service for Price-Volume-Chart (Vercel + Local)."""
from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import Any

import requests

_PV_FOLDER_NAME = "Price-Volume-Chart"
_DRIVE_API = "https://www.googleapis.com/drive/v3"
_UPLOAD_API = "https://www.googleapis.com/upload/drive/v3"
_TOKEN_URL = "https://oauth2.googleapis.com/token"


def _sanitize_filename(name: str) -> str:
    keep = "".join(c for c in str(name or "").strip() if c.isalnum() or c in ("-", "_", ".", " "))
    keep = keep.strip().replace(" ", "_")
    if not keep:
        keep = "MERGED_DATA"
    if not keep.lower().endswith(".csv"):
        keep += ".csv"
    return keep


def _get_access_token() -> str:
    """Obtain a fresh Google Drive OAuth2 access token from env vars or local token.json."""
    token_json_str = os.environ.get("GOOGLE_DRIVE_TOKEN_JSON", "").strip()
    token_data: dict[str, Any] = {}
    if token_json_str:
        token_data = json.loads(token_json_str)
    else:
        # Local dev fallback: check sibling ledger-desktop/backend/token.json
        local_tok = Path(__file__).resolve().parent.parent.parent / "ledger-desktop" / "backend" / "token.json"
        if local_tok.is_file():
            token_data = json.loads(local_tok.read_text(encoding="utf-8"))

    client_id = os.environ.get("GOOGLE_DRIVE_CLIENT_ID", "").strip() or token_data.get("client_id", "")
    client_secret = os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET", "").strip() or token_data.get("client_secret", "")
    refresh_token = os.environ.get("GOOGLE_DRIVE_REFRESH_TOKEN", "").strip() or token_data.get("refresh_token", "")

    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "Google Drive not configured. Set GOOGLE_DRIVE_TOKEN_JSON (or GOOGLE_DRIVE_CLIENT_ID, "
            "GOOGLE_DRIVE_CLIENT_SECRET, GOOGLE_DRIVE_REFRESH_TOKEN) in Vercel Environment Variables."
        )

    resp = requests.post(
        _TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=15,
    )
    if not resp.ok:
        raise RuntimeError(f"Google OAuth token refresh failed ({resp.status_code}): {resp.text[:300]}")
    return resp.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _get_or_create_pv_folder_id(token: str) -> str:
    q = f"name = '{_PV_FOLDER_NAME}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    r = requests.get(
        f"{_DRIVE_API}/files",
        headers=_headers(token),
        params={"q": q, "spaces": "drive", "fields": "files(id,name)", "pageSize": 5},
        timeout=15,
    )
    r.raise_for_status()
    files = r.json().get("files", [])
    if files:
        return files[0]["id"]

    cr = requests.post(
        f"{_DRIVE_API}/files",
        headers={**_headers(token), "Content-Type": "application/json"},
        json={"name": _PV_FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"},
        params={"fields": "id"},
        timeout=15,
    )
    cr.raise_for_status()
    return cr.json()["id"]


def _find_drive_csv(token: str, folder_id: str, filename: str) -> dict[str, Any] | None:
    safe_name = filename.replace("'", "\\'")
    q = f"'{folder_id}' in parents and name = '{safe_name}' and trashed = false"
    r = requests.get(
        f"{_DRIVE_API}/files",
        headers=_headers(token),
        params={"q": q, "spaces": "drive", "fields": "files(id,name,size,modifiedTime)", "pageSize": 5},
        timeout=15,
    )
    r.raise_for_status()
    files = r.json().get("files", [])
    return files[0] if files else None


def _download_drive_text(token: str, file_id: str) -> str:
    r = requests.get(f"{_DRIVE_API}/files/{file_id}", headers=_headers(token), params={"alt": "media"}, timeout=30)
    r.raise_for_status()
    return r.content.decode("utf-8-sig")


def _upload_drive_text(token: str, folder_id: str, filename: str, text: str, existing_file_id: str | None = None) -> str:
    data_bytes = text.encode("utf-8")
    if existing_file_id:
        r = requests.patch(
            f"{_UPLOAD_API}/files/{existing_file_id}",
            headers={**_headers(token), "Content-Type": "text/csv"},
            params={"uploadType": "media", "fields": "id"},
            data=data_bytes,
            timeout=30,
        )
        r.raise_for_status()
        return r.json().get("id", existing_file_id)

    boundary = "===PV_BOUNDARY_7F9A==="
    meta_json = json.dumps({"name": filename, "parents": [folder_id], "mimeType": "text/csv"})
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{meta_json}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: text/csv; charset=UTF-8\r\n\r\n"
    ).encode("utf-8") + data_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    r = requests.post(
        f"{_UPLOAD_API}/files",
        headers={**_headers(token), "Content-Type": f"multipart/related; boundary={boundary}"},
        params={"uploadType": "multipart", "fields": "id"},
        data=body,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["id"]


def pv_list_files() -> dict[str, Any]:
    token = _get_access_token()
    folder_id = _get_or_create_pv_folder_id(token)
    q = f"'{folder_id}' in parents and trashed = false and name contains '.csv'"
    r = requests.get(
        f"{_DRIVE_API}/files",
        headers=_headers(token),
        params={"q": q, "spaces": "drive", "orderBy": "modifiedTime desc", "fields": "files(id,name,size,modifiedTime)", "pageSize": 100},
        timeout=20,
    )
    r.raise_for_status()
    files = []
    for f in r.json().get("files", []):
        if not str(f.get("name", "")).lower().endswith(".csv"):
            continue
        files.append({
            "name": f["name"],
            "size": int(f.get("size") or 0),
            "modified": (f.get("modifiedTime") or "")[:19].replace("T", " "),
            "storage": "Google Drive",
        })
    return {"folder": f"Google Drive / {_PV_FOLDER_NAME}", "storage": "gdrive", "files": files}


def pv_load_file(fname: str) -> dict[str, Any]:
    filename = _sanitize_filename(fname)
    token = _get_access_token()
    folder_id = _get_or_create_pv_folder_id(token)
    fobj = _find_drive_csv(token, folder_id, filename)
    if not fobj:
        raise FileNotFoundError(f"File not found in Google Drive: {filename}")
    txt = _download_drive_text(token, fobj["id"])
    reader = csv.DictReader(io.StringIO(txt))
    return {
        "file": filename,
        "path": f"Google Drive / {_PV_FOLDER_NAME} / {filename}",
        "headers": list(reader.fieldnames or []),
        "rows": list(reader),
    }


def pv_check_file(fname: str) -> dict[str, Any]:
    filename = _sanitize_filename(fname)
    token = _get_access_token()
    folder_id = _get_or_create_pv_folder_id(token)
    fobj = _find_drive_csv(token, folder_id, filename)
    loc = f"Google Drive / {_PV_FOLDER_NAME} / {filename}"
    if not fobj:
        return {"exists": False, "filename": filename, "path": loc}

    txt = _download_drive_text(token, fobj["id"])
    dates = []
    ex_dates = []
    for r in csv.DictReader(io.StringIO(txt)):
        dt = (r.get("Date") or "").strip()
        if dt:
            dates.append(dt)
        adj = (r.get("Price_Adjustment") or "").strip()
        if adj:
            for part in adj.split(";"):
                pieces = [p.strip() for p in part.split("|")]
                if len(pieces) >= 2 and pieces[0]:
                    ex_dates.append(f"{pieces[0]} ({pieces[1]})")
    dates_sorted = sorted(dates)
    return {
        "exists": True,
        "filename": filename,
        "path": loc,
        "startDate": dates_sorted[0] if dates_sorted else "--",
        "endDate": dates_sorted[-1] if dates_sorted else "--",
        "days": len(dates),
        "exDates": ex_dates,
    }


def pv_save_merged(fname: str, mode: str, headers: list[str], new_rows: list[dict[str, Any]]) -> dict[str, Any]:
    filename = _sanitize_filename(fname)
    mode = (mode or "update").strip().lower()
    token = _get_access_token()
    folder_id = _get_or_create_pv_folder_id(token)
    fobj = _find_drive_csv(token, folder_id, filename)
    file_id = fobj["id"] if fobj else None
    existed = bool(file_id)

    existing_by_date: dict[str, dict[str, Any]] = {}
    existing_headers: list[str] | None = None

    if existed and mode == "update" and file_id:
        txt = _download_drive_text(token, file_id)
        reader = csv.DictReader(io.StringIO(txt))
        existing_headers = list(reader.fieldnames or headers)
        for r in reader:
            dt = (r.get("Date") or "").strip()
            if dt:
                existing_by_date[dt] = r

    final_headers = list(existing_headers) if existing_headers else list(headers)
    for h in headers:
        if h not in final_headers:
            final_headers.append(h)

    added_count = 0
    skipped_existing = 0
    for r in new_rows:
        dt = (r.get("Date") or "").strip()
        if not dt:
            continue
        if dt in existing_by_date:
            skipped_existing += 1
        else:
            existing_by_date[dt] = r
            added_count += 1

    merged_rows = [existing_by_date[dt] for dt in sorted(existing_by_date.keys())]
    out_buf = io.StringIO()
    writer = csv.DictWriter(out_buf, fieldnames=final_headers, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for r in merged_rows:
        writer.writerow(r)

    _upload_drive_text(token, folder_id, filename, out_buf.getvalue(), existing_file_id=file_id)
    return {
        "ok": True,
        "mode": mode,
        "filename": filename,
        "path": f"Google Drive / {_PV_FOLDER_NAME} / {filename}",
        "existed": existed,
        "addedRows": added_count,
        "skippedExistingRows": skipped_existing,
        "totalRows": len(merged_rows),
    }


def pv_save_adjustments(fname: str, adjustments: list[dict[str, Any]]) -> dict[str, Any]:
    filename = _sanitize_filename(fname)
    token = _get_access_token()
    folder_id = _get_or_create_pv_folder_id(token)
    fobj = _find_drive_csv(token, folder_id, filename)
    if not fobj:
        raise FileNotFoundError(f"File not found in Google Drive: {filename}")

    txt = _download_drive_text(token, fobj["id"])
    reader = csv.DictReader(io.StringIO(txt))
    headers = list(reader.fieldnames or [])
    rows = list(reader)
    if "Price_Adjustment" not in headers:
        headers.append("Price_Adjustment")

    for r in rows:
        r["Price_Adjustment"] = ""

    for adj in adjustments:
        ex_dt = (adj.get("exDate") or "").strip()
        label = (adj.get("label") or "").replace("|", "/").strip()
        factor = adj.get("factor", 1)
        if not ex_dt:
            continue
        entry = f"{ex_dt}|{label}|{factor}"
        placed = False
        for r in rows:
            if (r.get("Date") or "").strip() >= ex_dt:
                r["Price_Adjustment"] = (r["Price_Adjustment"] + "; " + entry).strip("; ")
                placed = True
                break
        if not placed and rows:
            rows[0]["Price_Adjustment"] = (rows[0]["Price_Adjustment"] + "; " + entry).strip("; ")

    out_buf = io.StringIO()
    writer = csv.DictWriter(out_buf, fieldnames=headers, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)

    _upload_drive_text(token, folder_id, filename, out_buf.getvalue(), existing_file_id=fobj["id"])
    return {"ok": True, "filename": filename, "path": f"Google Drive / {_PV_FOLDER_NAME} / {filename}", "count": len(adjustments)}
