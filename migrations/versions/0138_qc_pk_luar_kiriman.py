"""Append-only intent receipts; no reconstruction of historical QC or stock."""
from alembic import op
import sqlalchemy as sa
revision='0138_qc_pk_luar_kiriman'
down_revision='0137_qc_gabah_kiriman'
branch_labels=depends_on=None
def upgrade():
    op.create_table('qc_pk_luar_kiriman',
        sa.Column('kunci',sa.String(64),primary_key=True),
        sa.Column('pk_purchase_batch_id',sa.Integer(),sa.ForeignKey('pk_purchase_batches.id'),nullable=False),
        sa.Column('pelaku_id',sa.Integer(),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('sidik',sa.String(64),nullable=False),
        sa.Column('hasil',sa.JSON(),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM qc_pk_luar_kiriman LIMIT 1')).first():
        raise RuntimeError('Receipt QC sudah dipakai; rollback flag/aplikasi yang memahami skema, tanpa downgrade data.')
    op.drop_table('qc_pk_luar_kiriman')
