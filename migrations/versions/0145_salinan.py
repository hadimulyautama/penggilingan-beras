"""Catatan perubahan untuk salinan TeraFlow, kursor, dan perintah keluar.

Hanya menambah tabel dan pemicu; tak satu pun baris yang ada diubah. Selama
basis datanya masih satu, catatannya terisi tetapi tak ada yang disalin.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.services.salinan import inti
from app.services.salinan.aturan import AWALAN, KIRIM

revision = '0145_salinan'
down_revision = '0144_klaim_semua_alur'
branch_labels = depends_on = None


def upgrade():
    op.create_table('perintah_teraflow',
        sa.Column('kunci', sa.String(36), primary_key=True),
        sa.Column('isi', JSONB(), nullable=False),
        sa.Column('percobaan', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('galat', sa.Text()),
        sa.Column('dibuat', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('coba_lagi', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('selesai', sa.DateTime(timezone=True)))
    bind = op.get_bind()
    for sql in inti.sql_skema(AWALAN):
        op.execute(sa.text(sql.replace(':', r'\:')))
    op.execute(sa.text(inti.sql_fungsi(AWALAN, bind.scalar(sa.text('SELECT current_schema()'))).replace(':', r'\:')))
    # Dikunci dulu, baru dicatat: baris yang disimpan di antaranya akan
    # terlewat selamanya. Paling lama sepuluh detik, lalu gagal dan diulang.
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(f"LOCK TABLE {', '.join(KIRIM)} IN SHARE ROW EXCLUSIVE MODE")
    for t in KIRIM.values():
        for sql in inti.sql_pasang(AWALAN, t):
            op.execute(sa.text(sql.replace(':', r'\:')))


def downgrade():
    for t in KIRIM:
        op.execute(f'DROP TRIGGER IF EXISTS {AWALAN}salinan_catat ON {t}')
    op.execute(f'DROP FUNCTION IF EXISTS {AWALAN}salinan_catat()')
    op.drop_table(f'{AWALAN}salinan_sumber')
    op.drop_table(f'{AWALAN}salinan_perubahan')
    op.drop_table('perintah_teraflow')
