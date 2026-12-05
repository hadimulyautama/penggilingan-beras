"""Always-step cleanup on the disposable official runner, never on the Mac."""
import json,os,re,shutil,subprocess,sys,time
from pathlib import Path
from serial_runner import BASELINE,CANDIDATE

def validate(identity):
    owner=identity.get('owner','')
    assert re.fullmatch(r'g1-serial-[a-f0-9]{12}',owner),'UNOWNED_NAMESPACE'
    assert identity.get('synthetic_only') is True,'NOT_SYNTHETIC'
    assert identity.get('commits')==dict(A=BASELINE,B=CANDIDATE),'SOURCE_MISMATCH'
    return owner

def assert_owned(meta,owner):
    labels=meta.get('Config',{}).get('Labels',meta.get('Labels',{})) or {}
    assert labels.get('hmu.rehearsal.owner')==owner,'FOREIGN_RESOURCE'

def cleanup(out):
    assert sys.platform=='linux' and os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('RUNNER_OS')=='Linux','OFFICIAL_GITHUB_ONLY'
    assert out.resolve()==(Path(os.environ['GITHUB_WORKSPACE'])/'bukti-native').resolve(),'OUTPUT_SCOPE'
    if not (out/'OWNERSHIP.json').is_file():
        return dict(status='NO_OWNERSHIP_NO_ACTION',verified=False,reason='No admitted fixture ownership receipt; do not infer namespace or delete unrelated resources')
    owner=validate(json.loads((out/'OWNERSHIP.json').read_text()))
    deadline=time.monotonic()+35
    def command(args,check=True):
        remaining=deadline-time.monotonic();assert remaining>0,'CLEANUP_DEADLINE'
        p=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=min(8,remaining))
        assert not check or p.returncode==0,'DOCKER_CLEANUP_FAILED'
        return p
    label='hmu.rehearsal.owner='+owner
    ids=command(['ps','-aq','--filter','label='+label]).stdout.split()
    for cid in ids:
        meta=json.loads(command(['inspect',cid]).stdout)[0];assert_owned(meta,owner)
        assert meta['Name'].lstrip('/').startswith(owner+'-'),'FOREIGN_CONTAINER_NAME'
        command(['rm','-f',cid])
    for kind,name in [('volume',owner+'-data'),('network',owner+'-net')]:
        p=command([kind,'inspect',name],False)
        if p.returncode==0:
            assert_owned(json.loads(p.stdout)[0],owner);command([kind,'rm',name])
    for label_name in ('A','B'):
        command(['image','rm',owner+':'+label_name],False)
    private=out/'private'
    if private.exists():
        assert not private.is_symlink() and private.resolve().parent==out.resolve(),'PRIVATE_PATH_SCOPE'
        shutil.rmtree(private)
    remaining=command(['ps','-aq','--filter','label='+label]).stdout.split()
    assert not remaining,'OWNED_CONTAINERS_REMAIN'
    return dict(status='PASS_ALWAYS_OWNED_CLEANUP',verified=True,owner=owner,remaining_containers=remaining,private_files_removed=not private.exists(),elapsed_limit_seconds=35)

if __name__=='__main__':
    out=Path(sys.argv[1]);result=None
    try:result=cleanup(out)
    except BaseException as e:
        result=dict(status='CLEANUP_UNCERTAIN',verified=False,error=type(e).__name__+': '+str(e));raise
    finally:
        if out.is_dir() and result is not None:(out/'FINAL-CLEANUP.json').write_text(json.dumps(result,indent=2))
        if result is not None:print(json.dumps(result))
