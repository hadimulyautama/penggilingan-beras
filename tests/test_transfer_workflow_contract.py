from app.services.transfer_tindakan import lengkapi

def state(*,admin=False,status='diminta',free='10',remaining='0',done='0',travel='0',can_record=False,identifier=-1):
 r=dict(id=identifier,status=status,bebas=free,sisa=remaining,selesai_kg=done,perjalanan_kg=travel,disetujui='10' if status!='diminta' else '0',boleh_catat=can_record)
 return lengkapi(dict(admin=admin,boleh_kirim=admin,permintaan=[r],pengiriman=[]))['permintaan'][0]['workflow']

def test_admin_approves_operator_waits_without_execution():
 a=state(admin=True);o=state();assert a['primary_action']=='setujui' and 'tolak' in a['allowed_actions'];assert 'kirim' not in a['allowed_actions'] and not o['allowed_actions'];assert 'Menunggu Admin' in o['next_step']

def test_source_executes_receiver_waits():
 a=state(status='disetujui',remaining='5',can_record=True);o=state(status='disetujui',remaining='5');assert a['phase']=='siap' and a['primary_action']=='kirim';assert not o['primary_action'] and 'operator gudang asal' in o['next_step']

def test_legacy_transit_is_not_complete():
 a=state(status='disetujui',travel='10',identifier=1);assert a['phase']=='menunggu_penyelesaian' and a['active'] and not a['ended'] and not a['primary_action']

def test_closed_remainder_has_no_execution():
 a=state(admin=True,status='selesai',remaining='3',done='7');assert a['phase']=='ditutup' and a['ended'] and not a['active'];assert not a['primary_action'] and 'koreksi' in a['allowed_actions']
