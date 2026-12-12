"""Private gate draft: strict source/material/receipt guards, no deployment path."""
from pathlib import Path
import argparse, hashlib, json, math, os, re, subprocess, sys
BASE = '9bb80663a35eee52c4a1d5be97582e08d5edd2b0'
BUNDLE = 'frontend/riwayat-navigasi/dist/riwayat-nav.js'
ROOT = Path(__file__).resolve().parents[2]
class Stop(RuntimeError): pass
def require(ok, code):
    if not ok: raise Stop(code)
def load(p): return json.loads(Path(p).read_text())
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def git(root,*args): return subprocess.check_output(['git','-C',str(root),*args],text=True).strip()
def pinned(value): return bool(re.fullmatch(r'[a-z0-9./:_-]+@sha256:[0-9a-f]{64}',value))
def validate_pins(p):
    require(set(p['materials'])=={'node','rust','python','postgres','buildkit'},'MATERIAL_SET')
    require(all(pinned(x) for x in p['materials'].values()),'MUTABLE_OR_INVALID_IMAGE')
    require(p['platform']=='linux/amd64' and p['source_base']==BASE,'BASE_PLATFORM')
    require(all(re.fullmatch(r'actions/[a-z-]+@[0-9a-f]{40}',x) for x in p['actions'].values()),'UNPINNED_ACTION')
def verify_overlay(root,manifest):
    require(manifest['base']==BASE and len(manifest['code'])==63 and BUNDLE in manifest['code'],'OVERLAY63_BUNDLE_REQUIRED')
    root=Path(root).resolve()
    for name,expected in manifest['code'].items():
        rel=Path(name);require(not rel.is_absolute() and '..' not in rel.parts,'UNSAFE_CODE_PATH')
        p=root/rel;require(p.is_file() and not p.is_symlink() and root in p.resolve().parents,'MISSING_OR_LINKED_CODE')
        require(sha(p)==expected,'SOURCE_HASH_MISMATCH:'+name)
def preflight(base,candidate,metadata):
    require(git(base,'rev-parse','HEAD')==BASE,'EXACT_BASE_NOT_CHECKED_OUT')
    require(metadata['event']=='workflow_dispatch' and metadata['repository']=='hadimulyautama/penggilingan-beras','EVENT_REPOSITORY')
    require(metadata['ref'].startswith('refs/heads/codex/padiflow-giling-sosoh-gate-'),'WRONG_SCOPE_BRANCH')
    require(bool(re.fullmatch('[0-9a-f]{40}',metadata['sha'])),'INVALID_EVENT_SHA')
    require(git(candidate,'rev-parse','HEAD')==metadata['sha'],'CANDIDATE_EVENT_SHA')
    require(git(candidate,'rev-parse','refs/remotes/origin/main')==BASE,'OFFICIAL_MAIN_ADVANCED_RECONCILE')
    require(not git(base,'status','--porcelain') and not git(candidate,'status','--porcelain'),'DIRTY_SOURCE')
    verify_overlay(candidate,load(ROOT/'gate/overlay63.json'))
    required=set(load(ROOT/'gate/overlay63.json')['code'])|{'Dockerfile'};tracked=set(git(candidate,'ls-files',*sorted(required)).splitlines());require(tracked==required,'UNTRACKED_OVERLAY_OR_BUNDLE')
    contract=load(ROOT/'gate/adapter-contract.json')
    for name,expected in load(ROOT/'gate/protected28.json').items():
        require(sha(Path(base)/name)==expected,'PROVIDER_BASE_DRIFT:'+name)
        wanted=contract['production_root_sha256'] if name=='Dockerfile' else expected
        require(sha(Path(candidate)/name)==wanted,'CANDIDATE_ROOT_DRIFT' if name=='Dockerfile' else 'PROVIDER_CANDIDATE_DRIFT:'+name)
    for name,expected in contract['source_config_files'].items():
        require(sha(Path(base)/name)==expected and sha(Path(candidate)/name)==expected,'BUILD_CONFIG_SOURCE_DRIFT')
    allowed=set(load(ROOT/'gate/publication-files.json')['paths'])
    changed=git(candidate,'diff','--name-only',BASE,metadata['sha']).splitlines()
    require(all(n in allowed for n in changed),'UNEXPECTED_PUBLIC_DELTA')
    require(not any(Path(base).glob('.env')),'TRACKED_OR_LOCAL_ENV_FILE')
    validate_pins(load(ROOT/'gate/materials.json'))
    return metadata['sha']
def recipe(base_docker,candidate_docker,pins,manifest):
    # The candidate build consumes these exact root Dockerfile bytes, not an overlay substitute.
    validate_pins(pins)
    require(hashlib.sha256(base_docker.encode()).hexdigest()==load(ROOT/'gate/protected28.json')['Dockerfile'],'BASE_DOCKER_DRIFT')
    spec=load(ROOT/'gate/adapter-contract.json')
    require(hashlib.sha256(candidate_docker.encode()).hexdigest()==spec['production_root_sha256'],'PRODUCTION_ROOT_HASH')
    require(all(pins['materials'][kind] in candidate_docker for kind in ('rust','node','python')),'PRODUCTION_MATERIALS')
    require('pf_baseline_source' not in candidate_docker and 'PADIFLOW_RUNTIME_IMAGE' not in candidate_docker,'PRODUCTION_EXTERNAL_CONTEXT')
    require(manifest['code'][BUNDLE] in candidate_docker,'PRODUCTION_BUNDLE_GUARD')
    return candidate_docker

def baseline_recipe(base_docker,pins):
    validate_pins(pins)
    require(hashlib.sha256(base_docker.encode()).hexdigest()==load(ROOT/'gate/protected28.json')['Dockerfile'],'BASE_DOCKER_DRIFT')
    require(base_docker.count('FROM python:3.11-slim')==1,'BASE_RUNTIME_STAGE')
    return base_docker.replace('FROM python:3.11-slim','FROM '+pins['materials']['python']+' AS pf_native_runtime')

def percentile95(samples):
    require(len(samples)>=120 and all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in samples),'INVALID_OR_SMALL_LATENCY_SAMPLE')
    return sorted(samples)[math.ceil(.95*len(samples))-1]
def verify_receipts(d):
    require(set(d)=={'source','images','functional','performance','cleanup'},'RECEIPT_FIELDS')
    require(d['source']['base']==BASE and d['source']['code63_verified'] and d['source']['provider27_unchanged'] and d['source']['baseline_root_verified'] and d['source']['candidate_root_sha256']==load(ROOT/'gate/adapter-contract.json')['production_root_sha256'],'RECEIPT_SOURCE')
    for kind in ('baseline','candidate'):
        i=d['images'][kind]
        require(re.fullmatch(r'sha256:[0-9a-f]{64}',i['manifest']) and re.fullmatch(r'sha256:[0-9a-f]{64}',i['config']),'IMAGE_IDENTITIES')
        require(i['all_oci_blobs_verified'] and i['loaded_container_config_matches'],'MISSING_RUNTIME_BYTES')
    f=d['functional'];require(f['tenants']==[141,142] and f['web_workers']==4,'TENANT_WORKERS')
    for key in ['startup','default_off','enabled','permissions','foreign_scope_denied','missing_reader_503','rollback','private_readiness','shutdown','business_fingerprints_unchanged','canonical_urls']:
        require(f.get(key) is True,'FUNCTIONAL_'+key.upper())
    p=d['performance'];require(p['server_version'].startswith('18.6'),'WRONG_TARGET_PG')
    require(p['accepted_representative_profile'] is True,'PROFILE_NOT_ACCEPTED')
    require(p['stats_key']==['userid','dbid','toplevel','queryid'],'INVALID_SQL_STATS_KEY')
    require(p['plans_exact_bound_queries'] and p['cpu_cgroup_units'] and p['memory_peak_cgroup_bytes'] and p['connections_peak']>=1,'PERF_EVIDENCE_MISSING')
    for kind in ('giling','sosoh'):require(percentile95(p['public_rest_ms'][kind])<=200,'PUBLIC_API_P95_TARGET')
    require(p['dom_shell_measured'] is True and p['dom_shell_ms']<=250,'RELEASE_HOLD_COLD_SHELL')
    c=d['cleanup'];require(c['owned_resource_ids_only'] and c['remaining_owned_resources']==0 and c['private_inputs_removed'],'CLEANUP_NOT_COMPLETE')
    return 'GATE_PASS_NO_DEPLOY_AUTHORIZATION'
def validate_adapter_files(candidate,spec):
    expected={'tools/gs_gate/gate.py','tools/gs_gate/oci_probe.py','tools/gs_gate/qa_probe.py','tools/gs_gate/fixture_seed.py','gate/read-profile.json','gate/materials.json','gate/overlay63.json','gate/protected28.json','gate/publication-files.json','Dockerfile'}
    require(set(spec['code_files'])==expected,'ADAPTER_SEAL_FILESET')
    root=Path(candidate).resolve()
    for rel,wanted in spec['code_files'].items():
        p=root/rel;require(p.is_file() and not p.is_symlink() and root in p.resolve().parents,'ADAPTER_SEAL_PATH')
        require(sha(p)==wanted,'ADAPTER_OR_PROFILE_HASH')
def main():
    ap=argparse.ArgumentParser();ap.add_argument('command',choices=['preflight','recipe','execute','verify','cleanup']);ap.add_argument('--base');ap.add_argument('--candidate');ap.add_argument('--out',required=True);args=ap.parse_args()
    out=Path(args.out);out.mkdir(mode=0o700,parents=True,exist_ok=True)
    try:
        if args.command in ('preflight','execute'):
            meta={'event':os.environ.get('GITHUB_EVENT_NAME',''),'repository':os.environ.get('GITHUB_REPOSITORY',''),'ref':os.environ.get('GITHUB_REF',''),'sha':os.environ.get('GITHUB_SHA','')}
            preflight(args.base,args.candidate,meta)
        if args.command=='recipe':
            value=recipe((Path(args.base)/'Dockerfile').read_text(),(Path(args.candidate)/'Dockerfile').read_text(),load(ROOT/'gate/materials.json'),load(ROOT/'gate/overlay63.json'))
            (out/'Gate.Dockerfile').write_text(value)
        elif args.command=='execute':
            spec=load(ROOT/'gate/adapter-contract.json');driver=Path(args.candidate)/spec['driver']
            require(spec['implementation_status']=='IMPLEMENTED_UNIT_REVIEWED_RUNTIME_UNVERIFIED' and spec['driver_sha256'] and driver.is_file(),'IMAGE_PROBE_ADAPTER_NOT_REVIEWED_STOP')
            require(sha(driver)==spec['driver_sha256'],'IMAGE_ADAPTER_HASH')
            validate_adapter_files(args.candidate,spec)
            subprocess.run([sys.executable,str(driver),'--base',args.base,'--candidate',args.candidate,'--out',str(out)],check=True,timeout=2100)
            receipt=load(out/'summary.json');require(receipt.get('engineering_status')=='PASS_IMAGE_FUNCTIONAL_DELTA' and receipt.get('cleanup',{}).get('remaining_owned_resources')==0 and receipt.get('cleanup',{}).get('private_inputs_removed') is True,'IMAGE_DELTA_NOT_PROVEN')
        elif args.command=='verify':verify_receipts(load(out/'all-receipts.private.json'))
        elif args.command=='cleanup':
            private=out/'private'
            if private.exists():
                import oci_probe
                oci_probe.validate_output(out)
                require(not private.is_symlink() and (private/'OWNER').is_file(),'CLEANUP_OWNER_REQUIRED')
                owner=(private/'OWNER').read_text();require(bool(re.fullmatch('gs-[0-9a-f]{16}',owner)),'CLEANUP_OWNER_FORMAT')
                own=oci_probe.Owned(private,owner,oci_probe.CLI(private/'docker-config'));result=own.cleanup()
                require(not result['errors'],'OWNED_CLEANUP_NOT_PROVEN')
                import shutil
                shutil.rmtree(private);result['private_inputs_removed']=True
                (out/'cleanup.json').write_text(json.dumps(result)+'\n')
            elif not (out/'cleanup.json').exists():
                (out/'cleanup.json').write_text(json.dumps({'created_resources':False,'remaining_owned_resources':0,'scope':'no adapter resource state created'})+'\n')
        if args.command not in ('cleanup','execute'):
            (out/'summary.json').write_text(json.dumps({'phase':args.command,'result':'PASS','deploy_authorized':False})+'\n')
    except (Stop,subprocess.SubprocessError,OSError,KeyError,ValueError,RuntimeError) as e:
        # No raw command logs/env/request bodies in public artifacts.
        code=str(e) if isinstance(e,Stop) else type(e).__name__
        summary_path=out/'summary.json'
        try:existing=load(summary_path) if summary_path.exists() else {}
        except (ValueError,OSError):existing={}
        if type(existing) is dict and 'engineering_status' in existing:
            existing['engineering_status']='STOP';existing['outer_error']={'phase':args.command,'reason':code};existing['deploy_authorized']=False
        else:existing={'phase':args.command,'result':'STOP','reason':code,'deploy_authorized':False}
        summary_path.write_text(json.dumps(existing)+'\n');print('STOP:'+code);return 2
    return 0
if __name__=='__main__':raise SystemExit(main())
