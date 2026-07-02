"""
Google Drive Upload Service.
Lädt PDF-Rechnungen in einen konfigurierten Google Drive-Ordner hoch.

Konfiguration via Umgebungsvariablen:
  GOOGLE_DRIVE_FOLDER_ID       — ID des Ziel-Ordners in Google Drive
  GOOGLE_SERVICE_ACCOUNT_JSON  — JSON-Inhalt des Service Account Keys

Der Ordner muss einmalig mit der Service-Account-E-Mail geteilt werden.
Ohne Konfiguration wird Drive-Upload übersprungen (Fallback auf GCS/lokal).
"""
from __future__ import annotations

import io
import json
import logging
import os
from datetime import datetime

logger = logging.getLogger("invozipper.drive")

DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "")

_SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def is_configured() -> bool:
    return bool(DRIVE_FOLDER_ID)


def _build_service():
    """Baut den Drive-Service mit Application Default Credentials.
    Auf Cloud Run wird der Service-Account des Containers automatisch verwendet.
    """
    import google.auth
    from googleapiclient.discovery import build

    creds, _ = google.auth.default(scopes=_SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def create_run_folder(run_id: int, run_date: datetime) -> str:
    """Erstellt einen Unterordner im konfigurierten Drive-Ordner. Gibt die Folder-ID zurück."""
    service = _build_service()
    name = f"InvoZipper – Lauf {run_date.strftime('%Y-%m-%d %H:%M')} (#{run_id})"
    meta = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [DRIVE_FOLDER_ID],
    }
    folder = service.files().create(body=meta, fields="id").execute()
    folder_id = folder["id"]
    logger.info("Drive-Ordner erstellt: %s (id=%s)", name, folder_id)
    return folder_id


def upload_pdf(folder_id: str, filename: str, content: bytes) -> None:
    """Lädt eine PDF-Datei in den angegebenen Drive-Ordner hoch."""
    from googleapiclient.http import MediaIoBaseUpload

    service = _build_service()
    meta = {"name": filename, "parents": [folder_id]}
    media = MediaIoBaseUpload(io.BytesIO(content), mimetype="application/pdf", resumable=False)
    service.files().create(body=meta, media_body=media, fields="id").execute()


def get_folder_url(folder_id: str) -> str:
    """Gibt die Google Drive URL für einen Ordner zurück."""
    return f"https://drive.google.com/drive/folders/{folder_id}"
