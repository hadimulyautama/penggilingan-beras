"""Tampilkan pembanding dan catatan tiket, tanpa menyimpulkan penyelesaian."""
from bs4 import BeautifulSoup


def tampilkan(content, ctx, env):
    request=ctx.get('request')
    timbang=ctx.get('timbang')
    if not request or not request.url.path.startswith('/barang-masuk/') or not timbang:
        return content
    # Semua nilai telah dibaca dan dibatasi oleh pembaca penerimaan. Status
    # kontrol timbang bukan status kasus, dan catatan bukan bukti pelunasan.
    acuan=timbang.get('berat_acuan_kg')
    ada_acuan=acuan is not None and acuan>0
    if not ada_acuan and not any(timbang.get(k) for k in ('catatan','keterangan')):
        return content
    s=BeautifulSoup(content,'html.parser')
    root=s.select_one('.penerimaan-detail')
    if not root:return content
    block=BeautifulSoup(env.get_template('portal/_catatan_bobot.html').render(
        timbang=timbang,tiket=ctx.get('tiket'),ada_acuan=ada_acuan),'html.parser').section
    header=root.select_one('.penerimaan-kepala')
    if header:header.insert_after(block)
    return str(s)
