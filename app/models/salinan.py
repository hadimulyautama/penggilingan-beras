"""Perintah untuk TeraFlow yang menunggu dikirim (`app/services/salinan`)."""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.database import Base


class PerintahTeraflow(Base):
    __tablename__ = "perintah_teraflow"

    kunci: Mapped[str] = mapped_column(String(36), primary_key=True)
    isi: Mapped[dict] = mapped_column(JSONB().with_variant(JSON(), "sqlite"), nullable=False)
    percobaan: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    galat: Mapped[str | None] = mapped_column(Text)
    dibuat: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    coba_lagi: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    selesai: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
