"""One exact internal read surface; canonical Native remains the complete fallback."""
from fastapi import APIRouter,Depends,HTTPException,Request
from app.web.security import butuh_akun
router=APIRouter()
@router.get('/riwayat-qc/pk-hasil-giling/{referensi}')
async def halaman(request:Request,referensi:str,akun=Depends(butuh_akun)):
 from app.web.portal.scope import is_customer_read
 from app.web.layar_riwayat import halaman_riwayat_qc
 from app.web.qc_bertahap import boleh
 from app.web.qc_detail_bertahap import memakai,kerangka
 from app.web import qc_giling_detail_rust
 if is_customer_read(request):return await halaman_riwayat_qc(request,'pk-hasil-giling',akun,referensi)
 if not await boleh(akun.user,'pk-hasil-giling'):raise HTTPException(403,'Riwayat QC ini tidak tersedia untuk peran Anda.')
 if memakai(request,'pk-hasil-giling'):return await kerangka(request,akun,'pk-hasil-giling',referensi)
 data=await qc_giling_detail_rust.baca(request,referensi)
 if data is not None:return await qc_giling_detail_rust.render(request,data)
 return await halaman_riwayat_qc(request,'pk-hasil-giling',akun,referensi)
