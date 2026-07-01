import imaplib
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import Optional

from ..database import get_db
from ..models import User, ImapAccount
from ..auth import get_current_user, encrypt_password, decrypt_password

router = APIRouter(prefix="/api/imap-accounts", tags=["imap"])


class ImapAccountIn(BaseModel):
    label: str
    server: str
    port: int = 993
    username: str
    password: str
    folders: str = "*"
    use_ssl: bool = True


class ImapAccountUpdate(BaseModel):
    label: Optional[str] = None
    server: Optional[str] = None
    port: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    folders: Optional[str] = None
    use_ssl: Optional[bool] = None


class ImapAccountOut(BaseModel):
    id: int
    label: str
    server: str
    port: int
    username: str
    folders: str
    use_ssl: bool

    class Config:
        from_attributes = True


@router.get("", response_model=list[ImapAccountOut])
def list_accounts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return db.query(ImapAccount).filter(ImapAccount.user_id == current_user.id).all()


@router.post("", response_model=ImapAccountOut)
def create_account(
    req: ImapAccountIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acc = ImapAccount(
        user_id=current_user.id,
        label=req.label,
        server=req.server,
        port=req.port,
        username=req.username,
        password_enc=encrypt_password(req.password),
        folders=req.folders,
        use_ssl=req.use_ssl,
    )
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return acc


@router.put("/{account_id}", response_model=ImapAccountOut)
def update_account(
    account_id: int,
    req: ImapAccountUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acc = db.query(ImapAccount).filter(
        ImapAccount.id == account_id, ImapAccount.user_id == current_user.id
    ).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    if req.label is not None:
        acc.label = req.label
    if req.server is not None:
        acc.server = req.server
    if req.port is not None:
        acc.port = req.port
    if req.username is not None:
        acc.username = req.username
    if req.password is not None:
        acc.password_enc = encrypt_password(req.password)
    if req.folders is not None:
        acc.folders = req.folders
    if req.use_ssl is not None:
        acc.use_ssl = req.use_ssl
    db.commit()
    db.refresh(acc)
    return acc


@router.delete("/{account_id}")
def delete_account(
    account_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acc = db.query(ImapAccount).filter(
        ImapAccount.id == account_id, ImapAccount.user_id == current_user.id
    ).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    db.delete(acc)
    db.commit()
    return {"ok": True}


@router.post("/{account_id}/test")
def test_account(
    account_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acc = db.query(ImapAccount).filter(
        ImapAccount.id == account_id, ImapAccount.user_id == current_user.id
    ).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    password = decrypt_password(acc.password_enc)
    try:
        if acc.use_ssl:
            m = imaplib.IMAP4_SSL(acc.server, acc.port)
        else:
            m = imaplib.IMAP4(acc.server, acc.port)
        m.login(acc.username, password)
        m.logout()
        return {"success": True, "message": "Verbindung erfolgreich."}
    except imaplib.IMAP4.error as e:
        return {"success": False, "message": f"Login fehlgeschlagen: {e}"}
    except OSError as e:
        return {"success": False, "message": f"Verbindung fehlgeschlagen: {e}"}
