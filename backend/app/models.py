from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, ForeignKey, Text, Float
)
from sqlalchemy.orm import relationship
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    imap_accounts = relationship("ImapAccount", back_populates="user", cascade="all, delete-orphan")
    runs = relationship("Run", back_populates="user", cascade="all, delete-orphan")


class ImapAccount(Base):
    __tablename__ = "imap_accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    label = Column(String, nullable=False)
    server = Column(String, nullable=False)
    port = Column(Integer, default=993)
    username = Column(String, nullable=False)
    password_enc = Column(Text, nullable=False)   # Fernet-encrypted
    folders = Column(String, default="*")         # comma-separated
    use_ssl = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="imap_accounts")


class Run(Base):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Status: pending | running | done | error
    status = Column(String, default="pending")

    # Progress counters
    progress_current = Column(Integer, default=0)
    progress_total = Column(Integer, default=0)
    progress_message = Column(String, default="")

    # Result counters
    found_count = Column(Integer, default=0)
    mail_without_pdf_count = Column(Integer, default=0)
    missing_count = Column(Integer, default=0)
    total_count = Column(Integer, default=0)

    # Source files (comma-separated filenames)
    source_files = Column(Text, default="")

    # Storage paths
    report_path = Column(Text, nullable=True)       # GCS/local path for the Excel report
    pdfs_prefix = Column(Text, nullable=True)       # GCS prefix (fallback if Drive not configured)
    drive_folder_url = Column(Text, nullable=True)  # Google Drive folder URL for PDFs

    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="runs")
