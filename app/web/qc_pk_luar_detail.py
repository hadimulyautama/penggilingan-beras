"""One exact internal read surface; canonical Native remains the complete fallback."""
from fastapi import APIRouter,Depends,HTTPException,Request
from app.web.security import butuh_akun
router=APIRouter()
@router.get('/riwayat-qc/pk-luar/{referensi}')
async def halaman(request:Request,referensi:str,akun=Depends(butuh_akun)):
 from app.web.portal.scope import is_customer_read
 from app.web.layar_riwayat import halaman_riwayat_qc
 from app.web.qc_bertahap import boleh
 from app.web.qc_detail_bertahap import memakai,kerangka
 from app.web import qc_pk_luar_detail_rust
 if is_customer_read(request):return await halaman_riwayat_qc(request,'pk-luar',akun,referensi)
 if not await boleh(akun.user,'pk-luar'):raise HTTPException(403,'Riwayat QC ini tidak tersedia untuk peran Anda.')
 if memakai(request,'pk-luar'):return await kerangka(request,akun,'pk-luar',referensi)
 data=await qc_pk_luar_detail_rust.baca(request,referensi)
 if data is not None:return await qc_pk_luar_detail_rust.render(request,data)
 return await halaman_riwayat_qc(request,'pk-luar',akun,referensi)
