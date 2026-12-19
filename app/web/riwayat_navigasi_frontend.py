"""Loader transisi komponen React; template paket bersama tidak disunting."""
import hashlib,os
from pathlib import Path
from jinja2 import BaseLoader
from starlette.staticfiles import StaticFiles

def pasang(app):
    navigation=os.environ.get("PADIFLOW_RIWAYAT_REACT","0")=="1"
    from app.web.qc_sosoh_react import aktif as qc_aktif
    from app.web.qc_gabah_kering_react import aktif as dry_aktif
    pk_list=os.environ.get("PADIFLOW_QC_PK_LUAR_LIST_REACT","1")=="1"
    if not navigation and not qc_aktif() and not dry_aktif() and not pk_list:return
    from app.web.tampilan import templates
    dist=Path(os.environ.get("PADIFLOW_RIWAYAT_REACT_DIST",str(Path(__file__).resolve().parents[2]/"frontend/riwayat-navigasi/dist")))
    asset=dist/"riwayat-nav.js"
    if not asset.is_file():raise RuntimeError("Build React Riwayat belum tersedia")
    version=hashlib.sha256(asset.read_bytes()).hexdigest()[:16]
    base=templates.env.loader
    class NavigationLoader(BaseLoader):
        def get_source(self,environment,template):
            source,name,uptodate=base.get_source(environment,template)
            if template=="_riwayat_jeda.html" and (os.environ.get("PADIFLOW_RIWAYAT_JEDA_REACT","0")=="1" or os.environ.get("PADIFLOW_RIWAYAT_JEDA_SOSOH_REACT","0")=="1" or os.environ.get("PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_REACT","0")=="1"):
                source=source.replace('aria-label="Riwayat jeda proses"', 'aria-label="Riwayat jeda proses" {% if request.state.jeda_rest_url %}data-jeda-rest="{{ request.state.jeda_rest_url }}" data-jeda-seed="{{ riwayat | tojson | forceescape }}"{% endif %}',1)
            if template=="base.html":
                # App bootstrap stays outside the native content markers.
                # Progressive data keeps its existing script whitelist intact.
                head,closing,tail=source.rpartition("</body>")
                if not closing:raise RuntimeError("Batas dokumen React tidak tersedia")
                source=head+f'\n<script type="module" data-padi-react data-nav-react="{1 if navigation else 0}" src="/riwayat-ui/riwayat-nav.js?v={version}"></script>\n'+closing+tail
            return source,name,uptodate
    templates.env.loader=NavigationLoader();templates.env.cache.clear()
    app.mount("/riwayat-ui",StaticFiles(directory=dist),name="riwayat-ui")
