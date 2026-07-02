"""
Runner: orchestrates an InvoZipper run as a background job.
Called from the /api/runs endpoint in a ThreadPoolExecutor.
"""
from __future__ import annotations

import logging
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import Run
from . import storage as st
from .invozipper_core import (
    ImapAccount, Transaction,
    load_transactions, imap_connect, expand_folders,
    search_inbox_for_transaction, write_report,
)
from . import drive_service as drive

logger = logging.getLogger("invozipper.runner")


def _update_run(run_id: int, **kwargs):
    """Update run record in a fresh DB session (called from worker thread)."""
    db = SessionLocal()
    try:
        run = db.query(Run).filter(Run.id == run_id).first()
        if run:
            for k, v in kwargs.items():
                setattr(run, k, v)
            db.commit()
    finally:
        db.close()


def execute_run(
    run_id: int,
    user_id: int,
    statement_files: list[tuple[str, bytes]],    # (filename, bytes)
    imap_configs: list[dict],                     # from DB ImapAccount rows
    only_missing: bool = True,
    expenses_only: bool = True,
    follow_links: bool = True,
) -> None:
    """Execute an InvoZipper run. Designed to run in a ThreadPoolExecutor."""
    _update_run(run_id, status="running", progress_message="Starte Analyse…")

    try:
        with tempfile.TemporaryDirectory() as _tmpdir:
            tmpdir = Path(_tmpdir)
            out_dir = tmpdir / "belege"
            out_dir.mkdir()

            # ── Parse transactions ──────────────────────────────────────────
            all_txs: list[Transaction] = []
            source_names = []
            for fname, fbytes in statement_files:
                tmp_file = tmpdir / fname
                tmp_file.write_bytes(fbytes)
                try:
                    txs = load_transactions(tmp_file, only_missing=only_missing, expenses_only=expenses_only)
                    all_txs.extend(txs)
                    source_names.append(fname)
                    logger.info("Datei %s: %d Transaktionen", fname, len(txs))
                except Exception as exc:
                    logger.warning("Datei %s konnte nicht gelesen werden: %s", fname, exc)

            total = len(all_txs)
            if total == 0:
                _update_run(
                    run_id, status="done", progress_current=0, progress_total=0,
                    total_count=0, found_count=0, missing_count=0,
                    finished_at=datetime.utcnow(),
                    progress_message="Keine Transaktionen gefunden.",
                )
                return

            _update_run(
                run_id, progress_total=total, total_count=total,
                progress_message=f"{total} Transaktionen geladen. Verbinde IMAP…",
            )

            # ── Search IMAP accounts ────────────────────────────────────────
            processed = 0
            for acc_cfg in imap_configs:
                account = ImapAccount(
                    label=acc_cfg["label"],
                    server=acc_cfg["server"],
                    port=acc_cfg["port"],
                    username=acc_cfg["username"],
                    password=acc_cfg["password"],
                    folders=[f.strip() for f in acc_cfg["folders"].split(",") if f.strip()],
                    use_ssl=acc_cfg["use_ssl"],
                )
                try:
                    m = imap_connect(account)
                except Exception as exc:
                    logger.error("Login fehlgeschlagen für %s: %s", account.username, exc)
                    _update_run(run_id, progress_message=f"Login für {account.label} fehlgeschlagen")
                    continue

                try:
                    account.folders = expand_folders(m, account.folders)
                except Exception:
                    pass

                broken_folders: set[str] = set()
                try:
                    for i, tx in enumerate(all_txs):
                        if tx.saved_files:
                            continue
                        _update_run(
                            run_id,
                            progress_current=processed + i + 1,
                            progress_message=f"[{account.label}] Suche {tx.counterparty} ({tx.date.strftime('%d.%m.%Y')})…",
                        )
                        try:
                            search_inbox_for_transaction(
                                m, account, tx, out_dir, broken_folders,
                                follow_links=follow_links,
                            )
                        except Exception as exc:
                            logger.exception("Fehler bei %s: %s", tx.counterparty, exc)
                finally:
                    try:
                        m.logout()
                    except Exception:
                        pass

                processed = sum(1 for t in all_txs if t.saved_files or t.hits)

            # ── Write report ────────────────────────────────────────────────
            _update_run(run_id, progress_message="Erstelle Status-Report…")
            report_local = tmpdir / "status_report.xlsx"
            write_report(all_txs, report_local)

            # ── Compute stats ───────────────────────────────────────────────
            found = sum(1 for t in all_txs if t.saved_files)
            mail_no_pdf = sum(1 for t in all_txs if t.hits and not t.saved_files)
            missing = total - found - mail_no_pdf

            # ── Upload PDFs → Google Drive (oder GCS als Fallback) ──────────
            _update_run(run_id, progress_message="Lade PDFs hoch…")
            drive_folder_url = None
            pdf_prefix = None

            pdf_files = [f for f in out_dir.iterdir() if f.is_file()]
            if pdf_files:
                if drive.is_configured():
                    try:
                        folder_id = drive.create_run_folder(run_id, datetime.utcnow())
                        for pdf_file in pdf_files:
                            drive.upload_pdf(folder_id, pdf_file.name, pdf_file.read_bytes())
                            logger.info("Drive: %s hochgeladen", pdf_file.name)
                        drive_folder_url = drive.get_folder_url(folder_id)
                        logger.info("Alle PDFs in Google Drive: %s", drive_folder_url)
                    except Exception as exc:
                        logger.error("Google Drive Upload fehlgeschlagen: %s — Fallback auf GCS", exc)
                        drive_folder_url = None

                if drive_folder_url is None:
                    # Fallback: GCS / lokaler Speicher
                    pdf_prefix = st.get_pdfs_prefix(user_id, run_id)
                    for pdf_file in pdf_files:
                        storage_path = f"{pdf_prefix}/{pdf_file.name}"
                        st.upload_bytes(storage_path, pdf_file.read_bytes(), "application/pdf")

            # ── Report → GCS (immer herunterladbar) ─────────────────────────
            _update_run(run_id, progress_message="Speichere Status-Report…")
            report_storage_path = st.get_storage_path(user_id, run_id, "status_report.xlsx")
            st.upload_file(
                report_storage_path, str(report_local),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            _update_run(
                run_id,
                status="done",
                progress_current=total,
                progress_total=total,
                found_count=found,
                mail_without_pdf_count=mail_no_pdf,
                missing_count=missing,
                total_count=total,
                report_path=report_storage_path,
                pdfs_prefix=pdf_prefix,
                drive_folder_url=drive_folder_url,
                finished_at=datetime.utcnow(),
                progress_message=f"Fertig – {found} von {total} Belegen gefunden.",
            )
            logger.info("Run %d fertig: %d/%d Belege", run_id, found, total)

    except Exception as exc:
        logger.exception("Run %d fehlgeschlagen: %s", run_id, exc)
        _update_run(
            run_id,
            status="error",
            error_message=str(exc),
            finished_at=datetime.utcnow(),
            progress_message="Fehler aufgetreten.",
        )
