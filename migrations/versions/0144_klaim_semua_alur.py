"""Klaim tiket untuk semua alur: pelaku, perintah, sidik laporan, dan keadaan sambungan."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0144_klaim_semua_alur'
down_revision = '0143_klaim_tiket'
branch_labels = depends_on = None


def upgrade():
    op.add_column('klaim_tiket', sa.Column('sidik', sa.String(32)))
    op.add_column('klaim_tiket', sa.Column('perintah', sa.JSON().with_variant(JSONB(), 'postgresql')))
    op.add_column('klaim_tiket', sa.Column('pelaku_id', sa.Integer()))
    op.add_column('klaim_tiket', sa.Column('pelaku_nama', sa.String(120)))
    op.create_table('sambungan_teraflow',
        sa.Column('nama', sa.String(40), primary_key=True),
        sa.Column('nilai', sa.Text()),
        sa.Column('waktu', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade():
    op.drop_table('sambungan_teraflow')
    with op.batch_alter_table('klaim_tiket') as batch:
        for nama in ('pelaku_nama', 'pelaku_id', 'perintah', 'sidik'):
            batch.drop_column(nama)
