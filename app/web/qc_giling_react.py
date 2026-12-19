"""React owns the existing read-only fragments; canonical SSR stays the fallback."""
import os
def siapkan(request,name,ctx):
 from app.web.portal.scope import is_customer_read
 if os.environ.get('PADIFLOW_QC_GILING_REACT','1')!='1' or request.method!='GET' or name!='riwayat_qc_detail.html' or ctx.get('jenis')!='pk-hasil-giling' or is_customer_read(request):return
 context=ctx.get('PINDAH_KONTEKS')
 if isinstance(context,str) and context and ctx.get('k',{}).get('rounds'):ctx['QC_GILING_CONTEXT']=context
