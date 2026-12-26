"""Pagar `suppliers` dan `pelanggan` untuk saat kontak dimiliki Console.

Tidak berpengaruh sampai `setelan_pabrik.kontak_pemilik` berisi `console`.
Sesudah itu hanya penerimanya yang boleh menulis. Aplikasi lain memakai basis
data yang sama, jadi penjagaannya di tabel, bukan hanya di kode PadiFlow.
"""
from alembic import op
import sqlalchemy as sa

revision = '0146_pagar_kontak'
down_revision = '0145_salinan'
branch_labels = depends_on = None

TABEL = ('suppliers', 'pelanggan')


def upgrade():
    skema = op.get_bind().scalar(sa.text('SELECT quote_ident(current_schema())'))
    op.execute(f"""CREATE FUNCTION kontak_pagar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF coalesce(current_setting('padiflow.penerima_kontak', true), '') <> 'ya'
    AND EXISTS (SELECT 1 FROM {skema}.setelan_pabrik WHERE kunci = 'kontak_pemilik' AND nilai = 'console') THEN
  RAISE EXCEPTION 'Kontak dikelola di Console; % hanya ditulis penerimanya', TG_TABLE_NAME;
 END IF;
 RETURN NULL;
END $$""")
    op.execute("SET LOCAL lock_timeout = '10s'")
    for t in TABEL:
        op.execute(f'CREATE TRIGGER kontak_pagar BEFORE INSERT OR UPDATE OR DELETE ON {t} '
                   'FOR EACH STATEMENT EXECUTE FUNCTION kontak_pagar()')


def downgrade():
    for t in TABEL:
        op.execute(f'DROP TRIGGER IF EXISTS kontak_pagar ON {t}')
    op.execute('DROP FUNCTION IF EXISTS kontak_pagar()')
