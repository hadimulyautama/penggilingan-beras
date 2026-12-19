"""Receipt QC tambah-saja; tidak mengisi ulang catatan atau saldo."""
from alembic import op
import sqlalchemy as sa
revision = '0137_qc_gabah_kiriman'
down_revision = '0136_siklus_timbang'
branch_labels = depends_on = None

def upgrade():
    op.create_table('qc_gabah_kiriman',
        sa.Column('kunci', sa.String(64), primary_key=True),
        sa.Column('purchase_batch_id', sa.Integer(), sa.ForeignKey('purchase_batches.id'), nullable=False),
        sa.Column('pelaku_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('aksi', sa.String(8), nullable=False),
        sa.Column('sidik', sa.String(64), nullable=False),
        sa.Column('hasil', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("aksi IN ('catat','tutup')", name='ck_qc_gabah_kiriman_aksi'))

def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM qc_gabah_kiriman LIMIT 1')).first():
        raise RuntimeError('Receipt QC sudah dipakai; rollback aplikasi dengan skema tetap.')
    op.drop_table('qc_gabah_kiriman')
