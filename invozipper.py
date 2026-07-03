#!/usr/bin/env python3
"""
InvoZipper — automatischer Beleg-Abruf aus IMAP-Postfächern
für Qonto- und AmEx-Buchhaltung.

Sucht in einem oder mehreren IMAP-Postfächern nach PDF-Belegen für
Transaktionen aus deinen Buchhaltungs-Exports. Erkennt Qonto- und
AmEx-Exporte automatisch, scort Mail-Kandidaten nach Plausibilität
(Rechnungsnummer, Datums-Nähe) und lädt PDF-Links aus HTML-Mails nach.

Eingabe:
  - Quelldateien (.xls/.xlsx/.csv) — Format wird automatisch erkannt
  - imap_config.ini mit IMAP-Zugangsdaten

Ausgabe pro Lauf in runs/<Zeitstempel>/:
  - belege/                            (PDF-Anhänge, sprechende Namen)
  - status_report_<Zeitstempel>.xlsx   (Übersicht)
  - invozipper_<Zeitstempel>.log       (Detail-Log)

Benutzung:
  1) imap_config.ini ausfüllen (siehe imap_config.example.ini)
  2) Quelldateien in den Ordner legen
  3) python3 invozipper.py
     — oder explizit:
     python3 invozipper.py --source qonto.csv amex_q1.csv amex_q2.csv
"""

from __future__ import annotations

import argparse
import configparser
import email
import email.utils
import getpass
import html as html_lib
import imaplib
import logging
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.header import decode_header
from pathlib import Path
from typing import Iterable

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

# ---------------------------------------------------------------------------
# Datenklassen
# ---------------------------------------------------------------------------


@dataclass
class Transaction:
    """Eine zu suchende Transaktion aus der Buchhaltung."""

    source: str  # "qonto", "amex"
    source_file: str  # Dateiname der Quelle
    row_idx: int
    date: datetime
    counterparty: str
    amount: float  # Intern immer negativ für Ausgaben
    reference: str
    category: str
    card_holder: str = ""  # Bei AmEx: ERICH METZGER / MATTHIAS MAURER
    extra_details: str = ""  # Bei AmEx: "Weitere Details" (FX, Commission, etc.)
    has_attachment_in_source: bool = False  # Bei Qonto: "Anhang" gesetzt

    # Sucht-Treffer
    hits: list[dict] = field(default_factory=list)
    saved_files: list[str] = field(default_factory=list)


@dataclass
class ImapAccount:
    """IMAP-Zugangsdaten für ein Postfach."""

    label: str
    server: str
    port: int
    username: str
    password: str
    folders: list[str]
    use_ssl: bool = True


# ---------------------------------------------------------------------------
# Vendor-Heuristiken: pro Anbieter, wie suchen wir die Rechnung im Postfach?
# ---------------------------------------------------------------------------

VENDOR_RULES: dict[str, dict] = {
    "telekom": {
        "match": ["telekom"],
        "from_hints": ["telekom.de", "rechnungonline", "@telekom"],
        "subject_hints": ["Rechnung", "Mobilfunk", "RechnungOnline"],
        "needs_receipt": True,
    },
    "american express": {
        "match": ["american express", "americanexpress", "amex"],
        "from_hints": ["americanexpress.de", "amex.com", "aexp.com"],
        "subject_hints": ["Abrechnung", "Kontoauszug", "Karte"],
        "needs_receipt": True,
    },
    "amazon": {
        "match": ["amazon payments", "amazon"],
        "from_hints": ["amazon.de", "amazon.com", "marketplace-messages@amazon"],
        "subject_hints": ["Rechnung", "Bestellung", "Order"],
        "needs_receipt": True,
    },
    "west east": {
        "match": ["west east", "west & east", "west&east"],
        "from_hints": ["west-east", "westeast", "west-and-east"],
        "subject_hints": ["Rechnung", "RE-"],
        "needs_receipt": True,
    },
    "webgo": {
        "match": ["webgo"],
        "from_hints": ["webgo.de"],
        "subject_hints": ["Rechnung", "Hosting"],
        "needs_receipt": True,
    },
    "qonto": {
        "match": ["qonto"],
        "from_hints": ["qonto.com"],
        "subject_hints": ["Rechnung", "Invoice", "Abrechnung"],
        "needs_receipt": True,
    },
    # AmEx-typische Online-Händler
    "shopify": {
        "match": ["shopify"],
        "from_hints": ["shopify.com"],
        "subject_hints": ["Rechnung", "Invoice", "receipt"],
        "needs_receipt": True,
    },
    "openai": {
        "match": ["openai", "chatgpt"],
        "from_hints": ["openai.com", "stripe.com"],
        "subject_hints": ["Receipt", "Invoice", "Rechnung", "subscription"],
        "needs_receipt": True,
    },
    "canva": {
        "match": ["canva"],
        "from_hints": ["canva.com"],
        "subject_hints": ["Receipt", "Invoice", "Rechnung"],
        "needs_receipt": True,
    },
    "apple": {
        "match": ["apple.com/bill", "itunes", "app store", "apple "],
        "from_hints": ["apple.com", "itunes.com"],
        "subject_hints": ["Rechnung", "Quittung", "Receipt"],
        "needs_receipt": True,
    },
    "accountone": {
        "match": ["accountone"],
        "from_hints": ["accountone.de", "accountone.com"],
        "subject_hints": ["Rechnung", "Invoice"],
        "needs_receipt": True,
    },
    "google": {
        "match": ["google ", "google*", "gsuite", "google workspace"],
        "from_hints": ["google.com", "payments-noreply@google.com"],
        "subject_hints": ["Rechnung", "Invoice", "Receipt"],
        "needs_receipt": True,
    },
    "microsoft": {
        "match": ["microsoft", "msft *", "msbill.info"],
        "from_hints": ["microsoft.com", "msbill.info"],
        "subject_hints": ["Rechnung", "Invoice"],
        "needs_receipt": True,
    },
    "anthropic": {
        "match": ["anthropic", "claude"],
        "from_hints": ["anthropic.com", "stripe.com"],
        "subject_hints": ["Receipt", "Invoice", "Rechnung"],
        "needs_receipt": True,
    },
    "stripe": {
        "match": ["stripe"],
        "from_hints": ["stripe.com"],
        "subject_hints": ["Receipt", "Invoice"],
        "needs_receipt": True,
    },
    "bundeskasse": {
        "match": ["bundeskasse"],
        "from_hints": [],
        "subject_hints": [],
        # Steuerzahlungen: i.d.R. kein Email-Beleg vorhanden
        "needs_receipt": False,
    },
    "finanzamt": {
        "match": ["finanzamt", "steuerverwaltung", "tax administration"],
        "from_hints": [],
        "subject_hints": [],
        "needs_receipt": False,
    },
}


def vendor_rule_for(counterparty: str) -> dict | None:
    name = (counterparty or "").lower()
    for key, rule in VENDOR_RULES.items():
        if any(m in name for m in rule["match"]):
            return rule
    return None


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------


def safe_filename(s: str, maxlen: int = 80) -> str:
    s = re.sub(r"[^\w\-.,_ €äöüÄÖÜß]", "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:maxlen]


def decode_mime(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for text, enc in parts:
        if isinstance(text, bytes):
            try:
                out.append(text.decode(enc or "utf-8", errors="replace"))
            except LookupError:
                out.append(text.decode("utf-8", errors="replace"))
        else:
            out.append(text)
    return "".join(out)


def extract_invoice_numbers(reference: str) -> list[str]:
    """Extrahiert plausibel Rechnungs-/Belegnummern aus dem Referenz-Feld."""
    if not reference or pd.isna(reference):
        return []
    tokens = []
    # Format "RE-123456" oder "RG 21574049012581"
    for pat in (
        r"RE-?\d{4,}",
        r"RG\s*\d{6,}",
        r"Rechnungs?nummer:?\s*([A-Z0-9\-]+)",
        r"Kundenkonto\s*\d{4,}",
        r"Kundennummer:?\s*\d{4,}",
        r"\b\d{8,}\b",  # längere reine Nummern
    ):
        for m in re.finditer(pat, str(reference)):
            tokens.append(m.group(0) if m.lastindex is None else m.group(1))
    # Deduplizieren, Reihenfolge erhalten
    seen, out = set(), []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def amount_search_strings(amount: float) -> list[str]:
    """Verschiedene Schreibweisen des Betrags fürs Volltext-Search.

    WICHTIG: Nur ASCII-Varianten, weil Python's imaplib non-ASCII-Werte nicht
    sauber durch SEARCH bekommt. Der "EUR"-Prefix ersetzt das €-Zeichen.
    """
    a = abs(amount)
    de = f"{a:.2f}".replace(".", ",")
    en = f"{a:.2f}"
    return [de, en, f"EUR {de}", f"{de} EUR"]


def _is_ascii(s: str) -> bool:
    try:
        s.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


# ---------------------------------------------------------------------------
# Excel einlesen
# ---------------------------------------------------------------------------


def _read_table(path: Path) -> pd.DataFrame:
    """Liest .xls/.xlsx/.csv automatisch ein.

    Bei CSV werden Trennzeichen (`,` `;` `\\t`) und Encoding
    (utf-8, utf-8-sig, cp1252, latin-1) automatisch erkannt.
    Deutsche Beträge mit Komma-Dezimaltrenner werden korrekt geparst.
    """
    ext = path.suffix.lower()
    if ext in (".xls", ".xlsx", ".xlsm"):
        return pd.read_excel(path)
    if ext in (".csv", ".tsv", ".txt"):
        last_err: Exception | None = None
        # Erst Encoding + Separator robust ermitteln
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                head = path.read_text(encoding=enc, errors="strict").splitlines()[:3]
            except UnicodeDecodeError as e:
                last_err = e
                continue
            if not head:
                continue
            # Trennzeichen anhand der ersten Zeile raten
            first = head[0]
            sep = max([";", ",", "\t"], key=lambda s: first.count(s))
            # Bei ';' ist Komma der Dezimaltrenner; bei ',' ist Punkt der Dezimaltrenner
            decimal = "," if sep == ";" else "."
            try:
                df = pd.read_csv(path, encoding=enc, sep=sep, decimal=decimal)
            except Exception as e:  # noqa: BLE001
                last_err = e
                continue
            cols = set(df.columns)
            is_qonto = "Name der Gegenpartei" in cols or "Datum des Vorgangs (lokal)" in cols
            is_amex = AMEX_REQUIRED_COLS.issubset(cols)
            if is_qonto or is_amex:
                logging.info(
                    "CSV gelesen: encoding=%s, sep=%r, decimal=%r", enc, sep, decimal
                )
                return df
        raise SystemExit(
            f"CSV {path} konnte nicht gelesen werden. Letzter Fehler: {last_err}.\n"
            "Prüfe Trennzeichen und Encoding."
        )
    raise SystemExit(f"Unbekanntes Dateiformat: {ext}. Erlaubt: .xls .xlsx .xlsm .csv .tsv")


QONTO_REQUIRED_COLS = {
    "Datum des Vorgangs (lokal)",
    "Name der Gegenpartei",
    "Gesamtbetrag (inkl. MwSt.)",
}
AMEX_REQUIRED_COLS = {"Datum", "Beschreibung", "Betrag", "Karteninhaber"}


def _detect_source(df: pd.DataFrame) -> str:
    cols = set(df.columns)
    if QONTO_REQUIRED_COLS.issubset(cols):
        return "qonto"
    if AMEX_REQUIRED_COLS.issubset(cols):
        return "amex"
    raise SystemExit(
        "Unbekanntes Format. Erkannt werden:\n"
        "  - Qonto (Spalten: Datum des Vorgangs (lokal), Name der Gegenpartei, Gesamtbetrag (inkl. MwSt.))\n"
        "  - AmEx  (Spalten: Datum, Beschreibung, Betrag, Karteninhaber)\n"
        f"Gefundene Spalten: {list(cols)}"
    )


def _parse_amex_amount(value) -> float | None:
    """AmEx-Beträge kommen je nach Export in deutschem ('42,93', '1.234,56')
    oder englischem Format ('42.98', '1,234.56', '1.0'). Beides robust parsen:
    das *letzte* Trennzeichen ist das Dezimaltrennzeichen, das andere Tausender.

    Frühere Annahme (immer '.'=Tausender) hat Punkt-Dezimalwerte zerstört —
    '58.31' wurde zu 5831, '1.0' zu 10.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    # Zahlen direkt aus Excel (float/int) unverändert übernehmen
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace("€", "").replace(" ", "").replace(" ", "")
    if not s:
        return None
    neg = s.startswith("-")
    s = s.lstrip("+-")
    last_dot, last_comma = s.rfind("."), s.rfind(",")
    if last_dot == -1 and last_comma == -1:
        num = s
    elif last_comma > last_dot:
        # Komma ist Dezimaltrennzeichen (deutsch): Punkte = Tausender
        num = s.replace(".", "").replace(",", ".")
    else:
        # Punkt ist Dezimaltrennzeichen (englisch): Kommas = Tausender
        num = s.replace(",", "")
    try:
        val = float(num)
    except ValueError:
        return None
    return -val if neg else val


def _clean_amex_merchant(description: str) -> str:
    """AmEx-Beschreibungen sind 'SHOPIFY* 466415451      DUBLIN'.

    Ziehe den Händlernamen vor dem '*' oder vor mehreren Leerzeichen.
    """
    s = re.split(r"\s{2,}", description.strip())[0]
    s = s.split("*")[0].strip()
    return s if s else description.strip()


def load_qonto_transactions(
    df: pd.DataFrame,
    source_file: str,
    only_missing: bool = True,
    expenses_only: bool = True,
) -> list[Transaction]:
    txs: list[Transaction] = []
    for idx, row in df.iterrows():
        amount = row["Gesamtbetrag (inkl. MwSt.)"]
        if pd.isna(amount) or amount == 0:
            continue
        if expenses_only and amount > 0:
            continue
        anhang_set = ("Anhang" in df.columns) and (not pd.isna(row.get("Anhang")))
        if only_missing and anhang_set:
            continue

        raw_date = row["Datum des Vorgangs (lokal)"]
        if isinstance(raw_date, datetime):
            dt = raw_date
        else:
            dt = datetime.strptime(str(raw_date), "%d-%m-%Y %H:%M:%S")

        counterparty = str(row["Name der Gegenpartei"])
        rule = vendor_rule_for(counterparty)
        if rule is not None and not rule.get("needs_receipt", True):
            logging.info("Skip ohne Belegbedarf: %s (%s)", counterparty, dt.date())
            continue

        txs.append(
            Transaction(
                source="qonto",
                source_file=source_file,
                row_idx=idx,
                date=dt,
                counterparty=counterparty,
                amount=float(amount),
                reference=str(row.get("Referenz", "")) if not pd.isna(row.get("Referenz")) else "",
                category=str(row.get("Cashflow-Kategorie", ""))
                if not pd.isna(row.get("Cashflow-Kategorie"))
                else "",
                has_attachment_in_source=anhang_set,
            )
        )
    return txs


def load_amex_transactions(
    df: pd.DataFrame, source_file: str, expenses_only: bool = True
) -> list[Transaction]:
    """AmEx-Konvention:
       - Betrag POSITIV  = Belastung (Kartenzahlung, braucht Beleg)
       - Betrag NEGATIV  = Gutschrift / Zahlungseingang (kein Beleg)

    Wir flippen das Vorzeichen, damit unsere interne Logik (Ausgabe < 0)
    konsistent bleibt mit Qonto.
    """
    txs: list[Transaction] = []
    for idx, row in df.iterrows():
        amount_raw = _parse_amex_amount(row["Betrag"])
        if amount_raw is None or amount_raw == 0:
            continue
        # Internal sign flip: positiv (Belastung) -> negativ (Ausgabe)
        amount = -amount_raw
        if expenses_only and amount > 0:
            # War im Original negativ → Gutschrift/Zahlung → skipt
            continue

        # Zahlungs-/Erstattungs-Buchungen filtern (selbst wenn pos. Betrag käme)
        desc = str(row["Beschreibung"])
        if re.search(
            r"zahlung|überweisung|payment received|gutschrift|erstattung",
            desc,
            re.IGNORECASE,
        ):
            continue

        raw_date = row["Datum"]
        dt = None
        for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%m/%d/%Y"):
            try:
                dt = datetime.strptime(str(raw_date).strip(), fmt)
                break
            except ValueError:
                continue
        if dt is None:
            logging.warning("AmEx-Zeile %s: Datum nicht parsebar: %r", idx, raw_date)
            continue

        counterparty = _clean_amex_merchant(desc)
        rule = vendor_rule_for(counterparty) or vendor_rule_for(desc)
        if rule is not None and not rule.get("needs_receipt", True):
            logging.info("Skip ohne Belegbedarf: %s (%s)", counterparty, dt.date())
            continue

        extra = ""
        if "Weitere Details" in df.columns and not pd.isna(row.get("Weitere Details")):
            extra = str(row["Weitere Details"])

        card_holder = ""
        if "Karteninhaber" in df.columns and not pd.isna(row.get("Karteninhaber")):
            card_holder = str(row["Karteninhaber"])

        # Referenz: kombiniere Original-Beschreibung + ggf. "Erscheint auf Ihrer
        # Abrechnung als" (sehr nützlich für die Suche im Postfach)
        ref_parts = [desc]
        if "Erscheint auf Ihrer Abrechnung als" in df.columns:
            v = row.get("Erscheint auf Ihrer Abrechnung als")
            if not pd.isna(v) and str(v).strip() and str(v).strip() != desc:
                ref_parts.append(str(v))
        reference = " | ".join(ref_parts)

        txs.append(
            Transaction(
                source="amex",
                source_file=source_file,
                row_idx=idx,
                date=dt,
                counterparty=counterparty,
                amount=amount,
                reference=reference,
                category="Kreditkarte (AmEx)",
                card_holder=card_holder,
                extra_details=extra,
                has_attachment_in_source=False,
            )
        )
    return txs


def load_transactions(
    path: Path, only_missing: bool = True, expenses_only: bool = True
) -> list[Transaction]:
    """Dispatcher: erkennt das Format und ruft den richtigen Loader auf."""
    df = _read_table(path)
    src = _detect_source(df)
    logging.info("Quelle %s erkannt als: %s (%d Zeilen)", path.name, src, len(df))
    if src == "qonto":
        return load_qonto_transactions(df, path.name, only_missing, expenses_only)
    if src == "amex":
        # AmEx hat keine "Anhang"-Spalte — only_missing ist irrelevant
        return load_amex_transactions(df, path.name, expenses_only)
    raise SystemExit(f"Loader für Quelle {src!r} fehlt.")


# Dateinamen-Präfixe, die wir bei Auto-Discovery nicht versehentlich
# als Quelldatei behandeln wollen (Ausgaben des Skripts selbst):
_DISCOVERY_SKIP_PREFIXES = ("status_report", "test_", "find_belege.log", "~$")
_DISCOVERY_EXTENSIONS = (".csv", ".tsv", ".xls", ".xlsx", ".xlsm")


def discover_source_files(folder: Path) -> list[Path]:
    """Scannt einen Ordner nach Quelldateien (Qonto- oder AmEx-Format).

    Geht jede .csv/.xls/.xlsx-Datei durch, versucht sie zu lesen und prüft,
    ob die Pflichtspalten von Qonto oder AmEx enthalten sind. Liefert eine
    Liste der validen Quelldateien zurück.
    """
    candidates: list[Path] = []
    if not folder.exists() or not folder.is_dir():
        return candidates
    for p in sorted(folder.iterdir()):
        if not p.is_file():
            continue
        if p.suffix.lower() not in _DISCOVERY_EXTENSIONS:
            continue
        if any(p.name.lower().startswith(pref) for pref in _DISCOVERY_SKIP_PREFIXES):
            continue
        try:
            df = _read_table(p)
        except SystemExit:
            logging.debug("Auto-Discovery skip (nicht lesbar): %s", p.name)
            continue
        except Exception as e:  # noqa: BLE001
            logging.debug("Auto-Discovery skip (Fehler %s): %s", e, p.name)
            continue
        cols = set(df.columns)
        if QONTO_REQUIRED_COLS.issubset(cols):
            candidates.append(p)
            logging.info("Auto-Discovery: %s erkannt als Qonto", p.name)
        elif AMEX_REQUIRED_COLS.issubset(cols):
            candidates.append(p)
            logging.info("Auto-Discovery: %s erkannt als AmEx", p.name)
        else:
            logging.debug(
                "Auto-Discovery skip (kein passendes Schema): %s", p.name
            )
    return candidates


# ---------------------------------------------------------------------------
# IMAP-Suche
# ---------------------------------------------------------------------------


def imap_connect(account: ImapAccount) -> imaplib.IMAP4:
    logging.info("Verbinde zu %s:%s als %s", account.server, account.port, account.username)
    if account.use_ssl:
        m = imaplib.IMAP4_SSL(account.server, account.port)
    else:
        m = imaplib.IMAP4(account.server, account.port)
    m.login(account.username, account.password)
    return m


# Standard-System-Ordner, die wir bei Auto-Folder-Discovery überspringen
_SYSTEM_FOLDERS_SKIP = (
    "trash", "papierkorb", "deleted", "gelöscht",
    "spam", "junk",
    "drafts", "entwürfe", "entwurf",
    "outbox", "sent", "gesendet",
)

# Folder-Namen, die häufig virtuell sind (Labels, Smart-Folder, etc.) und
# bei vielen IMAP-Servern nicht selektierbar:
_VIRTUAL_FOLDERS_SKIP = ("updates", "promotions", "social", "forums", "snoozed")


def _is_safe_folder_name(name: str) -> bool:
    """Heuristik: Folder, deren Namen verdächtig aussehen, sind oft kaputt.

    Verdächtig sind z.B. Folder mit Komma, Backslash oder Steuerzeichen
    (LavabitNG/foldertest1643016908,1029 ist ein bekanntes Beispiel).
    """
    if not name:
        return False
    if "," in name:
        return False
    if "\\" in name:
        return False
    if any(ord(c) < 0x20 for c in name):
        return False
    return True


def expand_folders(m: imaplib.IMAP4, requested: list[str]) -> list[str]:
    """Erweitert die Folder-Liste.

    Wenn '*' oder 'all' (case-insensitive) in der Liste ist, werden alle
    IMAP-Folder ausgelesen, System-/Virtual-Folder rausgefiltert und
    Folder mit unsicheren Namen (Komma, Steuerzeichen) übersprungen.
    """
    if not any(r.strip().lower() in ("*", "all") for r in requested):
        return requested
    status, data = m.list()
    if status != "OK" or not data:
        logging.warning("LIST hat keine Folder geliefert, Fallback auf INBOX")
        return ["INBOX"]
    folders: list[str] = []
    for line in data:
        if not line:
            continue
        s = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
        # IMAP LIST-Antwort: '(<flags>) "<separator>" "<name>"' oder ohne Quotes
        # Wir extrahieren den letzten gequoteten String, sonst das letzte Token
        match = re.search(r'"((?:[^"\\]|\\.)*)"\s*$', s)
        if match:
            name = match.group(1)
        else:
            name = s.rsplit(" ", 1)[-1].strip()
        if not name:
            continue
        low = name.lower()
        if any(skip in low for skip in _SYSTEM_FOLDERS_SKIP):
            logging.debug("Folder übersprungen (System): %s", name)
            continue
        if any(skip == low.split(".")[-1] for skip in _VIRTUAL_FOLDERS_SKIP):
            logging.debug("Folder übersprungen (vermutlich virtuell): %s", name)
            continue
        if not _is_safe_folder_name(name):
            logging.debug("Folder übersprungen (unsicherer Name): %s", name)
            continue
        if name not in folders:
            folders.append(name)
    if "INBOX" not in folders:
        folders.insert(0, "INBOX")
    logging.info("Folder-Wildcard: %d Ordner zu durchsuchen: %s", len(folders), folders)
    return folders


def _imap_folder_quote(folder: str) -> str:
    """IMAP-konforme Quotierung eines Folder-Namens.

    Notwendig bei Folder-Namen mit Leerzeichen, Kommas, Klammern oder anderen
    Sonderzeichen. Backslashes und Anführungszeichen werden escaped.
    """
    escaped = folder.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def imap_select_folder(m: imaplib.IMAP4, folder: str) -> bool:
    """Selektiert einen IMAP-Folder readonly. True bei Erfolg, False sonst."""
    try:
        status, _ = m.select(_imap_folder_quote(folder), readonly=True)
        return status == "OK"
    except Exception as e:  # noqa: BLE001
        logging.debug("SELECT %s gescheitert: %s", folder, e)
        return False


def imap_search_in_open_folder(
    m: imaplib.IMAP4, criteria: list[str]
) -> list[bytes]:
    """Führt SEARCH im aktuell selektierten Folder aus.

    Setzt voraus, dass vorher `imap_select_folder` erfolgreich war.
    Fängt non-ASCII- und Server-Fehler ab und liefert leere Liste.
    """
    try:
        status, data = m.uid("SEARCH", "CHARSET", "UTF-8", *criteria)
    except (imaplib.IMAP4.error, UnicodeEncodeError):
        try:
            status, data = m.uid("SEARCH", None, *criteria)
        except Exception as e:  # noqa: BLE001
            logging.debug("SEARCH-Fehler (ignoriert): %s — %s", e, criteria)
            return []
    except Exception as e:  # noqa: BLE001
        logging.debug("SEARCH-Fehler (ignoriert): %s — %s", e, criteria)
        return []
    if status != "OK" or not data or not data[0]:
        return []
    return data[0].split()


def date_window_imap(dt: datetime, before_days: int = 60, after_days: int = 30) -> list[str]:
    """IMAP-Datumsfenster um den Transaktionszeitpunkt.

    Default: -60 / +30 Tage. Großzügig genug für Subskriptions-Rechnungen,
    die manchmal Tage vor der Belastung ankommen, und für Erinnerungsmails,
    die Wochen nach der Belastung folgen.
    """
    since = (dt - timedelta(days=before_days)).strftime("%d-%b-%Y")
    before = (dt + timedelta(days=after_days)).strftime("%d-%b-%Y")
    return ["SINCE", since, "BEFORE", before]


def _q(value: str) -> str:
    """Quoted Wert für IMAP SEARCH.

    Werte mit Leerzeichen oder Sonderzeichen müssen in Anführungszeichen,
    sonst interpretiert der Server jedes Wort als neues SEARCH-Argument.
    Wir quoten zur Sicherheit immer.
    """
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_search_queries(tx: Transaction) -> list[list[str]]:
    """Liste von IMAP-Suchanfragen, in Reihenfolge der Spezifität.

    Verwirft Werte mit Non-ASCII-Zeichen — Python's imaplib bekommt sie nicht
    durch SEARCH (auch nicht mit CHARSET UTF-8). Lieber eine Query weniger als
    eine Exception, die alle folgenden Queries kostet.
    """
    queries: list[list[str]] = []
    window = date_window_imap(tx.date)

    rule = vendor_rule_for(tx.counterparty)
    from_hints = (rule or {}).get("from_hints", [])
    subject_hints = (rule or {}).get("subject_hints", [])

    def add(parts: list[str]) -> None:
        """Query nur aufnehmen, wenn alle Werte ASCII-tauglich sind."""
        # Werte stehen an Index 1, 3, 5, ... (jeweils nach Keyword)
        values = [parts[i] for i in range(len(parts)) if i % 2 == 1]
        if all(_is_ascii(v.strip('"')) for v in values):
            queries.append(parts)
        else:
            logging.debug("Query mit Non-ASCII verworfen: %s", parts)

    # 1) Rechnungsnummern aus Referenz: BODY/TEXT-Suche (gezielt)
    for inv in extract_invoice_numbers(tx.reference):
        add(window + ["TEXT", _q(inv)])

    # 2) FROM-Domain + Datum
    for f in from_hints:
        add(window + ["FROM", _q(f)])

    # 3) FROM-Domain + Subject-Hint
    for f in from_hints:
        for s in subject_hints:
            add(window + ["FROM", _q(f), "SUBJECT", _q(s)])

    # 4) Betrag als Volltext
    for amt in amount_search_strings(tx.amount):
        add(window + ["TEXT", _q(amt)])

    # 5) Gegenpartei-Name fallback
    name_words = [w for w in re.split(r"[\s&.,]+", tx.counterparty) if len(w) > 3]
    if name_words:
        add(window + ["FROM", _q(name_words[0].lower())])

    return queries


def fetch_message(m: imaplib.IMAP4, uid: bytes) -> email.message.Message | None:
    status, data = m.uid("FETCH", uid, "(RFC822)")
    if status != "OK" or not data or not data[0]:
        return None
    raw = data[0][1]
    if not isinstance(raw, (bytes, bytearray)):
        return None
    return email.message_from_bytes(raw)


def extract_pdf_payloads(
    msg: email.message.Message,
) -> list[tuple[str, bytes]]:
    """Liefert PDF-Anhänge einer Mail als (Dateiname, Bytes) — OHNE zu speichern.

    Permissiv: Erkennt PDFs unabhängig von Content-Disposition (manche Clients
    lassen das Feld weg oder setzen 'inline'). Validiert PDFs per Magic-Bytes
    (%PDF-...), damit kein Müll zurückgegeben wird.

    Der Aufrufer entscheidet später, ob/wo gespeichert wird (Kandidaten-Scoring).
    """
    parts: list[tuple[str, bytes]] = []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ctype = (part.get_content_type() or "").lower()
        filename_raw = part.get_filename()
        filename = decode_mime(filename_raw) if filename_raw else None
        is_pdf = ctype == "application/pdf" or (
            filename is not None and filename.lower().endswith(".pdf")
        )
        if not is_pdf and ctype == "application/octet-stream" and filename:
            is_pdf = filename.lower().endswith(".pdf")
        if not is_pdf:
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        head = payload.lstrip(b"\xef\xbb\xbf")[:8]
        if not head.startswith(b"%PDF"):
            logging.debug(
                "PDF-Teil verworfen (kein PDF-Header): ctype=%s, filename=%s",
                ctype,
                filename,
            )
            continue
        parts.append((filename or "anhang.pdf", payload))
    return parts


def save_pdf_payloads(
    payloads: list[tuple[str, bytes]], out_dir: Path, name_prefix: str
) -> list[Path]:
    """Schreibt PDF-Payloads auf die Disk. Vergibt eindeutige Namen
    mit `name_prefix` und durchnummeriert bei Kollisionen."""
    saved: list[Path] = []
    for filename, payload in payloads:
        safe = safe_filename(filename)
        target = out_dir / f"{name_prefix} - {safe}"
        i = 1
        while target.exists():
            stem = target.stem
            target = out_dir / f"{stem}_{i}.pdf"
            i += 1
        target.write_bytes(payload)
        saved.append(target)
    return saved


# ---------------------------------------------------------------------------
# PDF aus Links nachladen (für HTML-Mails ohne Anhang — Stripe, Canva, etc.)
# ---------------------------------------------------------------------------

# Schlüsselwörter im URL-Pfad, die auf eine Rechnung/Quittung deuten
_INVOICE_URL_HINTS = (
    "/invoice", "/invoices/", "/receipt", "/receipts/", "/billing/",
    "/rechnung", "/quittung", "/beleg",
    "invoice.stripe.com", "pay.stripe.com",  # Stripe-hostierte Rechnungen
    ".pdf",
)

# Schlüsselwörter im Anchor-Text einer Mail, die auf Rechnungs-Download deuten
_INVOICE_ANCHOR_HINTS = (
    "rechnung", "invoice", "receipt", "beleg", "quittung",
    "download", "pdf herunterladen", "rechnung anzeigen", "view invoice",
    "view receipt", "download receipt", "download invoice",
)

# Schlüsselwörter, die wir SICHER nicht klicken (Marketing, Unsubscribe, etc.)
_BAD_LINK_HINTS = (
    "unsubscribe", "abmelden", "preferences", "privacy",
    "tracking", "/track/", "/open/", "/click?", "utm_",
    "facebook.com", "twitter.com", "linkedin.com", "youtube.com",
)


def _looks_like_invoice_link(url: str, anchor_text: str) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    url_low = url.lower()
    anchor_low = anchor_text.lower()
    # Negativ-Filter zuerst
    for bad in _BAD_LINK_HINTS:
        if bad in url_low or bad in anchor_low:
            return False
    # Direkter PDF-Link
    if url_low.split("?", 1)[0].endswith(".pdf"):
        return True
    # URL-Pfad sieht nach Invoice aus
    for hint in _INVOICE_URL_HINTS:
        if hint in url_low:
            return True
    # Anchor-Text deutet auf Rechnung
    for hint in _INVOICE_ANCHOR_HINTS:
        if hint in anchor_low:
            return True
    return False


def find_pdf_links_in_message(msg: email.message.Message) -> list[tuple[str, str]]:
    """Findet potenzielle PDF-Download-Links in HTML- oder Text-Bodies.

    Liefert (url, anchor_text)-Tupel. Dedupliziert nach URL.
    """
    seen_urls: set[str] = set()
    candidates: list[tuple[str, str]] = []

    for part in msg.walk():
        ctype = (part.get_content_type() or "").lower()
        if ctype not in ("text/html", "text/plain"):
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except (LookupError, UnicodeDecodeError):
            text = payload.decode("utf-8", errors="replace")

        if ctype == "text/html":
            # <a href="...">anchor</a> — toleranter Regex (kein vollwertiger Parser nötig)
            pattern = re.compile(
                r'<a\s+[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                re.IGNORECASE | re.DOTALL,
            )
            for match in pattern.finditer(text):
                url = html_lib.unescape(match.group(1).strip())
                anchor_html = match.group(2)
                anchor_text = re.sub(r"<[^>]+>", "", anchor_html)
                anchor_text = html_lib.unescape(anchor_text).strip()
                if url in seen_urls:
                    continue
                if _looks_like_invoice_link(url, anchor_text):
                    seen_urls.add(url)
                    candidates.append((url, anchor_text))
        else:
            # Plain-Text: rohe URLs extrahieren
            for url in re.findall(r"https?://[^\s<>\"'\)\]]+", text):
                url = url.rstrip(".,;:")
                if url in seen_urls:
                    continue
                if _looks_like_invoice_link(url, ""):
                    seen_urls.add(url)
                    candidates.append((url, ""))
    return candidates


def download_pdf_from_url(url: str, timeout: float = 20.0) -> tuple[str, bytes] | None:
    """Lädt eine URL und liefert (filename, pdf_bytes), falls Antwort ein PDF ist.

    Folgt Redirects (Tracking-Wrapper). Setzt einen Browser-User-Agent, da
    manche Server Python's Default-UA blocken. Limitiert auf 20 MB.
    """
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "find_belege/1.0 (+invoice receipt downloader)"
                ),
                "Accept": "application/pdf,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            content_type = (resp.headers.get("Content-Type") or "").lower()
            disposition = resp.headers.get("Content-Disposition") or ""
            # Filename aus Disposition oder URL ableiten
            fn_match = re.search(
                r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', disposition
            )
            if fn_match:
                filename = urllib.parse.unquote(fn_match.group(1).strip())
            else:
                path = urllib.parse.urlparse(final_url).path
                filename = path.rsplit("/", 1)[-1] or "invoice.pdf"
            payload = resp.read(20 * 1024 * 1024)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
        logging.debug("Download fehlgeschlagen: %s — %s", url, e)
        return None
    except Exception as e:  # noqa: BLE001
        logging.debug("Unerwarteter Download-Fehler: %s — %s", url, e)
        return None

    head = payload.lstrip(b"\xef\xbb\xbf")[:8]
    if not head.startswith(b"%PDF"):
        logging.debug(
            "URL liefert kein PDF (ctype=%s): %s", content_type, url
        )
        return None
    if not filename.lower().endswith(".pdf"):
        filename = filename + ".pdf"
    return (filename, payload)


def _parse_email_date(date_hdr: str) -> datetime | None:
    if not date_hdr:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(date_hdr)
        # auf naive UTC normalisieren, damit Vergleiche funktionieren
        if dt.tzinfo is not None:
            dt = dt.astimezone(tz=None).replace(tzinfo=None)
        return dt
    except (TypeError, ValueError):
        return None


def _score_candidate(cand: dict, tx: Transaction, inv_nums: list[str]) -> float:
    """Plausibilitätsscore eines Mail-Kandidaten für eine bestimmte Tx.

    Höher = besser. Kombiniert harte und weiche Signale:
      +10000 pro Rechnungsnummer aus AmEx-Ref, die im PDF-Dateinamen vorkommt
      +5000  pro Rechnungsnummer im Mail-Subject
      +500   wenn Betrag der Tx im Subject vorkommt
      -days  Datums-Distanz zur Tx (kleiner ist besser, wird abgezogen)
    """
    score = 0.0
    subject_low = (cand.get("subject") or "").lower()
    inv_nums_low = [n.lower() for n in inv_nums]

    for fn, _ in cand.get("pdf_parts", []):
        fn_low = fn.lower()
        for n in inv_nums_low:
            if n in fn_low:
                score += 10000
    for n in inv_nums_low:
        if n in subject_low:
            score += 5000

    # Betrag im Subject (deutsch + englisch)
    for amt_str in amount_search_strings(tx.amount):
        if amt_str.lower() in subject_low:
            score += 500
            break

    # Datums-Nähe
    msg_date = cand.get("msg_date")
    if msg_date is not None:
        tx_date_naive = tx.date.replace(tzinfo=None) if tx.date.tzinfo else tx.date
        diff_days = abs((msg_date - tx_date_naive).days)
        score -= diff_days

    return score


def search_inbox_for_transaction(
    m: imaplib.IMAP4,
    account: ImapAccount,
    tx: Transaction,
    out_dir: Path,
    broken_folders: set[str],
    follow_links: bool = True,
) -> None:
    """Sucht in allen Foldern eines Accounts nach Belegen für eine Tx.

    Strategie:
      1. ALLE matchenden Mails einsammeln (PDF-Bytes im Speicher behalten,
         nicht direkt schreiben)
      2. Kandidaten nach Plausibilität scoren (Rechnungsnummer-Match,
         Datums-Nähe)
      3. NUR den besten Kandidaten auf die Disk schreiben

    Damit vermeiden wir, dass mehrere Rechnungen desselben Anbieters im
    Datumsfenster (z.B. drei AccountOne-Rechnungen in 60 Tagen) alle
    derselben Tx zugeordnet werden.

    Robust: einzelne kaputte Queries oder Folder werden geschluckt.
    """
    queries = build_search_queries(tx)
    seen_uids: set[tuple[str, bytes]] = set()
    inv_nums = extract_invoice_numbers(tx.reference)

    candidates_with_pdf: list[dict] = []
    mails_without_pdf: list[dict] = []

    for folder in account.folders:
        if folder in broken_folders:
            continue
        if not imap_select_folder(m, folder):
            logging.warning("Ordner %s nicht öffenbar — überspringe für alle Tx", folder)
            broken_folders.add(folder)
            continue
        for q in queries:
            try:
                uids = imap_search_in_open_folder(m, q)
            except Exception as e:  # noqa: BLE001
                logging.debug("SEARCH-Fehler in %s, skip: %s — %s", folder, e, q)
                continue
            if uids:
                logging.debug(
                    "  Query in %s/%s lieferte %d UIDs: %s",
                    account.label,
                    folder,
                    len(uids),
                    " ".join(q),
                )
            for uid in uids:
                key = (folder, uid)
                if key in seen_uids:
                    continue
                seen_uids.add(key)
                try:
                    msg = fetch_message(m, uid)
                except Exception as e:  # noqa: BLE001
                    logging.debug("FETCH-Fehler: %s (uid %s)", e, uid)
                    continue
                if msg is None:
                    continue
                subject = decode_mime(msg.get("Subject"))
                sender = decode_mime(msg.get("From"))
                date_hdr = msg.get("Date") or ""
                msg_date = _parse_email_date(date_hdr)

                try:
                    pdf_parts = extract_pdf_payloads(msg)
                except Exception as e:  # noqa: BLE001
                    logging.debug("PDF-Extract-Fehler: %s", e)
                    pdf_parts = []

                # Wenn kein Anhang gefunden: versuche, einen PDF-Link aus dem
                # HTML-Body herunterzuladen (Stripe-Receipts, Canva-Invoices, ...)
                link_source: str | None = None
                if not pdf_parts and follow_links:
                    links = find_pdf_links_in_message(msg)
                    for url, anchor in links[:5]:  # max 5 Links probieren
                        logging.debug(
                            "  Probiere PDF-Link: %s (%s)", url[:100], anchor[:40]
                        )
                        result = download_pdf_from_url(url)
                        if result is not None:
                            pdf_parts = [result]
                            link_source = url
                            logging.info(
                                "  PDF aus Link geholt für %s [%s/%s]: %s → %s",
                                tx.counterparty,
                                account.label,
                                folder,
                                subject[:50],
                                result[0],
                            )
                            break

                cand = {
                    "account": account.label,
                    "folder": folder,
                    "uid": uid.decode(errors="replace"),
                    "subject": subject,
                    "from": sender,
                    "date": date_hdr,
                    "msg_date": msg_date,
                    "query": " ".join(q),
                    "pdf_parts": pdf_parts,
                    "link_source": link_source,
                }
                if pdf_parts:
                    candidates_with_pdf.append(cand)
                else:
                    mails_without_pdf.append(cand)

    # --- Bewertung & Auswahl ---
    name_prefix = safe_filename(
        f"{tx.date.strftime('%Y-%m-%d')} - {tx.counterparty} - EUR {abs(tx.amount):.2f}".replace(
            ".", "_"
        )
    )

    if candidates_with_pdf:
        scored = sorted(
            ((c, _score_candidate(c, tx, inv_nums)) for c in candidates_with_pdf),
            key=lambda x: x[1],
            reverse=True,
        )
        best, best_score = scored[0]
        saved = save_pdf_payloads(best["pdf_parts"], out_dir, name_prefix)
        tx.saved_files.extend(str(p) for p in saved)
        tx.hits.append(
            {
                "account": best["account"],
                "folder": best["folder"],
                "uid": best["uid"],
                "subject": best["subject"],
                "from": best["from"],
                "date": best["date"],
                "files": [p.name for p in saved],
                "query": best["query"],
                "has_pdf": True,
                "link_source": best.get("link_source"),
            }
        )
        source_marker = "Link" if best.get("link_source") else "Anhang"
        logging.info(
            "  Treffer (PDF via %s) für %s [%s/%s]: %s (%s) — Score %.0f → %d Datei(en)",
            source_marker,
            tx.counterparty,
            best["account"],
            best["folder"],
            best["subject"][:60],
            best["from"][:60],
            best_score,
            len(saved),
        )
        # Verworfene Kandidaten loggen (debug-Detail nur in -v)
        for c, sc in scored[1:]:
            logging.debug(
                "    Verworfen (schwächer): %s | Score %.0f | %s",
                c["subject"][:60],
                sc,
                ", ".join(fn for fn, _ in c["pdf_parts"]),
            )
    elif mails_without_pdf:
        # Keine PDFs gefunden, aber mind. 1 passende Mail → "Mail ohne PDF"
        best = min(
            mails_without_pdf,
            key=lambda c: abs(
                ((c["msg_date"] or tx.date) - tx.date.replace(tzinfo=None)).days
            )
            if c["msg_date"] is not None
            else 9999,
        )
        tx.hits.append(
            {
                "account": best["account"],
                "folder": best["folder"],
                "uid": best["uid"],
                "subject": best["subject"],
                "from": best["from"],
                "date": best["date"],
                "files": [],
                "query": best["query"],
                "has_pdf": False,
            }
        )
        logging.info(
            "  Treffer (ohne PDF) für %s [%s/%s]: %s (%s)",
            tx.counterparty,
            best["account"],
            best["folder"],
            best["subject"][:60],
            best["from"][:60],
        )


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def write_report(txs: list[Transaction], path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Belege-Status"
    headers = [
        "Quelle",
        "Datei",
        "Datum",
        "Gegenpartei",
        "Betrag (EUR)",
        "Karteninhaber",
        "Kategorie",
        "Referenz",
        "Status",
        "PDF-Quelle",
        "Gespeicherte Datei(en)",
        "Mail-Subject",
        "Absender",
        "Mail-Datum",
        "Postfach",
    ]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="305496")
        c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 22

    green = PatternFill("solid", start_color="C6EFCE")
    red = PatternFill("solid", start_color="FFC7CE")
    yellow = PatternFill("solid", start_color="FFEB9C")
    orange = PatternFill("solid", start_color="FFD699")

    # Sortierung: nach Datum absteigend, dann Quelle
    def _sortkey(t: Transaction):
        return (t.date, t.source)

    for tx in sorted(txs, key=_sortkey, reverse=True):
        if tx.saved_files:
            status = "GEFUNDEN"
        elif tx.hits:
            status = "MAIL OHNE PDF"
        elif tx.source == "qonto" and tx.has_attachment_in_source:
            status = "BEREITS IN QONTO"
        else:
            status = "FEHLT"

        first_hit = tx.hits[0] if tx.hits else {}
        if first_hit.get("has_pdf"):
            pdf_source = "Link" if first_hit.get("link_source") else "Anhang"
        else:
            pdf_source = ""
        row = [
            tx.source.upper(),
            tx.source_file,
            tx.date.strftime("%Y-%m-%d"),
            tx.counterparty,
            round(tx.amount, 2),
            tx.card_holder,
            tx.category,
            tx.reference[:160],
            status,
            pdf_source,
            ", ".join(Path(f).name for f in tx.saved_files),
            first_hit.get("subject", ""),
            first_hit.get("from", ""),
            first_hit.get("date", ""),
            first_hit.get("account", ""),
        ]
        ws.append(row)
        if status == "GEFUNDEN":
            fill = green
        elif status == "MAIL OHNE PDF":
            fill = orange
        elif status == "BEREITS IN QONTO":
            fill = yellow
        else:
            fill = red
        ws.cell(row=ws.max_row, column=9).fill = fill

    # Spaltenbreiten
    widths = [8, 24, 12, 35, 14, 18, 22, 40, 18, 11, 50, 50, 35, 22, 18]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w

    ws.freeze_panes = "A2"

    # Summary-Sheet
    summary = wb.create_sheet("Zusammenfassung")
    summary.append(["Quelle", "Gesamt", "Gefunden", "Bereits in Qonto", "Fehlt"])
    for c in summary[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="305496")

    by_source: dict[str, dict[str, int]] = {}
    for tx in txs:
        s = tx.source
        by_source.setdefault(s, {"total": 0, "found": 0, "in_qonto": 0, "missing": 0})
        by_source[s]["total"] += 1
        if tx.saved_files:
            by_source[s]["found"] += 1
        elif tx.has_attachment_in_source:
            by_source[s]["in_qonto"] += 1
        else:
            by_source[s]["missing"] += 1

    for src_name, d in by_source.items():
        summary.append(
            [src_name.upper(), d["total"], d["found"], d["in_qonto"], d["missing"]]
        )
    summary.append(
        [
            "Gesamt",
            sum(d["total"] for d in by_source.values()),
            sum(d["found"] for d in by_source.values()),
            sum(d["in_qonto"] for d in by_source.values()),
            sum(d["missing"] for d in by_source.values()),
        ]
    )
    for c in summary[summary.max_row]:
        c.font = Font(bold=True)
    for col_letter, w in zip("ABCDE", [10, 10, 12, 18, 10]):
        summary.column_dimensions[col_letter].width = w

    wb.save(path)


# ---------------------------------------------------------------------------
# Konfiguration
# ---------------------------------------------------------------------------


def load_accounts(config_path: Path) -> list[ImapAccount]:
    cfg = configparser.ConfigParser()
    cfg.read(config_path, encoding="utf-8")
    accounts: list[ImapAccount] = []
    for section in cfg.sections():
        if not section.lower().startswith("account"):
            continue
        s = cfg[section]
        password = s.get("password", "").strip()
        if password.startswith("env:"):
            password = os.environ.get(password[4:], "")
        if not password:
            password = getpass.getpass(
                f"IMAP-Passwort für {s.get('username')} (Postfach {section}): "
            )
        folders_raw = s.get("folders", "INBOX")
        folders = [f.strip() for f in folders_raw.split(",") if f.strip()]
        accounts.append(
            ImapAccount(
                label=s.get("label", section),
                server=s["server"],
                port=int(s.get("port", "993")),
                username=s["username"],
                password=password,
                folders=folders,
                use_ssl=s.getboolean("ssl", fallback=True),
            )
        )
    if not accounts:
        raise SystemExit("Keine [account_*]-Sektionen in der Config gefunden.")
    return accounts


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "--source",
        "--excel",  # Backward-compat: alter Name funktioniert weiterhin
        dest="sources",
        type=Path,
        nargs="*",
        default=None,
        help="Eine oder mehrere Quelldateien (.xls/.xlsx/.csv). "
        "Format (Qonto oder AmEx) wird automatisch erkannt. "
        "WENN NICHT ANGEGEBEN: Skript scannt den aktuellen Ordner "
        "automatisch nach passenden Dateien. "
        "Beispiel: --source qonto.csv amex_q1.csv amex_q2.csv",
    )
    ap.add_argument(
        "--scan-dir",
        type=Path,
        default=Path.cwd(),
        help="Ordner für Auto-Discovery (Default: aktuelles Verzeichnis). "
        "Wird nur ausgewertet, wenn --source nicht gesetzt ist.",
    )
    ap.add_argument(
        "--config",
        type=Path,
        default=Path("imap_config.ini"),
        help="IMAP-Config (Default: imap_config.ini)",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Zielordner für PDFs. Default: runs/<Zeitstempel>/belege/",
    )
    ap.add_argument(
        "--runs-dir",
        type=Path,
        default=Path("./runs"),
        help="Übergeordneter Ordner, in dem pro Lauf ein eigener Unterordner "
        "angelegt wird (Default: ./runs).",
    )
    ap.add_argument(
        "--all", action="store_true", help="Auch Transaktionen mit bereits vorhandenem Anhang prüfen"
    )
    ap.add_argument(
        "--include-income",
        action="store_true",
        help="Auch Einnahmen (positive Beträge) durchsuchen",
    )
    ap.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Status-Report. Default: runs/<Zeitstempel>/status_report_<Zeitstempel>.xlsx",
    )
    ap.add_argument(
        "--log",
        type=Path,
        default=None,
        help="Log-Datei. Default: runs/<Zeitstempel>/find_belege_<Zeitstempel>.log",
    )
    ap.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Detail-Logging (DEBUG): zeigt pro IMAP-Query, wie viele "
        "UIDs zurückkamen — nützlich, wenn Treffer fehlen.",
    )
    ap.add_argument(
        "--no-link-follow",
        action="store_true",
        help="HTTP-Download von Invoice-Links in HTML-Mails deaktivieren. "
        "Standardmäßig versucht das Skript, PDF-Download-Links aus Mails "
        "ohne Anhang (Stripe, Canva, etc.) automatisch nachzuladen.",
    )
    args = ap.parse_args()

    # Zeitstempel pro Lauf — taucht in Ordner- und Dateinamen auf
    run_ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_dir = args.runs_dir / run_ts
    run_dir.mkdir(parents=True, exist_ok=True)

    # Defaults füllen, sofern nicht explizit überschrieben
    if args.out is None:
        args.out = run_dir / "belege"
    if args.log is None:
        args.log = run_dir / f"invozipper_{run_ts}.log"
    if args.report is None:
        args.report = run_dir / f"status_report_{run_ts}.xlsx"

    # Sicherstellen, dass Eltern-Verzeichnisse existieren (auch bei expliziten Pfaden)
    args.out.mkdir(parents=True, exist_ok=True)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(args.log, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    logging.info("Run-Ordner:       %s", run_dir)
    logging.info("  Belege:         %s", args.out)
    logging.info("  Log:            %s", args.log)
    logging.info("  Status-Report:  %s", args.report)

    # Quelldateien: explizit übergeben ODER per Auto-Discovery im Ordner
    if not args.sources:
        logging.info("Keine --source angegeben — scanne Ordner: %s", args.scan_dir)
        args.sources = discover_source_files(args.scan_dir)
        if not args.sources:
            raise SystemExit(
                f"Keine passenden Quelldateien in {args.scan_dir} gefunden.\n"
                "Lege eine Qonto- oder AmEx-Export-CSV/XLSX in den Ordner oder "
                "gib sie explizit mit --source an."
            )
        logging.info(
            "Auto-Discovery: %d Datei(en) gefunden:", len(args.sources)
        )
        for p in args.sources:
            logging.info("    %s", p.name)
    else:
        for p in args.sources:
            if not p.exists():
                raise SystemExit(f"Quelldatei nicht gefunden: {p}")

    if not args.config.exists():
        raise SystemExit(
            f"Config nicht gefunden: {args.config}.\n"
            "Bitte imap_config.example.ini kopieren und ausfüllen."
        )

    txs: list[Transaction] = []
    for p in args.sources:
        loaded = load_transactions(
            p, only_missing=not args.all, expenses_only=not args.include_income
        )
        logging.info("  %s: %d Transaktionen", p.name, len(loaded))
        txs.extend(loaded)
    logging.info("Zu prüfende Transaktionen gesamt: %d", len(txs))
    if not txs:
        logging.info("Nichts zu tun.")
        return 0

    accounts = load_accounts(args.config)
    for acc in accounts:
        try:
            m = imap_connect(acc)
        except Exception as e:
            logging.error("Login fehlgeschlagen für %s: %s", acc.username, e)
            continue
        # Folder-Wildcard auflösen, falls in der Config aktiv
        try:
            acc.folders = expand_folders(m, acc.folders)
        except Exception as e:
            logging.warning("Folder-Erweiterung fehlgeschlagen: %s — nutze %s", e, acc.folders)
        broken_folders: set[str] = set()
        try:
            for tx in txs:
                if len(tx.saved_files) >= 1:
                    # bereits in vorherigem Postfach gefunden — überspringen
                    continue
                logging.info(
                    "Suche [%s] %s | %s | %.2f EUR",
                    acc.label,
                    tx.date.strftime("%Y-%m-%d"),
                    tx.counterparty,
                    tx.amount,
                )
                try:
                    search_inbox_for_transaction(
                        m,
                        acc,
                        tx,
                        args.out,
                        broken_folders,
                        follow_links=not args.no_link_follow,
                    )
                except Exception as e:
                    logging.exception("Fehler bei %s: %s", tx.counterparty, e)
        finally:
            try:
                m.logout()
            except Exception:
                pass

    write_report(txs, args.report)

    found = sum(1 for t in txs if t.saved_files)
    logging.info("Fertig: %d/%d Belege gefunden. Report: %s", found, len(txs), args.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
