"""Receipt operasional QC; bukan mutasi stok atau pengganti sampel/audit."""
from sqlalchemy import String, ForeignKey, JSON, DateTime, CheckConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from app.database import Base
class QcGabahKiriman(Base):
    __tablename__ = 'qc_gabah_kiriman'
    __table_args__ = (CheckConstraint("aksi IN ('catat','tutup')", name='ck_qc_gabah_kiriman_aksi'),)
    kunci: Mapped[str] = mapped_column(String(64), primary_key=True)
    purchase_batch_id: Mapped[int] = mapped_column(ForeignKey('purchase_batches.id'))
    pelaku_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    aksi: Mapped[str] = mapped_column(String(8))
    sidik: Mapped[str] = mapped_column(String(64))
    hasil: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
