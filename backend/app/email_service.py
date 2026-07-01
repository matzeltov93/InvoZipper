"""
E-Mail-Versand via SMTP.
Konfiguration über Umgebungsvariablen (siehe .env.example).
Im Entwicklungsmodus (SMTP_HOST nicht gesetzt) wird der Code nur ins Log geschrieben.
"""
import logging
import os
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger("invozipper.email")

SMTP_HOST     = os.getenv("SMTP_HOST", "")
SMTP_PORT     = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER     = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM     = os.getenv("SMTP_FROM", SMTP_USER)
APP_NAME      = "InvoZipper"


def _send(to_email: str, subject: str, html: str, plain: str) -> None:
    """Interner Versand-Helper."""
    if not SMTP_HOST:
        logger.warning("=" * 50)
        logger.warning("SMTP nicht konfiguriert — Code für %s: %s", to_email, plain)
        logger.warning("=" * 50)
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"{APP_NAME} <{SMTP_FROM}>"
    msg["To"]      = to_email
    msg.attach(MIMEText(plain, "plain", "utf-8"))
    msg.attach(MIMEText(html,  "html",  "utf-8"))

    context = ssl.create_default_context()
    try:
        if SMTP_PORT == 465:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=15) as server:
                server.login(SMTP_USER, SMTP_PASSWORD)
                server.sendmail(SMTP_FROM, to_email, msg.as_string())
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
                server.ehlo()
                server.starttls(context=context)
                server.login(SMTP_USER, SMTP_PASSWORD)
                server.sendmail(SMTP_FROM, to_email, msg.as_string())
        logger.info("E-Mail an %s gesendet: %s", to_email, subject)
    except Exception as exc:
        logger.error("E-Mail-Versand fehlgeschlagen: %s", exc)
        raise RuntimeError(f"E-Mail konnte nicht gesendet werden: {exc}") from exc


def _code_block(code: str) -> str:
    return f"""
    <div style="background:#f0f4f9;border-radius:12px;padding:24px;text-align:center;margin:24px 0;">
      <span style="font-size:36px;font-weight:700;letter-spacing:8px;color:#0e1f33;font-family:monospace;">{code}</span>
    </div>
    <p style="color:#888;font-size:13px;">Gültig für 10 Minuten.</p>
    """

def _wrap(body: str) -> str:
    return f'<div style="font-family:sans-serif;max-width:480px;margin:0 auto;padding:32px;"><h2 style="color:#0e1f33;margin-bottom:8px;">InvoZipper</h2>{body}</div>'


def send_verification_email(to_email: str, code: str) -> None:
    """Sendet den Registrierungs-Bestätigungscode."""
    html  = _wrap(f'<p style="color:#555;margin-bottom:0;">Gib diesen Code ein, um deine E-Mail-Adresse zu bestätigen:</p>{_code_block(code)}<p style="color:#888;font-size:13px;">Falls du kein Konto erstellt hast, ignoriere diese E-Mail.</p>')
    plain = f"Dein InvoZipper-Bestätigungscode: {code}\n\nGültig für 10 Minuten."
    _send(to_email, f"{code} – dein InvoZipper-Bestätigungscode", html, plain)


def send_reset_email(to_email: str, code: str) -> None:
    """Sendet den Passwort-Reset-Code."""
    html  = _wrap(f'<p style="color:#555;margin-bottom:0;">Du hast ein neues Passwort für deinen InvoZipper-Account angefordert. Gib diesen Code ein:</p>{_code_block(code)}<p style="color:#888;font-size:13px;">Falls du kein neues Passwort angefordert hast, ignoriere diese E-Mail. Dein Passwort bleibt unverändert.</p>')
    plain = f"Dein InvoZipper-Passwort-Reset-Code: {code}\n\nGültig für 10 Minuten.\n\nFalls du kein neues Passwort angefordert hast, ignoriere diese E-Mail."
    _send(to_email, f"{code} – InvoZipper Passwort zurücksetzen", html, plain)
