"""Catatan PadiFlow atas klaim tiket yang ia ajukan ke TeraFlow."""
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

DIMINTA, DIPEGANG, MENCATAT = "diminta", "dipegang", "mencatat"
SELESAI, MELEPAS = "selesai", "melepas"
DILEPAS, DITOLAK, SELISIH = "dilepas", "ditolak", "selisih"
#: Klaim yang masih memegang tiketnya. Satu tiket paling banyak punya satu.
HIDUP = (DIMINTA, DIPEGANG, MENCATAT, SELESAI, MELEPAS)
_SYARAT = "status IN ('diminta','dipegang','mencatat','selesai','melepas')"


class KlaimTiket(Base):
    """Kotak keluar klaim.

    diminta → dipegang → mencatat → selesai → melepas → dilepas

    `mencatat` ditulis DALAM transaksi penerimaannya, jadi ia ada tepat bila
    stoknya ada. Yang lain adalah janji yang masih harus disampaikan ke
    TeraFlow; pekerja latar mengulanginya sampai terjawab.
    """
    __tablename__ = "klaim_tiket"
    __table_args__ = (
        CheckConstraint("status IN ('diminta','dipegang','mencatat','selesai','melepas','dilepas','ditolak','selisih')",
                        name="ck_klaim_tiket_status"),
        Index("uq_klaim_tiket_hidup", "tiket_id", unique=True, postgresql_where=text(_SYARAT),
              sqlite_where=text(_SYARAT)),
        Index("ix_klaim_tiket_status", "status", "coba_lagi"),
    )

    kunci: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Tabel tiket milik TeraFlow, jadi tanpa foreign key.
    tiket_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    pemakai: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    versi_tiket: Mapped[int | None] = mapped_column(BigInteger)
    acuan: Mapped[str | None] = mapped_column(String(64))
    percobaan: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    galat: Mapped[str | None] = mapped_column(Text)
    coba_lagi: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    dibuat: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    diubah: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
