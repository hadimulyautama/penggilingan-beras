"""Parameter tampilan daftar; tanpa pembacaan atau mutasi bisnis."""
UKURAN=(10,20,50,100)
def ukuran(nilai=None):
    try:n=int(nilai)
    except (ValueError,TypeError):return 20
    return n if n in UKURAN else 20

def nomor(nilai=None):
    try:return max(1,int(nilai))
    except (ValueError,TypeError):return 1

def metadata(request):
    from app.web.halaman_bertahap import penanda_konteks
    from hmu_tampilan import CAP_ASET
    return dict(konteks=penanda_konteks(request,request.state.akun),cap=CAP_ASET)
