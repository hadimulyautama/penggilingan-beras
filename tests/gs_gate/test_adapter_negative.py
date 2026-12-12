"""New delta tests; fake OCI/Docker only, never connects to a daemon/network."""
from pathlib import Path
import sys,unittest,tempfile,json,hashlib,tarfile,io,subprocess,copy
from unittest.mock import patch
R=next(x for x in Path(__file__).resolve().parents if (x/'tools/gs_gate/oci_probe.py').is_file());sys.path.insert(0,str(R/'tools/gs_gate'));import oci_probe as p
OWNER='gs-'+'a'*16
class FakeCLI:
 def __init__(self,rows=None,fail=None):self.rows=rows or {};self.fail=fail;self.calls=[]
 def __call__(self,args,timeout=30):
  self.calls.append(args)
  if self.fail and self.fail(args):raise p.ProbeError('DOCKER_COMMAND_FAILED')
  if args[:1]==['inspect']:
   name=args[-1]
   if name not in self.rows:raise p.ProbeError('DOCKER_COMMAND_FAILED')
   return json.dumps([self.rows[name]])
  return ''
def tarwrite(path,items):
 with tarfile.open(path,'w') as t:
  for name,data,typ in items:
   m=tarfile.TarInfo(name);m.type=typ;m.size=len(data) if typ==tarfile.REGTYPE else 0
   if typ==tarfile.SYMTYPE:m.linkname='../outside'
   t.addfile(m,io.BytesIO(data) if m.size else None)
def oci(path,corrupt=False):
 layer=b'synthetic layer';config=json.dumps({'os':'linux','architecture':'amd64','config':{},'rootfs':{'type':'layers','diff_ids':[p.digest(layer)]}}).encode();ch=p.digest(config)
 manifest=json.dumps({'schemaVersion':2,'config':{'digest':ch,'size':len(config)},'layers':[{'digest':p.digest(layer),'size':len(layer)}]}).encode();mh=p.digest(manifest)
 index=json.dumps({'schemaVersion':2,'manifests':[{'digest':mh,'size':len(manifest),'platform':{'os':'linux','architecture':'amd64'}}]}).encode()
 items=[('oci-layout',b'{"imageLayoutVersion":"1.0.0"}',tarfile.REGTYPE),('index.json',index,tarfile.REGTYPE)]
 for b,h in [(config,ch),(manifest,mh),(b'wrong' if corrupt else layer,p.digest(layer))]:items.append(('blobs/sha256/'+h.split(':')[1],b,tarfile.REGTYPE))
 tarwrite(path,items);return ch
class ArchiveTests(unittest.TestCase):
 def test_valid_oci_and_wrong_blob(self):
  with tempfile.TemporaryDirectory() as td:
   f=Path(td)/'image.tar';cfg=oci(f);self.assertEqual(p.oci_verify(f)['config'],cfg);oci(f,True)
   with self.assertRaisesRegex(p.ProbeError,'OCI_BLOB_HASH'):p.oci_verify(f)
 def test_traversal(self):
  with tempfile.TemporaryDirectory() as td:
   f=Path(td)/'bad.tar';tarwrite(f,[('../escape',b'x',tarfile.REGTYPE)])
   with self.assertRaisesRegex(p.ProbeError,'UNSAFE_ARCHIVE_PATH'):p.oci_verify(f)
 def test_symlink(self):
  with tempfile.TemporaryDirectory() as td:
   f=Path(td)/'bad.tar';tarwrite(f,[('link',b'',tarfile.SYMTYPE)])
   with self.assertRaisesRegex(p.ProbeError,'ARCHIVE_LINK'):p.oci_verify(f)
 def test_duplicate(self):
  with tempfile.TemporaryDirectory() as td:
   f=Path(td)/'bad.tar';tarwrite(f,[('index.json',b'{}',tarfile.REGTYPE)]*2)
   with self.assertRaisesRegex(p.ProbeError,'DUPLICATE'):p.oci_verify(f)
 def test_docker_export_wrong_config(self):
  with tempfile.TemporaryDirectory() as td:
   f=Path(td)/'d.tar';cfg=b'{"rootfs":{"diff_ids":[]}}';c=hashlib.sha256(cfg).hexdigest()+'.json';tarwrite(f,[('manifest.json',json.dumps([{'Config':c,'Layers':[]}]).encode(),tarfile.REGTYPE),(c,cfg,tarfile.REGTYPE)])
   with self.assertRaisesRegex(p.ProbeError,'EXPORT_CONFIG'):p.docker_archive_verify(f,'sha256:'+'0'*64)
 def test_unexpected_docker_file(self):
  with tempfile.TemporaryDirectory() as td:
   f=Path(td)/'d.tar';tarwrite(f,[('unexpected.env',b'not uploaded',tarfile.REGTYPE)])
   with self.assertRaisesRegex(p.ProbeError,'UNEXPECTED_DOCKER'):p.docker_archive_verify(f)
class OwnerTests(unittest.TestCase):
 def owned(self,td,cli):return p.Owned(Path(td),OWNER,cli)
 def record(self,own,kind='container'):
  r=own.reserve(kind,OWNER+'-test');r.update(id='a'*64,created=True);own.save();return r
 def test_foreign_label_never_removed(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI({OWNER+'-test':{'Id':'a'*64,'Config':{'Labels':{p.LABEL:'foreign'}}}});o=self.owned(td,cli);self.record(o);v=o.cleanup();self.assertTrue(v['errors']);self.assertFalse(any(c[0]=='rm' for c in cli.calls))
 def test_replaced_id_never_removed(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI({OWNER+'-test':{'Id':'b'*64,'Config':{'Labels':{p.LABEL:OWNER}}}});o=self.owned(td,cli);self.record(o);self.assertTrue(o.cleanup()['errors']);self.assertFalse(any(c[0]=='rm' for c in cli.calls))
 def test_cleanup_only_label_scoped_inventory(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI({OWNER+'-test':{'Id':'a'*64,'Config':{'Labels':{p.LABEL:OWNER}}}});o=self.owned(td,cli);self.record(o);self.assertFalse(o.cleanup()['errors']);self.assertIn(['rm','-f',OWNER+'-test'],cli.calls)
   for c in cli.calls:
    self.assertNotIn('prune',c)
    if c[0] in ('ps','images') or c[:2]==['network','ls']:self.assertIn('label='+p.LABEL+'='+OWNER,c)
 def test_unsafe_builder_record(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI();o=self.owned(td,cli);o.data['resources']=[{'kind':'builder','name':'default','created':True,'id':None}];v=o.cleanup();self.assertTrue(v['errors']);self.assertFalse(any(c[:2]==['buildx','rm'] for c in cli.calls))
 def test_uncertain_builder_not_deleted(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI();o=self.owned(td,cli);o.reserve('builder',OWNER+'-builder');self.assertTrue(o.cleanup()['errors']);self.assertFalse(any(c[:2]==['buildx','rm'] for c in cli.calls))
 def test_creation_failure_tracked_for_cleanup(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI(fail=lambda a:a[0]=='run');o=self.owned(td,cli)
   with self.assertRaises(p.ProbeError):o.create('container',OWNER+'-test',['run','-d'])
   self.assertEqual(len(o.data['resources']),1);self.assertFalse(o.data['resources'][0]['created'])
 def test_uncertain_container_creation_never_claimed_clean(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI(fail=lambda a:a[0]=='run');o=self.owned(td,cli)
   with self.assertRaises(p.ProbeError):o.create('container',OWNER+'-test',['run','-d'])
   self.assertTrue(o.cleanup()['errors'])
 def test_state_symlink_rejected(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);(root/'outside').write_text('{}');(root/'owned-resources.private.json').symlink_to(root/'outside')
   with self.assertRaisesRegex(p.ProbeError,'STATE_PATH_SYMLINK'):self.owned(td,FakeCLI())
 def test_failed_cleanup_not_private_success(self):
  with tempfile.TemporaryDirectory() as td:
   cli=FakeCLI({OWNER+'-test':{'Id':'a'*64,'Config':{'Labels':{p.LABEL:OWNER}}}},fail=lambda a:a[0]=='rm');o=self.owned(td,cli);self.record(o);self.assertIsNone(o.cleanup()['remaining_owned_resources'])
class FailureTests(unittest.TestCase):
 def test_command_timeout_redacted(self):
  with patch('subprocess.run',side_effect=subprocess.TimeoutExpired(['docker','sensitive'],1)):
   with self.assertRaisesRegex(p.ProbeError,'DOCKER_COMMAND_TIMEOUT'):p.CLI()(['ps'])
 def test_missing_docker_is_a_safe_stop(self):
  with patch('subprocess.run',side_effect=FileNotFoundError('not public')):
   with self.assertRaisesRegex(p.ProbeError,'DOCKER_CLI_UNAVAILABLE'):p.CLI()(['ps'])
 def test_output_cannot_target_arbitrary_directory(self):
  with patch.dict('os.environ',{'GITHUB_RUN_ID':'123','GITHUB_RUN_ATTEMPT':'1','RUNNER_TEMP':'/tmp/owned'},clear=True):
   with self.assertRaisesRegex(p.ProbeError,'OUTPUT_OWNERSHIP_SCOPE'):p.validate_output('/tmp/foreign/gs-gate-123-1')
 def test_failed_command_does_not_emit_stdout_secret(self):
  v=subprocess.CompletedProcess([],1,'synthetic secret','also secret')
  with patch('subprocess.run',return_value=v):
   with self.assertRaisesRegex(p.ProbeError,'^DOCKER_COMMAND_FAILED$'):p.CLI()(['ps'])
 def test_rollback_wrong_commit(self):
  with self.assertRaisesRegex(p.ProbeError,'RUNTIME_KOMIT'):p.assert_runtime({'komit':'0'*40},'baseline','1'*40,{'code':{}},{})
 def test_asset_hash_guard(self):
  with self.assertRaisesRegex(p.ProbeError,'RUNTIME_ASSET'):p.assert_runtime({'komit':'1'*40,'hashes':{p.gate.BUNDLE:'wrong'}},'candidate','1'*40,{'code':{p.gate.BUNDLE:'expected'}},{})
 def test_cold_no_p95_or_target_claim(self):
  d=p.stats([5.]);self.assertEqual(d['n'],1);self.assertIsNone(d['p95_ms']);self.assertFalse(d['target_evaluable'])
 def test_warm_counts_and_quantiles(self):
  d=p.stats(list(range(120)));self.assertEqual(d['p50_ms'],59.5);self.assertEqual(d['p95_ms'],113);self.assertTrue(d['target_evaluable'])
 def test_nonfinite_timing(self):
  with self.assertRaises(p.ProbeError):p.stats([float('nan')])
 def test_failures_propagate_cleanup_and_hold(self):
  for reason in ['PG_STARTUP_TIMEOUT','QA_FIXTURE_OR_PROBE_FAILED','DOCKER_COMMAND_TIMEOUT','MISSING_READER_NOT_FAIL_CLOSED','UNCLEAN_APP_SHUTDOWN','RUNTIME_KOMIT_MISMATCH']:
   with self.subTest(reason=reason),tempfile.TemporaryDirectory() as td:
    class A:
     out=Path(td);report={'source':{},'images':{},'runs':[],'release_status':'HOLD'};cleaned=False
     def execute(self):raise p.ProbeError(reason)
     def cleanup(self):self.cleaned=True;return {'errors':[],'remaining_owned_resources':0,'private_inputs_removed':True}
    a=A()
    with self.assertRaises(p.ProbeError):p.supervise(a)
    self.assertTrue(a.cleaned);v=json.loads((a.out/'summary.json').read_text());self.assertEqual(v['engineering_status'],'STOP');self.assertEqual(v['release_status'],'HOLD')
 def test_false_cleanup_stops_even_after_functional_success(self):
  with tempfile.TemporaryDirectory() as td:
   class A:
    out=Path(td);report={'source':{},'images':{},'runs':[],'release_status':'HOLD'}
    def execute(self):self.report['engineering_status']='PASS_IMAGE_FUNCTIONAL_DELTA'
    def cleanup(self):return {'errors':['uncertain'],'remaining_owned_resources':None,'private_inputs_removed':False}
   with self.assertRaises(p.ProbeError):p.supervise(A())
   self.assertEqual(json.loads((Path(td)/'summary.json').read_text())['engineering_status'],'STOP')
 def test_private_error_detail_not_public(self):
  with tempfile.TemporaryDirectory() as td:
   class A:
    out=Path(td);report={'source':{},'images':{},'runs':[],'release_status':'HOLD'}
    def execute(self):raise p.ProbeError('synthetic-password-not-public')
    def cleanup(self):return {'errors':[],'remaining_owned_resources':0,'private_inputs_removed':True}
   with self.assertRaises(p.ProbeError):p.supervise(A())
   self.assertNotIn('synthetic-password',(Path(td)/'summary.json').read_text())
class PreflightDeltaTests(unittest.TestCase):
 def preflight(self,changed,tracked):
  with tempfile.TemporaryDirectory() as td:
   base=Path(td)/'base';candidate=Path(td)/'candidate';base.mkdir();candidate.mkdir();meta={'event':'workflow_dispatch','repository':'hadimulyautama/penggilingan-beras','ref':'refs/heads/codex/padiflow-giling-sosoh-gate-test','sha':'1'*40}
   def git(root,*args):
    if args[0]=='rev-parse':return p.gate.BASE if root==base or args[1]=='refs/remotes/origin/main' else '1'*40
    if args[0]=='status':return ''
    if args[0]=='ls-files':return '\n'.join(tracked)
    if args[0]=='diff':return changed
    raise AssertionError(args)
   hashes=p.gate.load(R/'gate/protected28.json')
   def sha(path):
    spec=p.gate.load(R/'gate/adapter-contract.json')
    if path==candidate/'Dockerfile':return spec['production_root_sha256']
    for name,h in spec['source_config_files'].items():
     if str(path).endswith('/'+name):return h
    return next(h for name,h in hashes.items() if str(path).endswith('/'+name))
   with patch.object(p.gate,'git',side_effect=git),patch.object(p.gate,'sha',side_effect=sha),patch.object(p.gate,'verify_overlay',return_value=None):p.gate.preflight(base,candidate,meta)
 def test_untracked_ignored_bundle_stops(self):
  tracked=(set(p.gate.load(R/'gate/overlay63.json')['code'])|{'Dockerfile'})-{p.gate.BUNDLE}
  with self.assertRaisesRegex(p.gate.Stop,'UNTRACKED_OVERLAY'):self.preflight('',tracked)
 def test_no_wildcard_gate_directory_allowlist(self):
  tracked=set(p.gate.load(R/'gate/overlay63.json')['code'])|{'Dockerfile'}
  with self.assertRaisesRegex(p.gate.Stop,'UNEXPECTED_PUBLIC_DELTA'):self.preflight('tools/gs_gate/accidental-secret.env',tracked)
class RuntimeGuardTests(unittest.TestCase):
 def test_wrong_PG_stops_before_seed(self):
  for value in ['17.12','18.60','19.0']:
   with self.subTest(value=value),self.assertRaisesRegex(p.ProbeError,'WRONG_TARGET_PG_BEFORE_SEED'):p.require_pg_target(value)
  p.require_pg_target('18.6 (Debian synthetic)')
 def test_nonzero_shutdown_cannot_be_called_clean(self):
  a=p.Adapter.__new__(p.Adapter);a.cli=FakeCLI()
  class Own:
   def inspect(self,rec):return {'State':{'Running':False,'ExitCode':137}}
  a.owned=Own()
  with self.assertRaisesRegex(p.ProbeError,'UNCLEAN_APP_SHUTDOWN'):a.stop_app({'name':OWNER+'-app'})
 def test_partial_worker_startup_rejected(self):
  a=p.Adapter.__new__(p.Adapter);a.cli=lambda args:json.dumps({'official':4,'riwayat':3,'unique_ports':True,'unsigned_ready_denied':True})
  with self.assertRaisesRegex(p.ProbeError,'READER_COEXISTENCE'):a.reader_checks({'name':OWNER+'-app'},True)
 def test_failed_seed_container_cannot_produce_fixture_success(self):
  a=p.Adapter.__new__(p.Adapter);a.cfg=Path('/tmp/synthetic.json');a.qa_env={};a.pg={'name':OWNER+'-pg'};a.images={'qa':OWNER+'-qa:local'};a.private=Path('/tmp/never-read')
  a.run_container=lambda *args,**kwargs:{'name':OWNER+'-qa'};a.cli=lambda args,timeout:'1'
  with self.assertRaisesRegex(p.ProbeError,'QA_FIXTURE_OR_PROBE_FAILED'):a.qa('seed')
class OuterSummaryTests(unittest.TestCase):
 def test_outer_failure_preserves_child_image_evidence(self):
  with tempfile.TemporaryDirectory() as td:
   out=Path(td);(out/'summary.json').write_text(json.dumps({'engineering_status':'STOP','release_status':'HOLD','images':{'candidate':{'manifest':'synthetic-digest'}},'reason':'PG_STARTUP_TIMEOUT','deploy_authorized':False}))
   spec={'implementation_status':'IMPLEMENTED_UNIT_REVIEWED_RUNTIME_UNVERIFIED','driver':'tools/gs_gate/oci_probe.py','driver_sha256':p.gate.sha(R/'tools/gs_gate/oci_probe.py')}
   argv=['gate.py','execute','--base',str(R),'--candidate',str(R),'--out',td]
   with patch.object(sys,'argv',argv),patch.object(p.gate,'preflight',return_value=None),patch.object(p.gate,'validate_adapter_files',return_value=None),patch.object(p.gate,'load',side_effect=lambda x:spec if str(x).endswith('adapter-contract.json') else json.loads(Path(x).read_text())),patch('subprocess.run',side_effect=subprocess.CalledProcessError(2,['not-executed'])):
    self.assertEqual(p.gate.main(),2)
   saved=json.loads((out/'summary.json').read_text());self.assertEqual(saved['images']['candidate']['manifest'],'synthetic-digest');self.assertEqual(saved['engineering_status'],'STOP');self.assertEqual(saved['reason'],'PG_STARTUP_TIMEOUT')
class AdapterSealTests(unittest.TestCase):
 def prepare(self,root):
  names=['tools/gs_gate/gate.py','tools/gs_gate/oci_probe.py','tools/gs_gate/qa_probe.py','tools/gs_gate/fixture_seed.py','gate/read-profile.json','gate/materials.json','gate/overlay63.json','gate/protected28.json','gate/publication-files.json','Dockerfile'];out={}
  for n in names:
   pth=root/n;pth.parent.mkdir(parents=True,exist_ok=True);pth.write_text('synthetic');out[n]=p.gate.sha(pth)
  return {'code_files':out}
 def test_modified_QA_or_profile_stops_before_Docker(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);spec=self.prepare(root);p.gate.validate_adapter_files(root,spec);(root/'gate/read-profile.json').write_text('changed')
   with self.assertRaisesRegex(p.gate.Stop,'ADAPTER_OR_PROFILE_HASH'):p.gate.validate_adapter_files(root,spec)
 def test_missing_seal_member_rejected(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);spec=self.prepare(root);spec['code_files'].pop('tools/gs_gate/qa_probe.py')
   with self.assertRaisesRegex(p.gate.Stop,'ADAPTER_SEAL_FILESET'):p.gate.validate_adapter_files(root,spec)

class RootRecipeV4Tests(unittest.TestCase):
 def setUp(self):
  self.base=(R/'reference/Dockerfile.baseline-9bb').read_text();self.candidate=(R/'Dockerfile').read_text();self.pins=p.gate.load(R/'gate/materials.json');self.manifest=p.gate.load(R/'gate/overlay63.json')
 def test_candidate_recipe_is_exact_root_bytes(self):self.assertEqual(p.gate.recipe(self.base,self.candidate,self.pins,self.manifest),self.candidate)
 def test_baseline_context_is_source9bb_without_candidate_copies(self):
  text=p.gate.baseline_recipe(self.base,self.pins);self.assertIn(self.pins['materials']['python'],text);self.assertNotIn('riwayat-rust',text);self.assertNotIn('pf_baseline_source',text);self.assertIn('AS pf_native_runtime',text)
 def test_changed_root_rejected(self):
  with self.assertRaisesRegex(p.gate.Stop,'PRODUCTION_ROOT_HASH'):p.gate.recipe(self.base,self.candidate+'\nRUN true\n',self.pins,self.manifest)
 def test_recipe_material_drift_rejected(self):
  pins=copy.deepcopy(self.pins);pins['materials']['node']='docker.io/library/node@sha256:'+'0'*64
  with self.assertRaisesRegex(p.gate.Stop,'PRODUCTION_MATERIALS'):p.gate.recipe(self.base,self.candidate,pins,self.manifest)
 def test_QA_appends_tools_only_after_unmodified_root(self):
  text=p.qa_recipe(self.candidate);self.assertTrue(text.startswith(self.candidate+'\nFROM pf_giling_sosoh AS pf_gate_qa'))
  self.assertNotIn('qa_probe.py',self.candidate);self.assertIn('COPY --from=pf_baseline_source tests',text)
  with self.assertRaisesRegex(p.ProbeError,'QA_ROOT_BYTES'):p.qa_recipe(self.candidate+'\nRUN true\n')
class BuildSelectionV4Tests(unittest.TestCase):
 def test_actual_adapter_chooses_root_context_commit_and_owned_label(self):
  with tempfile.TemporaryDirectory() as td:
   tmp=Path(td);base=tmp/'base';base.mkdir();(base/'Dockerfile').write_bytes((R/'reference/Dockerfile.baseline-9bb').read_bytes());out=tmp/'out';out.mkdir();calls=[];recipes={};config='sha256:'+'a'*64
   class BuildCLI:
    def __call__(self,args,timeout=30):
     calls.append(args)
     if args[:2]==['buildx','inspect']:raise p.ProbeError('DOCKER_COMMAND_FAILED')
     if args[:2]==['buildx','build']:recipes[args[args.index('--target')+1]]=Path(args[args.index('-f')+1]).read_bytes()
     if args[:1]==['inspect']:return json.dumps([{'Id':config,'Config':{'Labels':{p.LABEL:adapter.owner}}}])
     return ''
   with patch.dict('os.environ',{'GITHUB_SHA':'1'*40}),patch.object(p.Adapter,'preconditions',return_value=None),patch.object(p,'oci_verify',return_value={'config':config,'manifest':'sha256:'+'b'*64,'diff_ids':[]}),patch.object(p,'docker_archive_verify',return_value=config):
    adapter=p.Adapter(base,R,out,BuildCLI());adapter.build()
   builds=[x for x in calls if x[:2]==['buildx','build']];self.assertEqual(len(builds),3)
   self.assertEqual(recipes['pf_giling_sosoh'],(R/'Dockerfile').read_bytes())
   for cmd,kind in zip(builds,['baseline','candidate','qa']):
    self.assertEqual(cmd[-1],str(base) if kind=='baseline' else str(R));self.assertIn('RAILWAY_GIT_COMMIT_SHA='+(p.gate.BASE if kind=='baseline' else '1'*40),cmd);self.assertIn(p.LABEL+'='+adapter.owner,cmd)
    self.assertEqual('--build-context' in cmd,kind=='qa');self.assertNotIn('--push',cmd)
   self.assertEqual(adapter.report['recipe_hashes']['candidate'],p.gate.sha(R/'Dockerfile'));self.assertEqual(len(adapter.owned.data['resources']),4)
class BinaryAndFlagV4Tests(unittest.TestCase):
 def adapter(self,flag=True,provider='a'*64):
  a=p.Adapter.__new__(p.Adapter);a.provider=p.gate.load(R/'gate/protected28.json');a.manifest=p.gate.load(R/'gate/overlay63.json');a.profile=p.gate.load(R/'gate/read-profile.json');a.report={'source':{'candidate':'1'*40}};a.calls=[]
  def cli(args):
   a.calls.append(args)
   if len(a.calls)%2:
    hashes={n:h for n,h in {**a.provider,**a.manifest['code']}.items() if n.startswith('app/') or n==p.gate.BUNDLE or n.endswith('/THIRD-PARTY-LICENSES.txt')}
    return json.dumps({'komit':'1'*40,'hashes':hashes})
   return json.dumps({'binaries':{'padiflow-pelanggan-reader':{'sha256':provider,'executable':True},'padiflow-riwayat-navigasi':{'sha256':'b'*64,'executable':True}},'flag_match':{n:flag for n in a.profile['flags']}})
  a.cli=cli;return a
 def test_binary_missing_is_rejected(self):
  with self.assertRaisesRegex(p.ProbeError,'RUNTIME_BINARY_SET'):p.binary_receipt({},'candidate')
 def test_nonexecutable_or_invalid_binary_hash_rejected(self):
  for val in [{'sha256':'not-a-sha','executable':True},{'sha256':'a'*64,'executable':False},{'sha256':1,'executable':True}]:
   with self.subTest(val=val),self.assertRaisesRegex(p.ProbeError,'RUNTIME_BINARY_INVALID'):p.binary_receipt({'padiflow-pelanggan-reader':val},'baseline')
 def test_controlled_flags_emit_booleans_only(self):
  a=self.adapter();a.identity({'name':'owned'},'candidate',False);receipt=a.report['controlled_flag_status']['candidateoff'];self.assertEqual(len(receipt),8);self.assertTrue(all(type(x) is bool for x in receipt.values()));self.assertNotIn('SECRET_KEY',str(a.calls));self.assertEqual(a.report['runtime_binary_sha256']['candidate']['padiflow-pelanggan-reader'],'a'*64)
 def test_flag_override_mismatch_fails_closed(self):
  a=self.adapter(flag=False)
  with self.assertRaisesRegex(p.ProbeError,'CONTROLLED_FLAG_OVERRIDE'):a.identity({'name':'owned'},'candidate',False)
 def test_flag_string_is_not_accepted_as_boolean(self):
  a=self.adapter(flag='true')
  with self.assertRaisesRegex(p.ProbeError,'CONTROLLED_FLAG_OVERRIDE'):a.identity({'name':'owned'},'candidate',True)
 def test_provider_binary_change_across_modes_rejected(self):
  a=self.adapter();a.report['runtime_binary_sha256']={'baseline':{'padiflow-pelanggan-reader':'0'*64}}
  with self.assertRaisesRegex(p.ProbeError,'PROVIDER_BINARY_CHANGED'):a.identity({'name':'owned'},'candidate',True)
class ProviderSourceV4Tests(unittest.TestCase):
 def run_preflight(self,bad=None,main=None):
  with tempfile.TemporaryDirectory() as td:
   base=Path(td)/'base';candidate=Path(td)/'candidate';base.mkdir();candidate.mkdir();meta={'event':'workflow_dispatch','repository':'hadimulyautama/penggilingan-beras','ref':'refs/heads/codex/padiflow-giling-sosoh-gate-test','sha':'1'*40};spec=p.gate.load(R/'gate/adapter-contract.json');protected=p.gate.load(R/'gate/protected28.json')
   def git(root,*args):
    if args[0]=='rev-parse':return (main or p.gate.BASE) if args[1]=='refs/remotes/origin/main' else (p.gate.BASE if root==base else '1'*40)
    if args[0]=='status':return ''
    if args[0]=='ls-files':return '\n'.join(set(p.gate.load(R/'gate/overlay63.json')['code'])|{'Dockerfile'})
    if args[0]=='diff':return 'Dockerfile'
    raise AssertionError(args)
   def sha(path):
    name=str(path.relative_to(candidate if candidate in path.parents else base))
    if path==candidate/name and name==bad:return '0'*64
    if path==candidate/'Dockerfile':return spec['production_root_sha256']
    return spec['source_config_files'][name] if name in spec['source_config_files'] else protected[name]
   with patch.object(p.gate,'git',side_effect=git),patch.object(p.gate,'sha',side_effect=sha),patch.object(p.gate,'verify_overlay',return_value=None):return p.gate.preflight(base,candidate,meta)
 def test_reviewed_root_is_only_provider28_exception(self):self.assertEqual(self.run_preflight(),'1'*40)
 def test_provider_source_remains_exact(self):
  with self.assertRaisesRegex(p.gate.Stop,'PROVIDER_CANDIDATE_DRIFT'):self.run_preflight('app/web/pelanggan_rust.py')
 def test_config_as_code_drift_rejected(self):
  with self.assertRaisesRegex(p.gate.Stop,'BUILD_CONFIG_SOURCE_DRIFT'):self.run_preflight('railway.json')
 def test_official_main_advance_stops_before_build(self):
  with self.assertRaisesRegex(p.gate.Stop,'OFFICIAL_MAIN_ADVANCED'):self.run_preflight(main='0'*40)
class ReceiptSourceV4Tests(unittest.TestCase):
 def test_normalized_unit_receipt_accepts_27plus_reviewed_root(self):
  from test_gate_design import receipt
  self.assertEqual(p.gate.verify_receipts(receipt()),'GATE_PASS_NO_DEPLOY_AUTHORIZATION')
 def test_normalized_unit_receipt_rejects_root_mismatch(self):
  from test_gate_design import receipt
  d=receipt();d['source']['candidate_root_sha256']='0'*64
  with self.assertRaisesRegex(p.gate.Stop,'RECEIPT_SOURCE'):p.gate.verify_receipts(d)

class OrchestrationV4Tests(unittest.TestCase):
 def test_two_tenant_serial_modes_keep_identity_and_fixture_scope(self):
  with tempfile.TemporaryDirectory() as td:
   a=p.Adapter.__new__(p.Adapter);a.owner=OWNER;a.private=Path(td);a.pins=p.gate.load(R/'gate/materials.json');a.profile=p.gate.load(R/'gate/read-profile.json');a.images={'baseline':'baseline','candidate':'candidate','qa':'qa'};a.report={'source':{},'images':{k:{'config':'sha256:'+'a'*64} for k in ('baseline','candidate')},'runs':[]};calls=[];a.out=Path(td);envs=[]
   class Own:
    def create(self,kind,name,args):calls.append(args);return {'name':name}
   a.owned=Own();a.build=lambda:None
   def cli(args,timeout=30):
    calls.append(args)
    if args[-1]=='SHOW server_version':return '18.6 (synthetic mock)'
    if args[-1].startswith('SELECT count(*) FROM pg_stat_activity'):return '0'
    return ''
   a.cli=cli
   def qa(action,**kwargs):
    if action=='seed':
     cfg={'company':int(a.qa_env['GS_COMPANY']),'owner':OWNER,'env':{}};a.cfg.write_text(json.dumps(cfg));return None
    if action=='fingerprint':return {'synthetic_business_table':[0,'empty']}
    if action=='health':return {'ready':True}
    if action=='probe':return {'parity':True,'reads':[],'fallback_503':kwargs.get('fallback',False)}
    raise AssertionError(action)
   a.qa=qa
   def run(suffix,image,env):envs.append(env);return {'name':OWNER+'-'+suffix}
   a.run_container=run;a.identity=lambda app,mode,on:{'binary_sha256':{'padiflow-pelanggan-reader':'a'*64},'flags_match':{n:True for n in a.profile['flags']}};a.reader_checks=lambda *args,**kwargs:{'official':4,'riwayat':4};a.stop_app=lambda rec:None;a.resource_counters=lambda rec:{'cpu_usec':1,'memory_peak':1}
   a.execute();runs=a.report['runs'];self.assertEqual(len(runs),16);self.assertEqual({v['company'] for v in runs},{141,142});self.assertEqual({v['shape'] for v in runs},{'small','medium'})
   for shape in ('small','medium'):
    self.assertEqual([v['mode'] for v in runs if v['company']==141 and v['shape']==shape],['baseline','off','on','rollback'])
    self.assertEqual([v['mode'] for v in runs if v['company']==142 and v['shape']==shape],['on','baseline','off','rollback'])
   for v,e in zip(runs,envs):
    self.assertEqual(e['WEB_CONCURRENCY'],'4');self.assertTrue(all(e[n]==('1' if v['mode']=='on' else '0') for n in a.profile['flags']));self.assertIn('/uji_gs_'+OWNER[3:]+'_'+str(v['company'])+'_'+v['shape'],e['DATABASE_URL']);self.assertEqual(len(v['runtime_identity']['flags_match']),8)
   sql=[c[-1] for c in calls if c and isinstance(c[-1],str) and c[-1].startswith(('CREATE DATABASE','DROP DATABASE'))];self.assertEqual(len(sql),8);self.assertTrue(all('uji_gs_'+OWNER[3:] in x and 'FORCE' not in x for x in sql));self.assertEqual(a.report['engineering_status'],'PASS_IMAGE_FUNCTIONAL_DELTA')

class PublicMaterialV4Tests(unittest.TestCase):
 def test_hash_boolean_receipts_never_export_fixture_environment(self):
  with tempfile.TemporaryDirectory() as td:
   class A:
    out=Path(td);report={'source':{},'images':{},'runs':[],'release_status':'HOLD','runtime_binary_sha256':{'candidate':{'padiflow-riwayat-navigasi':'b'*64}},'controlled_flag_status':{'candidateoff':{'PADIFLOW_RIWAYAT_RUST':True}},'unexpected_private_environment':'synthetic-secret-not-public'}
    def execute(self):self.report['engineering_status']='PASS_IMAGE_FUNCTIONAL_DELTA'
    def cleanup(self):return {'errors':[],'remaining_owned_resources':0,'private_inputs_removed':True}
   p.supervise(A());value=json.loads((Path(td)/'public-materials.json').read_text());self.assertEqual(value['runtime_binary_sha256']['candidate']['padiflow-riwayat-navigasi'],'b'*64);self.assertIs(value['controlled_flag_status']['candidateoff']['PADIFLOW_RIWAYAT_RUST'],True)
   for f in Path(td).glob('*.json'):self.assertNotIn('synthetic-secret-not-public',f.read_text())
if __name__=='__main__':unittest.main()
