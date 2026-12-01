"""Mass search keeps diagnostic visibility and reads fresh company membership."""
from datetime import datetime,timezone
from unittest.mock import patch
import itertools
import pytest
from sqlalchemy import select,delete,text
from hmu_core import Perusahaan,User,KeanggotaanPerusahaan as M,ProdukAplikasiPerusahaan as CP
from hmu_identitas.model import Akun
from app.services import console_monitoring as mon,console_operasi as ops
pytestmark=[pytest.mark.asyncio,pytest.mark.fondasi_multi]

@pytest.mark.parametrize('legacy1,legacy2',[(False,False),(False,True),(True,False),(True,True)])
async def test_search_matches_original_and_independent_company_policy(pg,monkeypatch,legacy1,legacy2):
    monkeypatch.setattr(mon,'sekarang',lambda:datetime(2026,12,1,tzinfo=timezone.utc))
    records=[]
    async with pg()as db:
        db.add_all([Perusahaan(id=i,kode='fixture-'+str(i),nama='Fixture '+str(i),aktif=i==1)for i in (1,2)]);await db.flush()
        for cid,legacy in ((1,legacy1),(2,legacy2)):
            db.add_all([CP(company_id=cid,produk=p,aktif=p=='padiflow',warisan=legacy)for p in ('padiflow','teraflow')])
        for i,(role,status,mode)in enumerate(itertools.product(('operator','admin','superadmin',' SUPERADMIN ','\tsuperadmin\t'),('aktif','nonaktif'),('local','inactive','foreign','both','none')),1):
            db.add(User(id=i,nama='Fixture_name%\\ '+str(i),role=role,status=status));await db.flush()
            cids=(1,)if mode in ('local','inactive')else(2,)if mode=='foreign'else(1,2)if mode=='both'else()
            for cid in cids:db.add(M(company_id=cid,user_id=i,peran='operator',aktif=mode!='inactive'))
            if i%2:db.add(Akun(user_id=i,username='fixture_'+str(i),password_hash='not-a-password',status=status,token_version=1))
            records.append((i,role,cids))
        await db.commit()
    async with pg()as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        for cid,legacy in ((None,False),(1,legacy1),(2,legacy2)):
            eligible={uid for uid,role,cids in records if cid is None or cid in cids or role.strip(' ').lower()=='superadmin' or not cids and legacy}
            assert set(await db.scalars(select(User.id).where(mon.batas_identitas_massal(cid))))==eligible if cid else True
            for query in ('','fixture_','%','_','\\',' 17 ','missing'):
                for page in (1,999):
                    with patch.object(mon,'batas_identitas_massal',mon.batas_identitas):
                        old=await ops.cari_pengguna(db,company_id=cid,cari=query,halaman=page,produk='teraflow')
                    new=await ops.cari_pengguna(db,company_id=cid,cari=query,halaman=page,produk='teraflow')
                    assert new==old
                    assert {u['user_id']for u in new['pengguna']}<=eligible
                    if not query:assert new['total']==len(eligible)
                    assert new['halaman']<=new['halaman_total'] and new['produk']=='teraflow'
        assert not db.new and not db.dirty and not db.deleted
        await db.commit()

async def test_membership_changes_are_visible_on_next_read_without_auth_cache(pg):
    async with pg()as db:
        db.add_all([Perusahaan(id=i,kode='fixture-'+str(i),nama='Fixture '+str(i))for i in (1,2)]);await db.flush()
        db.add_all([CP(company_id=1,produk=p,aktif=True,warisan=False)for p in ('padiflow','teraflow')])
        db.add_all([User(id=i,nama='Fixture '+str(i),role='operator',status='aktif')for i in (1,2)]);await db.flush()
        db.add(M(company_id=1,user_id=1,peran='operator',aktif=True));db.add(M(company_id=2,user_id=2,peran='operator',aktif=True));await db.commit()
    async with pg()as reader:
        before=await ops.cari_pengguna(reader,company_id=1)
        assert [u['user_id']for u in before['pengguna']]==[1]
        async with pg()as writer:
            await writer.execute(delete(M).where(M.company_id==1,M.user_id==1))
            writer.add(M(company_id=1,user_id=2,peran='operator',aktif=False));await writer.commit()
        after=await ops.cari_pengguna(reader,company_id=1)
        assert [u['user_id']for u in after['pengguna']]==[2]
        # Inactive memberships remain visible to diagnosis, never grant access.
        assert after['diperbarui']>=before['diperbarui']
