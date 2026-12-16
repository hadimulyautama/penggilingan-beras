"""Identitas siklus dan receipt tambah-saja; tidak mengisi ulang histori lama."""
from alembic import op
import sqlalchemy as sa
revision='0136_siklus_timbang'
down_revision='0135_waktu_penempatan_transfer'
branch_labels=depends_on=None

def upgrade():
    op.create_table('pengiriman_siklus_timbang',
        sa.Column('id',sa.Uuid(),primary_key=True),sa.Column('company_id',sa.Integer(),sa.ForeignKey('hmu_companies.id'),nullable=False),
        sa.Column('perintah_id',sa.Integer(),sa.ForeignKey('outgoing_records.id'),nullable=False),
        sa.Column('tiket_id',sa.Integer(),sa.ForeignKey('timbangan_transaksi.id')),
        sa.Column('urutan',sa.Integer(),nullable=False),sa.Column('sidik_konteks',sa.String(64)),sa.Column('versi_tiket',sa.String(64)),sa.Column('versi',sa.Integer(),nullable=False,server_default='0'),sa.Column('sidik_sumber',sa.String(64)),sa.Column('sumber',sa.JSON()),
        sa.Column('status',sa.String(32),nullable=False,server_default='menunggu_muatan'),sa.Column('dibuat_oleh',sa.Integer(),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('waktu',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.UniqueConstraint('company_id','tiket_id',name='uq_siklus_tiket'),sa.UniqueConstraint('company_id','perintah_id','urutan',name='uq_siklus_urutan'),sa.CheckConstraint('versi>=0',name='ck_siklus_versi'))
    op.create_index('ix_pengiriman_siklus_timbang_perintah_id','pengiriman_siklus_timbang',['perintah_id'])
    op.create_table('jejak_siklus_timbang',
        sa.Column('company_id',sa.Integer(),sa.ForeignKey('hmu_companies.id'),primary_key=True),sa.Column('kunci',sa.Uuid(),primary_key=True),
        sa.Column('siklus_id',sa.Uuid(),sa.ForeignKey('pengiriman_siklus_timbang.id'),nullable=False),
        sa.Column('operasi',sa.String(32),nullable=False),sa.Column('sidik_permintaan',sa.String(64),nullable=False),sa.Column('pelaku_id',sa.Integer(),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('permintaan',sa.JSON(),nullable=False),sa.Column('hasil',sa.JSON(),nullable=False),sa.Column('waktu',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
    op.execute("""CREATE FUNCTION jaga_identitas_siklus() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF OLD.id IS DISTINCT FROM NEW.id OR OLD.company_id IS DISTINCT FROM NEW.company_id OR OLD.perintah_id IS DISTINCT FROM NEW.perintah_id OR OLD.urutan IS DISTINCT FROM NEW.urutan OR (OLD.tiket_id IS NOT NULL AND OLD.tiket_id IS DISTINCT FROM NEW.tiket_id) THEN RAISE EXCEPTION 'Identitas siklus dan binding tiket kanonis tidak boleh diganti'; END IF; RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER identitas_siklus_tetap BEFORE UPDATE ON pengiriman_siklus_timbang FOR EACH ROW EXECUTE FUNCTION jaga_identitas_siklus()')
    op.execute("""CREATE FUNCTION jaga_jejak_siklus() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Jejak siklus tambah-saja'; END $$""")
    op.execute('CREATE TRIGGER jejak_siklus_tambah_saja BEFORE UPDATE OR DELETE ON jejak_siklus_timbang FOR EACH ROW EXECUTE FUNCTION jaga_jejak_siklus()')

def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM pengiriman_siklus_timbang LIMIT 1')).first():
        raise RuntimeError('Siklus sudah digunakan; rollback aplikasi tanpa menghapus histori siklus.')
    op.drop_table('jejak_siklus_timbang');op.execute('DROP FUNCTION jaga_jejak_siklus()')
    op.drop_index('ix_pengiriman_siklus_timbang_perintah_id',table_name='pengiriman_siklus_timbang');op.drop_table('pengiriman_siklus_timbang');op.execute('DROP FUNCTION jaga_identitas_siklus()')
