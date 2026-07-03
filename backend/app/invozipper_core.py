"""
InvoZipper Core — extracted library functions.
All IMAP search, PDF extraction, and report-writing logic lives here.
The runner (runner.py) orchestrates these functions.
"""
from __future__ import annotations

import email
import email.utils
import html as html_lib
import imaplib
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.header import decode_header
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class Transaction:
    source: str
    source_file: str
    row_idx: int
    date: datetime
    counterparty: str
    amount: float
    reference: str
    category: str
    card_holder: str = ""
    extra_details: str = ""
    has_attachment_in_source: bool = False
    hits: list[dict] = field(default_factory=list)
    saved_files: list[str] = field(default_factory=list)


@dataclass
class ImapAccount:
    label: str
    server: str
    port: int
    username: str
    password: str
    folders: list[str]
    use_ssl: bool = True


# ---------------------------------------------------------------------------
# Vendor heuristics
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
# Helpers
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
    if not reference or pd.isna(reference):
        return []
    tokens = []
    for pat in (
        r"RE-?\d{4,}",
        r"RG\s*\d{6,}",
        r"Rechnungs?nummer:?\s*([A-Z0-9\-]+)",
        r"Kundenkonto\s*\d{4,}",
        r"Kundennummer:?\s*\d{4,}",
        r"\b\d{8,}\b",
    ):
        for m in re.finditer(pat, str(reference)):
            tokens.append(m.group(0) if m.lastindex is None else m.group(1))
    seen, out = set(), []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def amount_search_strings(amount: float) -> list[str]:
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
# Table reading
# ---------------------------------------------------------------------------

def _read_table(path: Path) -> pd.DataFrame:
    ext = path.suffix.lower()
    if ext in (".xls", ".xlsx", ".xlsm"):
        return pd.read_excel(path)
    if ext in (".csv", ".tsv", ".txt"):
        last_err = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                head = path.read_text(encoding=enc, errors="strict").splitlines()[:3]
            except UnicodeDecodeError as e:
                last_err = e
                continue
            if not head:
                continue
            first = head[0]
            sep = max([";", ",", "\t"], key=lambda s: first.count(s))
            decimal = "," if sep == ";" else "."
            try:
                df = pd.read_csv(path, encoding=enc, sep=sep, decimal=decimal)
            except Exception as e:
                last_err = e
                continue
            cols = set(df.columns)
            is_qonto = "Name der Gegenpartei" in cols or "Datum des Vorgangs (lokal)" in cols
            is_amex = AMEX_REQUIRED_COLS.issubset(cols)
            if is_qonto or is_amex:
                return df
        raise ValueError(f"CSV {path} konnte nicht gelesen werden: {last_err}")
    raise ValueError(f"Unbekanntes Format: {ext}")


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
    raise ValueError(
        f"Unbekanntes Format. Gefundene Spalten: {list(cols)}"
    )


def _parse_amex_amount(value) -> float | None:
    """Robust für deutsches ('42,93', '1.234,56') und englisches Zahlenformat
    ('42.98', '1,234.56', '1.0'): das letzte Trennzeichen ist das Dezimal-,
    das andere das Tausendertrennzeichen. Frühere Annahme ('.'=Tausender) hat
    Punkt-Dezimalwerte zerstört ('58.31' -> 5831, '1.0' -> 10)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace("€", "").replace(" ", "").replace(" ", "")
    if not s:
        return None
    neg = s.startswith("-")
    s = s.lstrip("+-")
    last_dot, last_comma = s.rfind("."), s.rfind(",")
    if last_dot == -1 and last_comma == -1:
        num = s
    elif last_comma > last_dot:
        num = s.replace(".", "").replace(",", ".")
    else:
        num = s.replace(",", "")
    try:
        val = float(num)
    except ValueError:
        return None
    return -val if neg else val


def _clean_amex_merchant(description: str) -> str:
    s = re.split(r"\s{2,}", description.strip())[0]
    s = s.split("*")[0].strip()
    return s if s else description.strip()


def load_qonto_transactions(
    df: pd.DataFrame, source_file: str, only_missing: bool = True, expenses_only: bool = True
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
            continue
        txs.append(Transaction(
            source="qonto", source_file=source_file, row_idx=idx, date=dt,
            counterparty=counterparty, amount=float(amount),
            reference=str(row.get("Referenz", "")) if not pd.isna(row.get("Referenz", float("nan"))) else "",
            category=str(row.get("Cashflow-Kategorie", "")) if not pd.isna(row.get("Cashflow-Kategorie", float("nan"))) else "",
            has_attachment_in_source=anhang_set,
        ))
    return txs


def load_amex_transactions(
    df: pd.DataFrame, source_file: str, expenses_only: bool = True
) -> list[Transaction]:
    txs: list[Transaction] = []
    for idx, row in df.iterrows():
        amount_raw = _parse_amex_amount(row["Betrag"])
        if amount_raw is None or amount_raw == 0:
            continue
        amount = -amount_raw
        if expenses_only and amount > 0:
            continue
        desc = str(row["Beschreibung"])
        if re.search(r"zahlung|überweisung|payment received|gutschrift|erstattung", desc, re.IGNORECASE):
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
            continue
        counterparty = _clean_amex_merchant(desc)
        rule = vendor_rule_for(counterparty) or vendor_rule_for(desc)
        if rule is not None and not rule.get("needs_receipt", True):
            continue
        extra = ""
        if "Weitere Details" in df.columns and not pd.isna(row.get("Weitere Details")):
            extra = str(row["Weitere Details"])
        card_holder = ""
        if "Karteninhaber" in df.columns and not pd.isna(row.get("Karteninhaber")):
            card_holder = str(row["Karteninhaber"])
        ref_parts = [desc]
        if "Erscheint auf Ihrer Abrechnung als" in df.columns:
            v = row.get("Erscheint auf Ihrer Abrechnung als")
            if not pd.isna(v) and str(v).strip() and str(v).strip() != desc:
                ref_parts.append(str(v))
        txs.append(Transaction(
            source="amex", source_file=source_file, row_idx=idx, date=dt,
            counterparty=counterparty, amount=amount,
            reference=" | ".join(ref_parts),
            category="Kreditkarte (AmEx)", card_holder=card_holder,
            extra_details=extra, has_attachment_in_source=False,
        ))
    return txs


def load_transactions(path: Path, only_missing: bool = True, expenses_only: bool = True) -> list[Transaction]:
    df = _read_table(path)
    src = _detect_source(df)
    if src == "qonto":
        return load_qonto_transactions(df, path.name, only_missing, expenses_only)
    return load_amex_transactions(df, path.name, expenses_only)


# ---------------------------------------------------------------------------
# IMAP
# ---------------------------------------------------------------------------

_SYSTEM_FOLDERS_SKIP = ("trash", "papierkorb", "deleted", "gelöscht", "spam", "junk", "drafts", "entwürfe", "entwurf", "outbox", "sent", "gesendet")
_VIRTUAL_FOLDERS_SKIP = ("updates", "promotions", "social", "forums", "snoozed")


def _is_safe_folder_name(name: str) -> bool:
    if not name:
        return False
    if "," in name or "\\" in name:
        return False
    if any(ord(c) < 0x20 for c in name):
        return False
    return True


def imap_connect(account: ImapAccount) -> imaplib.IMAP4:
    if account.use_ssl:
        m = imaplib.IMAP4_SSL(account.server, account.port)
    else:
        m = imaplib.IMAP4(account.server, account.port)
    m.login(account.username, account.password)
    return m


def expand_folders(m: imaplib.IMAP4, requested: list[str]) -> list[str]:
    if not any(r.strip().lower() in ("*", "all") for r in requested):
        return requested
    status, data = m.list()
    if status != "OK" or not data:
        return ["INBOX"]
    folders: list[str] = []
    for line in data:
        if not line:
            continue
        s = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
        match = re.search(r'"((?:[^"\\]|\\.)*)"\s*$', s)
        name = match.group(1) if match else s.rsplit(" ", 1)[-1].strip()
        if not name:
            continue
        low = name.lower()
        if any(skip in low for skip in _SYSTEM_FOLDERS_SKIP):
            continue
        if any(skip == low.split(".")[-1] for skip in _VIRTUAL_FOLDERS_SKIP):
            continue
        if not _is_safe_folder_name(name):
            continue
        if name not in folders:
            folders.append(name)
    if "INBOX" not in folders:
        folders.insert(0, "INBOX")
    return folders


def _imap_folder_quote(folder: str) -> str:
    escaped = folder.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def imap_select_folder(m: imaplib.IMAP4, folder: str) -> bool:
    try:
        status, _ = m.select(_imap_folder_quote(folder), readonly=True)
        return status == "OK"
    except Exception:
        return False


def imap_search_in_open_folder(m: imaplib.IMAP4, criteria: list[str]) -> list[bytes]:
    try:
        status, data = m.uid("SEARCH", "CHARSET", "UTF-8", *criteria)
    except (imaplib.IMAP4.error, UnicodeEncodeError):
        try:
            status, data = m.uid("SEARCH", None, *criteria)
        except Exception:
            return []
    except Exception:
        return []
    if status != "OK" or not data or not data[0]:
        return []
    return data[0].split()


def date_window_imap(dt: datetime, before_days: int = 60, after_days: int = 30) -> list[str]:
    since = (dt - timedelta(days=before_days)).strftime("%d-%b-%Y")
    before = (dt + timedelta(days=after_days)).strftime("%d-%b-%Y")
    return ["SINCE", since, "BEFORE", before]


def _q(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_search_queries(tx: Transaction) -> list[list[str]]:
    queries: list[list[str]] = []
    window = date_window_imap(tx.date)
    rule = vendor_rule_for(tx.counterparty)
    from_hints = (rule or {}).get("from_hints", [])
    subject_hints = (rule or {}).get("subject_hints", [])

    def add(parts):
        values = [parts[i] for i in range(len(parts)) if i % 2 == 1]
        if all(_is_ascii(v.strip('"')) for v in values):
            queries.append(parts)

    for inv in extract_invoice_numbers(tx.reference):
        add(window + ["TEXT", _q(inv)])
    for f in from_hints:
        add(window + ["FROM", _q(f)])
    for f in from_hints:
        for s in subject_hints:
            add(window + ["FROM", _q(f), "SUBJECT", _q(s)])
    for amt in amount_search_strings(tx.amount):
        add(window + ["TEXT", _q(amt)])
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


def extract_pdf_payloads(msg: email.message.Message) -> list[tuple[str, bytes]]:
    parts: list[tuple[str, bytes]] = []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ctype = (part.get_content_type() or "").lower()
        filename_raw = part.get_filename()
        filename = decode_mime(filename_raw) if filename_raw else None
        is_pdf = ctype == "application/pdf" or (filename is not None and filename.lower().endswith(".pdf"))
        if not is_pdf and ctype == "application/octet-stream" and filename:
            is_pdf = filename.lower().endswith(".pdf")
        if not is_pdf:
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        head = payload.lstrip(b"\xef\xbb\xbf")[:8]
        if not head.startswith(b"%PDF"):
            continue
        parts.append((filename or "anhang.pdf", payload))
    return parts


_INVOICE_URL_HINTS = (
    "/invoice", "/invoices/", "/receipt", "/receipts/", "/billing/",
    "/rechnung", "/quittung", "/beleg",
    "invoice.stripe.com", "pay.stripe.com", ".pdf",
)
_INVOICE_ANCHOR_HINTS = (
    "rechnung", "invoice", "receipt", "beleg", "quittung",
    "download", "pdf herunterladen", "rechnung anzeigen", "view invoice",
    "view receipt", "download receipt", "download invoice",
)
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
    for bad in _BAD_LINK_HINTS:
        if bad in url_low or bad in anchor_low:
            return False
    if url_low.split("?", 1)[0].endswith(".pdf"):
        return True
    for hint in _INVOICE_URL_HINTS:
        if hint in url_low:
            return True
    for hint in _INVOICE_ANCHOR_HINTS:
        if hint in anchor_low:
            return True
    return False


def find_pdf_links_in_message(msg: email.message.Message) -> list[tuple[str, str]]:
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
            pattern = re.compile(r'<a\s+[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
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
            for url in re.findall(r"https?://[^\s<>\"'\)\]]+", text):
                url = url.rstrip(".,;:")
                if url in seen_urls:
                    continue
                if _looks_like_invoice_link(url, ""):
                    seen_urls.add(url)
                    candidates.append((url, ""))
    return candidates


def download_pdf_from_url(url: str, timeout: float = 20.0) -> tuple[str, bytes] | None:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 find_belege/1.0", "Accept": "application/pdf,*/*;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            disposition = resp.headers.get("Content-Disposition") or ""
            fn_match = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', disposition)
            if fn_match:
                filename = urllib.parse.unquote(fn_match.group(1).strip())
            else:
                path = urllib.parse.urlparse(final_url).path
                filename = path.rsplit("/", 1)[-1] or "invoice.pdf"
            payload = resp.read(20 * 1024 * 1024)
    except Exception:
        return None
    head = payload.lstrip(b"\xef\xbb\xbf")[:8]
    if not head.startswith(b"%PDF"):
        return None
    if not filename.lower().endswith(".pdf"):
        filename = filename + ".pdf"
    return (filename, payload)


def _parse_email_date(date_hdr: str) -> datetime | None:
    if not date_hdr:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(date_hdr)
        if dt.tzinfo is not None:
            dt = dt.astimezone(tz=None).replace(tzinfo=None)
        return dt
    except (TypeError, ValueError):
        return None


def _score_candidate(cand: dict, tx: Transaction, inv_nums: list[str]) -> float:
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
    for amt_str in amount_search_strings(tx.amount):
        if amt_str.lower() in subject_low:
            score += 500
            break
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
    queries = build_search_queries(tx)
    seen_uids: set[tuple[str, bytes]] = set()
    inv_nums = extract_invoice_numbers(tx.reference)
    candidates_with_pdf: list[dict] = []
    mails_without_pdf: list[dict] = []

    for folder in account.folders:
        if folder in broken_folders:
            continue
        if not imap_select_folder(m, folder):
            broken_folders.add(folder)
            continue
        for q in queries:
            try:
                uids = imap_search_in_open_folder(m, q)
            except Exception:
                continue
            for uid in uids:
                key = (folder, uid)
                if key in seen_uids:
                    continue
                seen_uids.add(key)
                try:
                    msg = fetch_message(m, uid)
                except Exception:
                    continue
                if msg is None:
                    continue
                subject = decode_mime(msg.get("Subject"))
                sender = decode_mime(msg.get("From"))
                date_hdr = msg.get("Date") or ""
                msg_date = _parse_email_date(date_hdr)
                try:
                    pdf_parts = extract_pdf_payloads(msg)
                except Exception:
                    pdf_parts = []
                link_source = None
                if not pdf_parts and follow_links:
                    links = find_pdf_links_in_message(msg)
                    for url, anchor in links[:5]:
                        result = download_pdf_from_url(url)
                        if result is not None:
                            pdf_parts = [result]
                            link_source = url
                            break
                cand = {
                    "account": account.label, "folder": folder,
                    "uid": uid.decode(errors="replace"),
                    "subject": subject, "from": sender,
                    "date": date_hdr, "msg_date": msg_date,
                    "query": " ".join(q), "pdf_parts": pdf_parts,
                    "link_source": link_source,
                }
                if pdf_parts:
                    candidates_with_pdf.append(cand)
                else:
                    mails_without_pdf.append(cand)

    name_prefix = safe_filename(
        f"{tx.date.strftime('%Y-%m-%d')} - {tx.counterparty} - EUR {abs(tx.amount):.2f}".replace(".", "_")
    )

    if candidates_with_pdf:
        scored = sorted(
            ((c, _score_candidate(c, tx, inv_nums)) for c in candidates_with_pdf),
            key=lambda x: x[1], reverse=True,
        )
        best, _ = scored[0]
        saved = _save_pdf_payloads(best["pdf_parts"], out_dir, name_prefix)
        tx.saved_files.extend(str(p) for p in saved)
        tx.hits.append({
            "account": best["account"], "folder": best["folder"],
            "uid": best["uid"], "subject": best["subject"],
            "from": best["from"], "date": best["date"],
            "files": [p.name for p in saved], "query": best["query"],
            "has_pdf": True, "link_source": best.get("link_source"),
        })
    elif mails_without_pdf:
        best = min(
            mails_without_pdf,
            key=lambda c: abs(((c["msg_date"] or tx.date) - tx.date.replace(tzinfo=None)).days)
            if c["msg_date"] is not None else 9999,
        )
        tx.hits.append({
            "account": best["account"], "folder": best["folder"],
            "uid": best["uid"], "subject": best["subject"],
            "from": best["from"], "date": best["date"],
            "files": [], "query": best["query"], "has_pdf": False,
        })


def _save_pdf_payloads(payloads: list[tuple[str, bytes]], out_dir: Path, name_prefix: str) -> list[Path]:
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
# Report
# ---------------------------------------------------------------------------

def write_report(txs: list[Transaction], path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Belege-Status"
    headers = [
        "Quelle", "Datei", "Datum", "Gegenpartei", "Betrag (EUR)",
        "Karteninhaber", "Kategorie", "Referenz", "Status", "PDF-Quelle",
        "Gespeicherte Datei(en)", "Mail-Subject", "Absender", "Mail-Datum", "Postfach",
    ]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="1a2e4a")
        c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 22

    green = PatternFill("solid", start_color="C6EFCE")
    red = PatternFill("solid", start_color="FFC7CE")
    yellow = PatternFill("solid", start_color="FFEB9C")
    orange = PatternFill("solid", start_color="FFD699")

    for tx in sorted(txs, key=lambda t: (t.date, t.source), reverse=True):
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
            tx.source.upper(), tx.source_file, tx.date.strftime("%Y-%m-%d"),
            tx.counterparty, round(tx.amount, 2), tx.card_holder, tx.category,
            tx.reference[:160], status, pdf_source,
            ", ".join(Path(f).name for f in tx.saved_files),
            first_hit.get("subject", ""), first_hit.get("from", ""),
            first_hit.get("date", ""), first_hit.get("account", ""),
        ]
        ws.append(row)
        fill = {"GEFUNDEN": green, "MAIL OHNE PDF": orange, "BEREITS IN QONTO": yellow}.get(status, red)
        ws.cell(row=ws.max_row, column=9).fill = fill

    widths = [8, 24, 12, 35, 14, 18, 22, 40, 18, 11, 50, 50, 35, 22, 18]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    ws.freeze_panes = "A2"

    summary = wb.create_sheet("Zusammenfassung")
    summary.append(["Quelle", "Gesamt", "Gefunden", "Bereits in Qonto", "Fehlt"])
    for c in summary[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="1a2e4a")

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
        summary.append([src_name.upper(), d["total"], d["found"], d["in_qonto"], d["missing"]])
    summary.append([
        "Gesamt",
        sum(d["total"] for d in by_source.values()),
        sum(d["found"] for d in by_source.values()),
        sum(d["in_qonto"] for d in by_source.values()),
        sum(d["missing"] for d in by_source.values()),
    ])
    for c in summary[summary.max_row]:
        c.font = Font(bold=True)
    for col_letter, w in zip("ABCDE", [10, 10, 12, 18, 10]):
        summary.column_dimensions[col_letter].width = w

    wb.save(path)
