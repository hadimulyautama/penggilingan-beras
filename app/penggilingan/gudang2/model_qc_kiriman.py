"""Receipt QC PK luar; no stock, price or physical weighing mutation."""
from datetime import datetime
from sqlalchemy import String,ForeignKey,JSON,DateTime,func
from sqlalchemy.orm import Mapped,mapped_column
from app.database import Base
class QcPkLuarKiriman(Base):
    __tablename__='qc_pk_luar_kiriman'
    kunci:Mapped[str]=mapped_column(String(64),primary_key=True)
    pk_purchase_batch_id:Mapped[int]=mapped_column(ForeignKey('pk_purchase_batches.id'))
    pelaku_id:Mapped[int]=mapped_column(ForeignKey('users.id'))
    sidik:Mapped[str]=mapped_column(String(64))
    hasil:Mapped[dict]=mapped_column(JSON)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
