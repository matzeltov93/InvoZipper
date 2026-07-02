import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, ImapAccount, Run
from ..auth import get_current_user, decrypt_password
from ..runner import execute_run
from .. import storage as st

router = APIRouter(prefix="/api/runs", tags=["runs"])

# Shared thread pool for background jobs
_executor = ThreadPoolExecutor(max_workers=4)


class RunOut(BaseModel):
    id: int
    status: str
    progress_current: int
    progress_total: int
    progress_message: str
    found_count: int
    mail_without_pdf_count: int
    missing_count: int
    total_count: int
    source_files: str
    error_message: Optional[str]
    report_path: Optional[str]
    pdfs_prefix: Optional[str]
    drive_folder_url: Optional[str]
    created_at: datetime
    finished_at: Optional[datetime]

    class Config:
        from_attributes = True


@router.get("", response_model=list[RunOut])
def list_runs(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(Run)
        .filter(Run.user_id == current_user.id)
        .order_by(Run.created_at.desc())
        .all()
    )


@router.get("/{run_id}", response_model=RunOut)
def get_run(
    run_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == current_user.id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run nicht gefunden.")
    return run


@router.post("", response_model=RunOut)
async def start_run(
    files: list[UploadFile] = File(...),
    account_ids: str = Form(...),         # comma-separated account IDs
    only_missing: bool = Form(True),
    expenses_only: bool = Form(True),
    follow_links: bool = Form(True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Parse account IDs
    try:
        ids = [int(i.strip()) for i in account_ids.split(",") if i.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="Ungültige Konto-IDs.")

    if not ids:
        raise HTTPException(status_code=400, detail="Mindestens ein E-Mail-Konto auswählen.")
    if not files:
        raise HTTPException(status_code=400, detail="Mindestens eine Quelldatei hochladen.")

    # Load IMAP accounts
    imap_accounts = (
        db.query(ImapAccount)
        .filter(ImapAccount.id.in_(ids), ImapAccount.user_id == current_user.id)
        .all()
    )
    if not imap_accounts:
        raise HTTPException(status_code=400, detail="Keine gültigen E-Mail-Konten gefunden.")

    # Read uploaded files
    statement_files: list[tuple[str, bytes]] = []
    filenames = []
    for f in files:
        content = await f.read()
        statement_files.append((f.filename, content))
        filenames.append(f.filename)

    # Build IMAP config dicts with decrypted passwords
    imap_configs = []
    for acc in imap_accounts:
        imap_configs.append({
            "label": acc.label,
            "server": acc.server,
            "port": acc.port,
            "username": acc.username,
            "password": decrypt_password(acc.password_enc),
            "folders": acc.folders,
            "use_ssl": acc.use_ssl,
        })

    # Create run record
    run = Run(
        user_id=current_user.id,
        status="pending",
        source_files=", ".join(filenames),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    # Submit background job
    _executor.submit(
        execute_run,
        run.id, current_user.id,
        statement_files, imap_configs,
        only_missing, expenses_only, follow_links,
    )

    return run


@router.get("/{run_id}/progress")
async def run_progress(
    run_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Server-Sent Events stream for run progress."""
    # Verify ownership with initial DB session
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == current_user.id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run nicht gefunden.")

    user_id = current_user.id

    async def event_stream():
        from ..database import SessionLocal
        while True:
            poll_db = SessionLocal()
            try:
                r = poll_db.query(Run).filter(Run.id == run_id, Run.user_id == user_id).first()
                if r:
                    data = {
                        "status": r.status,
                        "current": r.progress_current,
                        "total": r.progress_total,
                        "message": r.progress_message,
                        "found": r.found_count,
                        "missing": r.missing_count,
                        "mail_no_pdf": r.mail_without_pdf_count,
                    }
                    yield f"data: {json.dumps(data)}\n\n"
                    if r.status in ("done", "error"):
                        break
            except Exception:
                pass
            finally:
                poll_db.close()
            await asyncio.sleep(1)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{run_id}/download/report")
def download_report(
    run_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == current_user.id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run nicht gefunden.")
    if run.status != "done" or not run.report_path:
        raise HTTPException(status_code=400, detail="Bericht noch nicht verfügbar.")
    try:
        data = st.download_bytes(run.report_path)
    except Exception:
        raise HTTPException(status_code=500, detail="Datei nicht gefunden.")
    ts = run.created_at.strftime("%Y-%m-%d")
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="status_report_{ts}.xlsx"'},
    )


@router.get("/{run_id}/download/pdfs")
def download_pdfs(
    run_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == current_user.id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run nicht gefunden.")
    if run.status != "done" or not run.pdfs_prefix:
        raise HTTPException(status_code=400, detail="PDFs noch nicht verfügbar.")
    try:
        zip_data = st.create_zip_bytes(run.pdfs_prefix)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ZIP-Erstellung fehlgeschlagen: {e}")
    ts = run.created_at.strftime("%Y-%m-%d")
    return Response(
        content=zip_data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="belege_{ts}.zip"'},
    )
