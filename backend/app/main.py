import os
from pathlib import Path
from dotenv import load_dotenv

# .env laden bevor andere Module die Umgebungsvariablen auslesen
load_dotenv(Path(__file__).parent.parent / ".env")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from .database import engine, Base
from .routers import auth, imap_accounts, runs

# Create DB tables on startup
Base.metadata.create_all(bind=engine)

app = FastAPI(title="InvoZipper API", version="1.0.0")

# CORS — allow all in dev, restrict in prod via env var
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routers
app.include_router(auth.router)
app.include_router(imap_accounts.router)
app.include_router(runs.router)


# Health check
@app.get("/api/health")
def health():
    return {"status": "ok"}


# Serve React frontend from /static (populated during Docker build)
_static_dir = Path(__file__).parent.parent / "static"
if _static_dir.exists():
    app.mount("/assets", StaticFiles(directory=str(_static_dir / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        """Serve index.html for all non-API routes (SPA fallback)."""
        index = _static_dir / "index.html"
        return FileResponse(str(index))
