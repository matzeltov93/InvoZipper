# InvoZipper Web App – Setup-Anleitung

## Projektstruktur

```
InvoZipper/
├── backend/               ← FastAPI (Python)
│   ├── app/
│   │   ├── main.py        ← FastAPI app + static file serving
│   │   ├── models.py      ← SQLAlchemy models (User, ImapAccount, Run)
│   │   ├── auth.py        ← JWT + Passwort-Hashing + IMAP-Verschlüsselung
│   │   ├── storage.py     ← GCS oder lokales Filesystem
│   │   ├── runner.py      ← InvoZipper-Lauf als Background-Job
│   │   ├── invozipper_core.py ← Kernlogik (IMAP-Suche, PDF-Extraktion)
│   │   └── routers/       ← API-Endpunkte (auth, imap-accounts, runs)
│   └── requirements.txt
├── frontend/              ← React + Vite + Tailwind
│   └── src/
│       ├── pages/         ← Login, Register, Dashboard, EmailAccounts, NewRun, RunDetail
│       └── components/    ← Layout, ProgressBar, StatusBadge
├── Dockerfile             ← Multi-stage: Node build → Python serve
├── docker-compose.yml     ← Lokale Entwicklung
├── cloudbuild.yaml        ← Google Cloud Build + Cloud Run Deploy
└── .env.example           ← Umgebungsvariablen-Vorlage
```

---

## Lokale Entwicklung

### Option A: Alles in einem Docker-Container

```bash
# .env-Datei erstellen
cp .env.example .env
# Werte anpassen (SECRET_KEY setzen!)

# Container bauen und starten
docker-compose up --build

# App erreichbar unter: http://localhost:8080
```

### Option B: Frontend + Backend getrennt (schnellerer Dev-Loop)

**Terminal 1 — Backend:**
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Umgebungsvariablen setzen
export SECRET_KEY="dev-secret-123"
export DATABASE_URL="sqlite:///./invozipper.db"

uvicorn app.main:app --reload --port 8000
# API läuft auf http://localhost:8000
```

**Terminal 2 — Frontend:**
```bash
cd frontend
npm install
npm run dev
# Frontend läuft auf http://localhost:5173
# API-Proxy: /api → http://localhost:8000 (via vite.config.js)
```

---

## Google Cloud Run Deployment

### 1. Voraussetzungen

```bash
# Google Cloud CLI installieren und anmelden
gcloud auth login
gcloud config set project DEIN-PROJECT-ID
```

### 2. Google Cloud Storage Bucket erstellen

```bash
gsutil mb -l europe-west3 gs://invozipper-DEIN-PROJECT-ID
```

### 3. Secret Manager: Secrets anlegen

```bash
# SECRET_KEY generieren
python -c "import secrets; print(secrets.token_hex(32))"

# Secrets in Secret Manager speichern
echo -n "DEIN_SECRET_KEY" | gcloud secrets create invozipper-secret-key --data-file=-
echo -n "DEIN_GCS_BUCKET" | gcloud secrets create invozipper-gcs-bucket --data-file=-

# Für PostgreSQL (optional, empfohlen für Produktion):
echo -n "postgresql://user:pass@/dbname?host=/cloudsql/PROJECT:REGION:INSTANCE" \
  | gcloud secrets create invozipper-db-url --data-file=-
```

### 4. Cloud Run Service Account Berechtigungen

```bash
# Service Account der Cloud Run Instanz Zugriff auf GCS und Secrets geben
SA="SA-EMAIL@developer.gserviceaccount.com"  # Deine Cloud Run SA
gcloud projects add-iam-policy-binding DEIN-PROJECT-ID \
  --member="serviceAccount:$SA" --role="roles/storage.objectAdmin"
gcloud projects add-iam-policy-binding DEIN-PROJECT-ID \
  --member="serviceAccount:$SA" --role="roles/secretmanager.secretAccessor"
```

### 5. Mit Cloud Build deployen

```bash
gcloud builds submit --config cloudbuild.yaml \
  --substitutions _REGION=europe-west3,_SERVICE=invozipper
```

Danach in der Cloud Run Konsole Umgebungsvariablen als Secret-Referenzen eintragen:
- `SECRET_KEY` → Secret: `invozipper-secret-key`
- `GCS_BUCKET_NAME` → Secret: `invozipper-gcs-bucket`
- `DATABASE_URL` → Secret: `invozipper-db-url` (oder leer lassen für SQLite)

### 6. Manuell deployen (ohne cloudbuild.yaml)

```bash
# Docker-Image bauen und pushen
docker build -t gcr.io/DEIN-PROJECT/invozipper .
docker push gcr.io/DEIN-PROJECT/invozipper

# Cloud Run deployen
gcloud run deploy invozipper \
  --image gcr.io/DEIN-PROJECT/invozipper \
  --region europe-west3 \
  --platform managed \
  --allow-unauthenticated \
  --memory 1Gi \
  --timeout 3600 \
  --set-env-vars "GCS_BUCKET_NAME=invozipper-DEIN-PROJECT,SECRET_KEY=DEIN_KEY"
```

---

## Datenbank

**Entwicklung:** SQLite (automatisch unter `backend/invozipper.db`)

**Produktion:** Cloud SQL (PostgreSQL)
1. Cloud SQL Instanz erstellen (PostgreSQL 15)
2. DATABASE_URL im Format: `postgresql://user:pass@/dbname?host=/cloudsql/PROJECT:REGION:INSTANCE`
3. Cloud Run → "Connections" → Cloud SQL Instanz hinzufügen

---

## API-Übersicht

| Methode | Endpunkt | Beschreibung |
|---------|----------|--------------|
| POST | `/api/auth/register` | Neues Konto registrieren |
| POST | `/api/auth/login` | Anmelden, JWT-Token erhalten |
| GET | `/api/auth/me` | Eingeloggten User abrufen |
| GET | `/api/imap-accounts` | IMAP-Konten auflisten |
| POST | `/api/imap-accounts` | Neues IMAP-Konto hinzufügen |
| PUT | `/api/imap-accounts/{id}` | IMAP-Konto bearbeiten |
| DELETE | `/api/imap-accounts/{id}` | IMAP-Konto löschen |
| POST | `/api/imap-accounts/{id}/test` | IMAP-Verbindung testen |
| GET | `/api/runs` | Alle Läufe auflisten |
| POST | `/api/runs` | Neuen Lauf starten (multipart/form-data) |
| GET | `/api/runs/{id}` | Lauf-Details abrufen |
| GET | `/api/runs/{id}/progress` | Live-Fortschritt (Server-Sent Events) |
| GET | `/api/runs/{id}/download/report` | Status-Excel herunterladen |
| GET | `/api/runs/{id}/download/pdfs` | PDF-Belege als ZIP herunterladen |

API-Docs: http://localhost:8000/docs (Swagger UI, nur in Entwicklung)

---

## Sicherheitshinweise

- IMAP-Passwörter werden mit Fernet (symmetrisch) verschlüsselt in der Datenbank gespeichert
- JWTs laufen nach 7 Tagen ab
- In Produktion: `SECRET_KEY` immer aus Secret Manager laden, niemals hardcoden
- `ALLOWED_ORIGINS` in Produktion auf die eigene Domain einschränken
- IMAP-Verbindungen sind read-only — InvoZipper ändert keine Mails
