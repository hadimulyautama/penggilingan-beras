from pathlib import Path
import os,sys
common_source=Path(__file__).resolve().parents[1]/"rust_acuan"
if os.environ.get('UJI_LINI_NATIVE_BASELINE')=='1':
 assert os.environ.get('UJI_LINI_DIAG')=='1','Baseline control is diagnostic only'
 common_source=Path(os.environ['UJI_PF_SOURCE']).resolve()/'scripts/rust_acuan'
 assert common_source.is_dir()
sys.path.insert(0,str(common_source))
from common import *
