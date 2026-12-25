"""Borrowed canonical transaction + pure Rust requirement; never a stock writer."""
import asyncio,json,os
from pathlib import Path
from sqlalchemy import select,text
from sqlalchemy.exc import SQLAlchemyError
from hmu_identitas.ruang_data import KUNCI,RuangData
from hmu_identitas.produk import PADIFLOW,hak_lokal,produk_lokal,integrasi_lokal
from hmu_identitas import peran as P
FLAG='PADIFLOW_TICKET_THRESHOLDS'
BINARY=Path(__file__).resolve().parents[2]/'bin'/'padiflow-ticket-process-requirement'
class PolicyUnavailable(ValueError):pass
async def company(db):
    scope=RuangData.lingkungan(wajib=True)
    scope.cocokkan(await db.scalar(text('SELECT nilai FROM setelan_pabrik WHERE kunci=:key'),{'key':KUNCI}))
    await produk_lokal(db,PADIFLOW)
    return scope.company_id
async def authorize(db,user):
    from app.models import User
    try:
        co=await company(db)
        if not user or not P.sah(user.role):raise PermissionError('Peran pengaju belum sah.')
        row=(await db.execute(select(User.id,User.role,User.status).where(User.id==user.id).with_for_update())).one_or_none()
        if row is None or (row.status or '').lower()!='aktif':raise PermissionError('Pengaju tidak aktif.')
        await db.execute(text('SELECT company_id FROM hmu_company_products WHERE company_id=:co FOR SHARE'),{'co':co})
        await db.execute(text('SELECT company_id FROM hmu_company_integrations WHERE company_id=:co FOR SHARE'),{'co':co})
        await db.execute(text('SELECT id FROM hmu_company_memberships WHERE user_id=:uid ORDER BY company_id,id FOR UPDATE'),{'uid':row.id})
        await db.execute(text('SELECT company_id FROM hmu_member_products WHERE company_id=:co AND user_id=:uid FOR SHARE'),{'co':co,'uid':row.id})
        active=await db.scalar(text("SELECT aktif FROM hmu_company_integrations WHERE company_id=:co AND kode='padiflow_teraflow'"),{'co':co})
        if active:await integrasi_lokal(db)
        grant=await hak_lokal(db,produk=PADIFLOW,user_id=row.id,peran_lama=row.role)
        if grant.company_id!=co or P.peran_efektif(grant.peran,user.role)!=user.role:raise PermissionError('Izin pengaju berubah.')
        return co
    except SQLAlchemyError:
        raise PolicyUnavailable('Kebijakan tiket belum dapat dipastikan. Pencatatan tidak dilanjutkan.') from None
async def prepare_creation(db,user,*,mandiri=False):
    # Existing/default-OFF writers freeze legacy rules through the DB trigger.
    # mandiri: integrasi mati, pemicu DB sendiri yang membekukan 'standalone'.
    if os.environ.get(FLAG)!='1' and not mandiri:return
    await authorize(db,user)
    await db.execute(text("SELECT set_config('padiflow.threshold_capture','current',true)"))

async def return_in(db,rincian,muatan,*,linked):
    co,snapshot=await read(db,'retur_rincian',rincian.id,'return_in')
    context=dict(company=co,namespace='retur_rincian',process_id=rincian.id,selected_record=None,group_id=None,members=[])
    return await requirement(dict(context=context,snapshot=snapshot,weights=[m['berat_kg'] for m in muatan],linked=linked))

async def read(db,namespace,ident,flow):
    try:
        co=await company(db)
        row=(await db.execute(text("""SELECT snapshot_id::text,company_id,flow,process_namespace,process_id,
          policy_revision,rule,minimum_cents FROM ticket_process_policy_snapshot
          WHERE company_id=:co AND flow=:flow AND process_namespace=:ns AND process_id=:id"""),
          {'co':co,'flow':flow,'ns':namespace,'id':ident})).mappings().one_or_none()
        if row is None:raise PolicyUnavailable('Snapshot kebijakan proses belum tersedia. Buka ulang tanpa mengubah transaksi.')
        return co,dict(row)
    except SQLAlchemyError:
        raise PolicyUnavailable('Snapshot kebijakan belum dapat dibaca; aturan tidak dianggap opsional.') from None
async def requirement(payload):
    if not BINARY.is_file() or not os.access(BINARY,os.X_OK):raise PolicyUnavailable('Pemeriksa kebijakan resmi belum tersedia.')
    raw=json.dumps(payload,separators=(',',':')).encode()
    if len(raw)>262144:raise PolicyUnavailable('Rincian kebijakan terlalu besar.')
    try:process=await asyncio.create_subprocess_exec(str(BINARY),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'})
    except OSError:raise PolicyUnavailable('Pemeriksa kebijakan belum dapat dijalankan.') from None
    try:out,_=await asyncio.wait_for(process.communicate(raw),3)
    except BaseException as exc:
        if process.returncode is None:process.kill()
        await process.wait()
        if isinstance(exc,asyncio.TimeoutError):raise PolicyUnavailable('Pemeriksaan kebijakan belum selesai; jangan menganggap tiket opsional.') from None
        raise
    try:
        answer=json.loads(out)
        if process.returncode!=0 or len(out)>4096 or set(answer)!={'ok','requirement'} or answer['ok'] is not True:raise ValueError()
        result=answer['requirement'];snap=payload['snapshot']
        if (set(result)!={'ticket_required','validate_any_provided_ticket','linked_work_must_complete','blocks_physical_weighing','snapshot_id','policy_revision'}
            or type(result['ticket_required']) is not bool or result['validate_any_provided_ticket'] is not True
            or result['linked_work_must_complete'] is not payload['linked'] or result['blocks_physical_weighing'] is not False
            or result['snapshot_id']!=snap['snapshot_id'] or result['policy_revision']!=snap['policy_revision']):raise ValueError()
        return result
    except (ValueError,TypeError,KeyError,UnicodeError):raise PolicyUnavailable('Bukti kebijakan belum sah; transaksi tidak dilanjutkan.') from None
async def shipping(db,members,linked,*,stored_weights=None):
    # Only unprovisioned legacy development retains the old existing guard.
    if RuangData.lingkungan() is None and os.environ.get(FLAG)!='1':return None
    if not members:raise PolicyUnavailable('Anggota kiriman belum tersedia.')
    from app.models import OutgoingItem
    groups={m.kiriman_id for m in members};ids={m.id for m in members}
    if len(groups)!=1 or len(ids)!=len(members):raise PolicyUnavailable('Identitas kiriman tidak konsisten.')
    group=groups.pop();selected_id=min(ids)
    if group is None and len(ids)!=1:raise PolicyUnavailable('Perintah tidak memiliki satu induk kanonis.')
    namespace='kiriman' if group is not None else 'outgoing_record';ident=group if group is not None else selected_id
    co,snapshot=await read(db,namespace,ident,'outgoing')
    values=stored_weights if stored_weights is not None else list(await db.scalars(select(OutgoingItem.berat_kg).where(OutgoingItem.outgoing_record_id.in_([m.id for m in members])).order_by(OutgoingItem.id)))
    # These are canonical stored numeric values, not float totals or planned load.
    if any(v is None for v in values):raise PolicyUnavailable('Bobot muatan tersimpan belum lengkap.')
    context={'company':co,'namespace':namespace,'process_id':ident,'selected_record':selected_id,'group_id':group,
             'members':[{'record_id':m.id,'kiriman_id':m.kiriman_id} for m in members]}
    return await requirement({'context':context,'snapshot':snapshot,'weights':[format(v,'f') for v in values],'linked':linked})
