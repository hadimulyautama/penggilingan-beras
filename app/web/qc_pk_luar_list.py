"""Literal list and picker routes; permissions and complete Native fallback remain canonical."""
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import JSONResponse
from app.web.security import butuh_akun
from app.web.api import pengguna_aksi
from app.web import qc_pk_luar_list_rust as bridge
router=APIRouter()
@router.get('/riwayat-qc/pk-luar')
async def halaman(request:Request,akun=Depends(butuh_akun)):
 from app.web.portal.scope import is_customer_read
 from app.web.qc_bertahap import boleh,memakai,kerangka
 from app.web.layar_riwayat import halaman_riwayat_qc
 if is_customer_read(request):return await halaman_riwayat_qc(request,'pk-luar',akun,None)
 if not await boleh(akun.user,'pk-luar'):raise HTTPException(403,'Riwayat QC ini tidak tersedia untuk peran Anda.')
 if memakai(request,'qc-pk-luar'):
  response=await kerangka(request,akun,'qc-pk-luar')
  # Same canonical GET form destination supplies complete SSR when scripting is off.
  response.body=response.body.replace(b'</head>',b'<noscript><meta http-equiv="refresh" content="0;url=/riwayat-qc/pk-luar?batas=20"></noscript></head>',1)
  response.headers['content-length']=str(len(response.body));return response
 data=await bridge.baca(request,'list')
 if data is not None:return await bridge.render(request,data)
 return await halaman_riwayat_qc(request,'pk-luar',akun,None)
@router.get('/api/actions/pk-luar-qc')
async def pilihan(request:Request,user=Depends(pengguna_aksi)):
 from app.web import api
 api._require(api.can_see_financials(user));await api._wajib_mutu()
 data=await bridge.baca(request,'picker',user)
 if data is None:return await api.pk_luar_qc(user)
 return JSONResponse(data,headers={'X-PadiFlow-QC-PK-Luar-Picker':'laravel-rust','Cache-Control':'private, no-store'})
