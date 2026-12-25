"""Retur ke Supplier boleh berasal dari penerimaan manual tanpa tiket.

Aditif: baris lama tetap bertiket dan langsung memenuhi syarat barunya, jadi
kode versi sebelumnya masih bisa menulis selama pergantian versi.
"""
from alembic import op
import sqlalchemy as sa
import re
revision='0142_retur_supplier_manual'
down_revision='0141_return_in_local'
branch_labels=depends_on=None
SQL="""ALTER TABLE __PF_SCHEMA__.retur_supplier
 ALTER COLUMN penerimaan_tiket_id DROP NOT NULL,
 ADD COLUMN penerimaan_peristiwa_id BIGINT;
--STATEMENT--
ALTER TABLE __PF_SCHEMA__.retur_supplier
 ADD CONSTRAINT fk_retur_supplier_penerimaan_peristiwa FOREIGN KEY (penerimaan_peristiwa_id)
  REFERENCES __PF_SCHEMA__.peristiwa(id),
 ADD CONSTRAINT ck_retur_supplier_satu_asal
  CHECK ((penerimaan_tiket_id IS NULL) <> (penerimaan_peristiwa_id IS NULL));
--STATEMENT--
CREATE INDEX ix_retur_supplier_penerimaan_peristiwa
 ON __PF_SCHEMA__.retur_supplier (penerimaan_peristiwa_id);"""
def upgrade():
 name=op.get_bind().execute(sa.text('SELECT current_schema()')).scalar_one()
 if not isinstance(name,str) or not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}',name):raise RuntimeError('Owned schema required')
 for statement in SQL.split('--STATEMENT--'):
  if statement.strip():op.execute(sa.text(statement.replace('__PF_SCHEMA__','"'+name+'"')))
def downgrade():
 raise RuntimeError('Pengajuan tanpa tiket tidak punya tempat di bentuk lama; mundurkan kodenya saja.')
