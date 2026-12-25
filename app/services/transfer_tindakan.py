"""Read contract for Transfer. Writers remain the authority at commit time."""
import json
from decimal import Decimal

ACTIVE=('diminta','disetujui','dikirim')
ENDED=('selesai','ditolak','gugur')
D=lambda x:Decimal(str(x or 0))


def lengkapi(data):
    admin=bool(data['admin'])
    for r in data['permintaan']:
        active=r['status'] in ACTIVE;ended=r['status'] in ENDED
        phase=r['status']
        if active and D(r['perjalanan_kg'])>0 and not D(r['selesai_kg']):phase='menunggu_penyelesaian'
        elif r['status']=='disetujui':phase='sebagian' if D(r['selesai_kg'])>0 else 'siap'
        elif r['status']=='dikirim':phase='sebagian'
        elif r['status'] in ('selesai','gugur') and D(r['disetujui'])>0 and D(r['sisa'])>0:phase='ditutup'
        primary=('setujui' if admin and r['status']=='diminta' and D(r['bebas'])>0 else
                 'kirim' if r.get('boleh_catat',data['boleh_kirim']) and r['status'] in ('disetujui','dikirim') and D(r['sisa'])>0 and (r['id']>0 or D(r['bebas'])>0) else '')
        if ended:next_step='Tidak ada pelaksanaan lanjutan. Keputusan tersimpan di detail.'
        elif r['status']=='diminta':
            next_step=('Periksa jumlah dan tujuan, lalu setujui permintaan.' if D(r['bebas'])>0 else 'Periksa ketersediaan sumber atau keputusan permintaan di detail.') if admin else 'Menunggu Admin memeriksa permintaan.'
        else:
            parts=[]
            if D(r['perjalanan_kg'])>0:
                difference=r.get('perjalanan_perlu_admin',False) or any(j['status']=='menunggu_admin' and any(i.get('permintaan_id')==r['id'] for i in j['items']) for j in data['pengiriman'])
                parts.append(('Periksa selisih perjalanan lama melalui detail.' if admin else 'Menunggu Admin memeriksa selisih perjalanan lama.') if difference else ('Periksa penyelesaian perjalanan lama.' if admin else 'Menunggu penyelesaian perjalanan lama.'))
            if active and D(r['sisa'])>0:
                parts.append('Catat jumlah aktual setelah barang dipindahkan.' if primary=='kirim' else 'Ketersediaan sumber perlu diperiksa Admin.' if r.get('boleh_catat',data['boleh_kirim']) else 'Menunggu operator gudang asal mencatat pelaksanaan.')
            next_step=' '.join(parts) or ('Admin perlu memeriksa penyelesaian catatan ini.' if active else 'Periksa status pada detail.')
        r['workflow']=dict(active=active,ended=ended,phase=phase,primary_action=primary,next_step=next_step,
            group_key=json.dumps([r.get('asal_id'),r.get('tujuan_id') or data.get('gudang_tujuan',{}).get('id'),r.get('silo_id'),r.get('pemilik_kunci')],separators=(',',':')),
            allowed_actions=([primary] if primary else [])+(['tolak'] if admin and r['status']=='diminta' else [])+
                (['tutup-sisa'] if admin and r['status'] in ('disetujui','dikirim') and D(r['sisa'])>0 else [])+
                (['koreksi'] if admin and (r['status']=='diminta' or D(r['disetujui'])>0) else []))
    for j in data['pengiriman']:
        for item in j['items']:
            item['can_correct']=bool(admin and not j['pakai_kendaraan'] and (item.get('id',0)<0 or j['status']=='selesai' and D(item.get('berat_kg'))>0))
        j['allowed_actions']=(['terima-selisih'] if admin and j['status']=='menunggu_admin' else [])+(['batal'] if admin and j['status']=='dalam_perjalanan' and (not j.get('tiket_id') or data.get('pesan_mandiri')) else [])
    return data
