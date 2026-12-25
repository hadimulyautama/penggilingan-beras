"""Kotak keluar klaim tiket ke TeraFlow. Tidak menyentuh penerimaan yang sudah ada."""
from alembic import op
import sqlalchemy as sa

revision = '0143_klaim_tiket'
down_revision = '0142_retur_supplier_manual'
branch_labels = depends_on = None

HIDUP = "status IN ('diminta','dipegang','mencatat','selesai','melepas')"


def upgrade():
    waktu = lambda nama: sa.Column(nama, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    op.create_table('klaim_tiket',
        sa.Column('kunci', sa.String(64), primary_key=True),
        sa.Column('tiket_id', sa.Integer(), nullable=False),
        sa.Column('pemakai', sa.String(24), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('versi_tiket', sa.BigInteger()),
        sa.Column('acuan', sa.String(64)),
        sa.Column('percobaan', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('galat', sa.Text()),
        waktu('coba_lagi'), waktu('dibuat'), waktu('diubah'),
        sa.CheckConstraint("status IN ('diminta','dipegang','mencatat','selesai','melepas','dilepas','ditolak','selisih')",
                           name='ck_klaim_tiket_status'))
    op.create_index('ix_klaim_tiket_tiket_id', 'klaim_tiket', ['tiket_id'])
    op.create_index('ix_klaim_tiket_status', 'klaim_tiket', ['status', 'coba_lagi'])
    op.create_index('uq_klaim_tiket_hidup', 'klaim_tiket', ['tiket_id'], unique=True,
                    postgresql_where=sa.text(HIDUP), sqlite_where=sa.text(HIDUP))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM klaim_tiket WHERE " + HIDUP + " LIMIT 1")).first():
        raise RuntimeError('Masih ada klaim tiket yang hidup; mundurkan kodenya saja.')
    op.drop_table('klaim_tiket')
