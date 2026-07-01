# InvoZipper

Automatischer Beleg-Abruf aus IMAP-Postfächern für Qonto- und AmEx-Buchhaltung.

InvoZipper liest deine Bank- und Kreditkarten-Exports (Qonto, AmEx) ein,
durchsucht deine E-Mail-Postfächer nach den passenden PDF-Rechnungen und
sammelt sie strukturiert in einem Ordner. Erstellt zusätzlich eine
Status-Excel für deinen Steuerberater. Spart pro Quartalsabschluss
mehrere Stunden manuelle Klickarbeit.

## Features

- **Zwei Quellformate**: Qonto-Exports (.xls/.xlsx/.csv) und American Express
  Aktivitäten-Exports (.csv) — Format wird automatisch erkannt.
- **Mehrere Postfächer**: Beliebig viele IMAP-Konten parallel.
- **Folder-Wildcard**: Mit `folders = *` werden alle Ordner durchsucht,
  System-Folder (Trash, Spam, Drafts) automatisch übersprungen.
- **Kandidaten-Scoring**: Bei mehreren Match-Kandidaten wird der plausibelste
  ausgewählt — Rechnungsnummer aus der Referenz im PDF-Dateinamen (Score
  10.000), Datums-Nähe als Fallback.
- **Link-Downloader**: HTML-Mails ohne PDF-Anhang werden nach Invoice-Links
  (Stripe, Canva, etc.) gescannt und das PDF nachgeladen.
- **Pro-Lauf-Ordner**: Jeder Lauf landet in `runs/<Zeitstempel>/` mit
  Belegen + Log + Status-Report — leicht zu archivieren und zu vergleichen.
- **Vendor-Heuristiken**: Telekom, AmEx, Amazon, West & East, Webgo, Shopify,
  OpenAI, Canva, Apple, AccountOne, Google, Microsoft, Anthropic, Stripe.
- **Sicher**: IMAP read-only, kein Verändern von Mails.

## Setup

```bash
# 1. Repo / Skript-Ordner laden, dann:
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Konfig kopieren und ausfüllen
cp imap_config.example.ini imap_config.ini
nano imap_config.ini   # Server, User, App-Passwort eintragen
```

## Benutzung

Quelldateien (Qonto- und/oder AmEx-Exports) in den Ordner legen, dann:

```bash
python3 invozipper.py
```

Das Skript scannt den aktuellen Ordner automatisch nach passenden Quelldateien.

Mit Detail-Logs:

```bash
python3 invozipper.py -v
```

Explizit Quelldateien angeben (falls Auto-Discovery zu viel mitnimmt):

```bash
python3 invozipper.py --source qonto_q1.csv amex_jan.csv amex_feb.csv amex_mar.csv
```

## Output pro Lauf

```
runs/2026-05-14_15-46-19/
├── belege/                                              # gefundene PDFs
│   ├── 2026-02-27 - SHOPIFY - EUR 42_86 - LAVELIA_BEAUTY_495212066.pdf
│   ├── 2026-02-16 - ACCOUNTONE_DE - EUR 58_31 - RE-2026-0003567.pdf
│   └── ...
├── invozipper_2026-05-14_15-46-19.log                   # Detail-Log
└── status_report_2026-05-14_15-46-19.xlsx               # Übersicht
```

Status-Report enthält zwei Sheets:

- **Belege-Status**: pro Transaktion eine Zeile, Farbe zeigt Status:
  - Grün: GEFUNDEN — PDF im belege/-Ordner
  - Orange: MAIL OHNE PDF — Mail gefunden, aber kein PDF extrahierbar
  - Gelb: BEREITS IN QONTO — Beleg war schon im Qonto-Export verlinkt
  - Rot: FEHLT — nichts gefunden, manuell nachholen
- **Zusammenfassung**: Quote pro Quelle (Qonto, AmEx)

Neue Spalte **PDF-Quelle** zeigt, ob der Beleg aus einem Mail-Anhang oder
einem Link-Download stammt.

## Quellformate

**Qonto-Export** (`.xls`, `.xlsx`, `.csv`)
Pflichtspalten: `Datum des Vorgangs (lokal)`, `Name der Gegenpartei`,
`Gesamtbetrag (inkl. MwSt.)`. Negative Beträge = Ausgaben. Wenn die Spalte
`Anhang` schon gesetzt ist, gilt der Beleg als vorhanden und wird übersprungen
(außer mit `--all`).

**American Express Aktivitäten** (`.csv`)
Pflichtspalten: `Datum`, `Beschreibung`, `Betrag`, `Karteninhaber`. Positive
Beträge = Kartenbelastungen (Belege gesucht), negative Beträge =
Zahlungseingänge (übersprungen, da als Sammelbuchung in Qonto enthalten).

## CLI-Optionen

```
--source PATH [PATH ...]   Eine oder mehrere Quelldateien (Qonto, AmEx, mixed).
                           Wenn nicht angegeben: Auto-Discovery im Ordner.
                           Alias: --excel (Backward-Compat).
--scan-dir PATH            Ordner für Auto-Discovery (Default: aktuelles Verz.)
--config PATH              IMAP-Config (Default: imap_config.ini)
--runs-dir PATH            Übergeordneter Ordner für Run-Unterordner (Default: ./runs)
--out PATH                 Zielordner für PDFs (Default: runs/<TS>/belege)
--report PATH              Status-Report (Default: runs/<TS>/status_report_<TS>.xlsx)
--log PATH                 Log-Datei (Default: runs/<TS>/invozipper_<TS>.log)
--all                      Auch Tx mit bereits vorhandenem Anhang prüfen
--include-income           Auch Einnahmen (positive Beträge) durchsuchen
--verbose, -v              DEBUG-Logging: pro IMAP-Query UID-Count
--no-link-follow           HTTP-Download von Invoice-Links deaktivieren
```

## IMAP-Konfiguration

Siehe `imap_config.example.ini`. Pro Postfach ein `[account_*]`-Block:

```ini
[account_info]
label    = info@lavelia.eu
server   = imap.example.de
port     = 993
ssl      = true
username = web64p4
password = DEIN_APP_PASSWORT
folders  = *
```

`folders = *` durchsucht alle Folder außer Trash/Spam/Drafts/Sent.

## Sicherheit

- `imap_config.ini` enthält Klartext-Passwörter — **nie** ins Git-Repo,
  nie in Cloud-Backup. Das `.gitignore` ignoriert die Datei standardmäßig.
- Alternative: Passwort via Umgebungsvariable
  ```ini
  password = env:DEIN_VAR
  ```
- IMAP-Verbindungen sind read-only — InvoZipper ändert nichts in deinen Mails.

## Was wenn etwas nicht gefunden wird?

Im `status_report.xlsx` markiert die Status-Spalte das Ergebnis. Rote Zeilen
sind ungelöste Fälle. Häufige Gründe:

- **AmEx-Monatsabrechnung**: AmEx mailt keine PDF, nur "Abrechnung verfügbar".
  → manuell aus dem Online-Portal ziehen.
- **Apple-Quittungen**: Apple-Links erfordern Apple-ID-Login → Link-Download
  scheitert → manuell aus AppStore/iCloud.
- **Unbekannter Anbieter**: Vendor-Heuristik kennt die Domain nicht.
  → in `invozipper.py` unter `VENDOR_RULES` ergänzen, oder Issue eröffnen.

Mit `-v` siehst du im Log alle versuchten Queries und Scores — gut zum Debuggen.

## Lizenz

Privates Tool, kein Anspruch auf Vollständigkeit oder Wartung. Nutzung auf
eigenes Risiko.
