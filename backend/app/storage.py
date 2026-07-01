"""
Storage abstraction: Google Cloud Storage in production, local filesystem in dev.
Set GCS_BUCKET_NAME to enable GCS. Leave empty to use local ./data/ folder.
"""
import io
import os
import zipfile
from pathlib import Path
from typing import Optional

GCS_BUCKET_NAME = os.getenv("GCS_BUCKET_NAME", "")
LOCAL_DATA_DIR = Path(os.getenv("LOCAL_DATA_DIR", "./data"))


def _get_bucket():
    """Lazy-load GCS bucket to avoid import errors when GCS is not configured."""
    from google.cloud import storage as gcs
    client = gcs.Client()
    return client.bucket(GCS_BUCKET_NAME)


def upload_bytes(path: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    """Upload bytes to GCS or local filesystem. Returns the storage path."""
    if GCS_BUCKET_NAME:
        bucket = _get_bucket()
        blob = bucket.blob(path)
        blob.upload_from_string(data, content_type=content_type)
        return f"gs://{GCS_BUCKET_NAME}/{path}"
    else:
        local_path = LOCAL_DATA_DIR / path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(data)
        return str(local_path)


def upload_file(path: str, local_file: str, content_type: str = "application/octet-stream") -> str:
    """Upload a local file to GCS or copy to local data dir."""
    data = Path(local_file).read_bytes()
    return upload_bytes(path, data, content_type)


def download_bytes(path: str) -> bytes:
    """Download a file from GCS or local filesystem."""
    if GCS_BUCKET_NAME:
        bucket = _get_bucket()
        blob = bucket.blob(path)
        return blob.download_as_bytes()
    else:
        local_path = LOCAL_DATA_DIR / path
        return local_path.read_bytes()


def list_files(prefix: str) -> list[str]:
    """List all files under a prefix. Returns list of paths."""
    if GCS_BUCKET_NAME:
        bucket = _get_bucket()
        blobs = bucket.list_blobs(prefix=prefix)
        return [blob.name for blob in blobs]
    else:
        base = LOCAL_DATA_DIR / prefix
        if not base.exists():
            return []
        return [str(p.relative_to(LOCAL_DATA_DIR)) for p in base.rglob("*") if p.is_file()]


def create_zip_bytes(prefix: str) -> bytes:
    """Create a ZIP archive of all files under prefix. Returns ZIP bytes."""
    files = list_files(prefix)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            data = download_bytes(file_path)
            # Strip the prefix to get the filename inside the ZIP
            arcname = file_path[len(prefix):].lstrip("/")
            if arcname:
                zf.writestr(arcname, data)
    buf.seek(0)
    return buf.read()


def get_storage_path(user_id: int, run_id: int, filename: str) -> str:
    """Construct a storage path for a run file."""
    return f"users/{user_id}/runs/{run_id}/{filename}"


def get_pdfs_prefix(user_id: int, run_id: int) -> str:
    """Return the GCS/local prefix for a run's PDFs."""
    return f"users/{user_id}/runs/{run_id}/pdfs"
