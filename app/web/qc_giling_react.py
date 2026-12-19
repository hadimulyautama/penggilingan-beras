"""React owns the existing read-only fragments; canonical SSR stays the fallback."""
import os
def siapkan(request,name,ctx):
 from app.web.portal.scope import is_customer_read
 if request.method!='GET' or name!='riwayat_qc_detail.html' or is_customer_read(request):return
 jenis=ctx.get('jenis')
 if jenis not in ('pk-hasil-giling','pk-luar'):return
 flag={'pk-hasil-giling':'PADIFLOW_QC_GILING_REACT','pk-luar':'PADIFLOW_QC_PK_LUAR_REACT'}[jenis]
 if os.environ.get(flag,'1')!='1':return
 context=ctx.get('PINDAH_KONTEKS')
 if isinstance(context,str) and context and ctx.get('k',{}).get('rounds'):ctx['QC_GILING_CONTEXT']=context
