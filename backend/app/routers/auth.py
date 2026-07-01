import re
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..auth import hash_password, verify_password, create_access_token, get_current_user
from ..email_service import send_verification_email, send_reset_email

router = APIRouter(prefix="/api/auth", tags=["auth"])

# ── In-memory stores ─────────────────────────────────────────────────────────
# Registrierung: { email -> { code, expires_at, password_hash } }
_pending: dict[str, dict] = {}
# Passwort-Reset: { email -> { code, expires_at } }
_pending_reset: dict[str, dict] = {}

CODE_TTL_MINUTES = 10


# ── Passwort-Anforderungen ────────────────────────────────────────────────────
PASSWORD_RULES = [
    (r".{12,}",              "Mindestens 12 Zeichen"),
    (r"[A-Z]",               "Mindestens ein Großbuchstabe"),
    (r"[a-z]",               "Mindestens ein Kleinbuchstabe"),
    (r"\d",                  "Mindestens eine Zahl"),
    (r"[!@#$%^&*()\-_=+\[\]{}|;:',.<>?/`~\"\\]", "Mindestens ein Sonderzeichen"),
]

def validate_password(password: str) -> list[str]:
    """Gibt eine Liste der nicht erfüllten Anforderungen zurück."""
    errors = []
    for pattern, message in PASSWORD_RULES:
        if not re.search(pattern, password):
            errors.append(message)
    return errors


# ── Schemas ───────────────────────────────────────────────────────────────────
class RequestVerificationIn(BaseModel):
    email: EmailStr
    password: str

class VerifyAndRegisterIn(BaseModel):
    email: EmailStr
    code: str

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class ForgotPasswordIn(BaseModel):
    email: EmailStr

class ResetPasswordIn(BaseModel):
    email: EmailStr
    code: str
    new_password: str

class UserOut(BaseModel):
    id: int
    email: str
    class Config:
        from_attributes = True

class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ── Endpunkte ─────────────────────────────────────────────────────────────────

@router.post("/request-verification", status_code=200)
def request_verification(req: RequestVerificationIn, db: Session = Depends(get_db)):
    """
    Schritt 1: E-Mail + Passwort einreichen.
    Validiert das Passwort und sendet einen 6-stelligen Code.
    """
    # Passwort-Anforderungen prüfen
    errors = validate_password(req.password)
    if errors:
        raise HTTPException(
            status_code=422,
            detail={"type": "password_weak", "errors": errors},
        )

    # E-Mail bereits registriert?
    existing = db.query(User).filter(User.email == req.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="E-Mail-Adresse bereits registriert.")

    # Code generieren und speichern
    code = f"{secrets.randbelow(1_000_000):06d}"
    _pending[req.email] = {
        "code": code,
        "expires_at": datetime.utcnow() + timedelta(minutes=CODE_TTL_MINUTES),
        "password_hash": hash_password(req.password),
    }

    # E-Mail senden
    try:
        send_verification_email(req.email, code)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {"message": f"Bestätigungscode an {req.email} gesendet."}


@router.post("/register", response_model=TokenOut)
def register(req: VerifyAndRegisterIn, db: Session = Depends(get_db)):
    """
    Schritt 2: Code bestätigen und Konto anlegen.
    """
    pending = _pending.get(req.email)

    if not pending:
        raise HTTPException(status_code=400, detail="Kein ausstehender Code für diese E-Mail-Adresse.")

    if datetime.utcnow() > pending["expires_at"]:
        del _pending[req.email]
        raise HTTPException(status_code=400, detail="Code abgelaufen. Bitte neu anfordern.")

    if not secrets.compare_digest(pending["code"], req.code.strip()):
        raise HTTPException(status_code=400, detail="Falscher Code. Bitte erneut prüfen.")

    # Konto anlegen
    existing = db.query(User).filter(User.email == req.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="E-Mail-Adresse bereits registriert.")

    user = User(email=req.email, password_hash=pending["password_hash"])
    db.add(user)
    db.commit()
    db.refresh(user)

    del _pending[req.email]

    token = create_access_token({"sub": user.id})
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenOut)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="E-Mail oder Passwort falsch.")
    token = create_access_token({"sub": user.id})
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/forgot-password", status_code=200)
def forgot_password(req: ForgotPasswordIn, db: Session = Depends(get_db)):
    """
    Schritt 1: E-Mail einreichen → Code senden.
    Aus Sicherheitsgründen immer mit 200 antworten (kein Hinweis ob E-Mail existiert).
    """
    user = db.query(User).filter(User.email == req.email).first()
    if user:
        code = f"{secrets.randbelow(1_000_000):06d}"
        _pending_reset[req.email] = {
            "code": code,
            "expires_at": datetime.utcnow() + timedelta(minutes=CODE_TTL_MINUTES),
        }
        try:
            send_reset_email(req.email, code)
        except RuntimeError:
            pass  # Nicht verraten ob Fehler aufgetreten ist
    return {"message": "Falls ein Konto mit dieser E-Mail existiert, wurde ein Code gesendet."}


@router.post("/reset-password", status_code=200)
def reset_password(req: ResetPasswordIn, db: Session = Depends(get_db)):
    """
    Schritt 2 + 3: Code prüfen und neues Passwort setzen.
    """
    # Passwort-Anforderungen prüfen
    errors = validate_password(req.new_password)
    if errors:
        raise HTTPException(
            status_code=422,
            detail={"type": "password_weak", "errors": errors},
        )

    pending = _pending_reset.get(req.email)
    if not pending:
        raise HTTPException(status_code=400, detail="Kein gültiger Reset-Code für diese E-Mail-Adresse.")

    if datetime.utcnow() > pending["expires_at"]:
        del _pending_reset[req.email]
        raise HTTPException(status_code=400, detail="Code abgelaufen. Bitte neu anfordern.")

    if not secrets.compare_digest(pending["code"], req.code.strip()):
        raise HTTPException(status_code=400, detail="Falscher Code. Bitte erneut prüfen.")

    user = db.query(User).filter(User.email == req.email).first()
    if not user:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")

    user.password_hash = hash_password(req.new_password)
    db.commit()
    del _pending_reset[req.email]

    return {"message": "Passwort erfolgreich geändert."}
