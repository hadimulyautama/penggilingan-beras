"""Identitas siklus fisik; satu pengiriman boleh memiliki beberapa siklus."""
from datetime import datetime
from uuid import UUID
from sqlalchemy import Uuid,DateTime,ForeignKey,Integer,JSON,String,UniqueConstraint,CheckConstraint,func
from sqlalchemy.orm import Mapped,mapped_column
from app.database import Base

class SiklusTimbang(Base):
    __tablename__='pengiriman_siklus_timbang'
    __table_args__=(UniqueConstraint('company_id','tiket_id',name='uq_siklus_tiket'),UniqueConstraint('company_id','perintah_id','urutan',name='uq_siklus_urutan'),CheckConstraint('versi>=0',name='ck_siklus_versi'))
    id:Mapped[UUID]=mapped_column(Uuid,primary_key=True)
    company_id:Mapped[int]=mapped_column(ForeignKey('hmu_companies.id'))
    perintah_id:Mapped[int]=mapped_column(ForeignKey('outgoing_records.id'),index=True)
    tiket_id:Mapped[int|None]=mapped_column(Integer)
    urutan:Mapped[int]=mapped_column(Integer)
    sidik_konteks:Mapped[str|None]=mapped_column(String(64))
    versi_tiket:Mapped[str|None]=mapped_column(String(64))
    versi:Mapped[int]=mapped_column(Integer,default=0)
    sidik_sumber:Mapped[str|None]=mapped_column(String(64))
    sumber:Mapped[dict|None]=mapped_column(JSON)
    status:Mapped[str]=mapped_column(String(32),default='menunggu_muatan')
    dibuat_oleh:Mapped[int]=mapped_column(ForeignKey('users.id'))
    waktu:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())

class JejakSiklusTimbang(Base):
    __tablename__='jejak_siklus_timbang'
    company_id:Mapped[int]=mapped_column(ForeignKey('hmu_companies.id'),primary_key=True)
    kunci:Mapped[UUID]=mapped_column(Uuid,primary_key=True)
    siklus_id:Mapped[UUID]=mapped_column(ForeignKey('pengiriman_siklus_timbang.id'))
    operasi:Mapped[str]=mapped_column(String(32))
    sidik_permintaan:Mapped[str]=mapped_column(String(64))
    pelaku_id:Mapped[int]=mapped_column(ForeignKey('users.id'))
    permintaan:Mapped[dict]=mapped_column(JSON)
    hasil:Mapped[dict]=mapped_column(JSON)
    waktu:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
