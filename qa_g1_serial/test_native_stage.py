"""No Docker/network/process launch: admission and analysis unit contracts."""
import ast
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import native_stage as n
import leg_driver as d

class Contracts(unittest.TestCase):
    def config(self):
        return dict(owner='g1-serial-abcdef123456',target='g1-serial-abcdef123456-leg-1-a',
            count=29,warmups=4,caps=['source-cap-a','source-cap-b'])

    def test_driver_admits_exact_serial_request(self):
        self.assertEqual(d.validate(self.config())['warmups'],4)

    def test_driver_rejects_foreign_target(self):
        c=self.config();c['target']='production';self.assertRaises(AssertionError,d.validate,c)

    def test_driver_rejects_changed_volume(self):
        c=self.config();c['count']=19;self.assertRaises(AssertionError,d.validate,c)

    def test_diagnostic_count_is_not_a_benchmark_count(self):
        c=self.config();c['count']=20
        self.assertEqual(d.validate(c)['count'],20)

    def test_plan_literal_quotes_are_not_executable_separators(self):
        from plan_native import literal_sql
        self.assertEqual(literal_sql("x');SELECT 1;--"),"'x'');SELECT 1;--'")

    def test_plan_literal_preserves_null_percent_and_arrays(self):
        from plan_native import literal_sql
        self.assertEqual(literal_sql(None),'NULL')
        self.assertEqual(literal_sql('%%'),"'%%'")
        self.assertEqual(literal_sql([1,None,2]),'ARRAY[1, NULL, 2]::INTEGER[]')

    def test_plan_unknown_literal_type_refused(self):
        from plan_native import literal_sql
        self.assertRaises(ValueError,literal_sql,object())

    def test_received_query_stages_are_separate(self):
        from plan_native import category
        prefix='WITH sumber AS (SELECT 1), dasar AS (SELECT 1)'
        self.assertEqual(category(prefix+' SELECT count(*) FROM dasar WHERE true'),'scope_total')
        self.assertEqual(category(prefix+' SELECT count(*) FROM dasar WHERE cari ILIKE $1'),'filtered_count')
        self.assertEqual(category(prefix+' SELECT DISTINCT nama FROM dasar'),'name_choices')
        self.assertEqual(category(prefix+' SELECT * FROM dasar LIMIT $1'),'page_rows')
        self.assertEqual(category('SELECT count(*) FROM purchase_batches'),'other')

    def test_interrupt_cleanup_rejects_foreign_and_unreviewed_owner(self):
        from cleanup_owned import validate,assert_owned
        identity=dict(owner='g1-serial-abcdef123456',synthetic_only=True,commits=dict(A=n.BASELINE,B=n.CANDIDATE))
        self.assertEqual(validate(identity),identity['owner'])
        for delta in [dict(owner='production'),dict(synthetic_only=False),dict(commits=dict(A=n.BASELINE,B='other'))]:
            self.assertRaises(AssertionError,validate,dict(identity,**delta))
        assert_owned(dict(Labels={'hmu.rehearsal.owner':identity['owner']}),identity['owner'])
        self.assertRaises(AssertionError,assert_owned,dict(Labels={'hmu.rehearsal.owner':'foreign'}),identity['owner'])

    def test_benchmark_fixture_must_be_declared_before_execution(self):
        self.assertEqual(n.benchmark_distribution('benchmark','LEGACY_NULL_50'),50)
        for marker in (None,'LEGACY_NULL_0','production'):
            self.assertRaises(RuntimeError,n.benchmark_distribution,'benchmark',marker)
        self.assertIsNone(n.benchmark_distribution('plan',None))
        self.assertRaises(RuntimeError,n.benchmark_distribution,'plan','LEGACY_NULL_50')

    def test_distribution_accepts_only_fixed_owned_fixture_cases(self):
        from distribution_native import percentage
        for n in (0,50,100):self.assertEqual(percentage('distribution-'+str(n)),n)
        for mode in ('distribution-1','distribution-101','distribution-0;DROP TABLE x',None):
            self.assertRaises(RuntimeError,percentage,mode)

    def test_distribution_stdin_has_preimport_identity_guard(self):
        import sys
        old=sys.modules.get('helper_native')
        try:
            scope={'__name__':'qa_distribution_composition_only'}
            exec(n.helper_script('distribution_native.py'),scope)
            self.assertEqual(scope['percentage']('distribution-50'),50)
            self.assertEqual(sys.modules['helper_native'].CANDIDATE,n.CANDIDATE)
        finally:
            if old is None:sys.modules.pop('helper_native',None)
            else:sys.modules['helper_native']=old

    def test_stdin_plan_script_contains_its_guard_dependency(self):
        import sys
        old=sys.modules.get('helper_native')
        try:
            scope={'__name__':'qa_plan_composition_only'}
            exec(n.helper_script('plan_native.py'),scope)
            self.assertTrue(callable(scope['execute']))
            self.assertEqual(sys.modules['helper_native'].CANDIDATE,n.CANDIDATE)
            self.assertEqual(scope['literal_sql']('%%'),"'%%'")
        finally:
            if old is None:sys.modules.pop('helper_native',None)
            else:sys.modules['helper_native']=old

    def test_driver_rejects_different_warmup(self):
        c=self.config();c['warmups']=0;self.assertRaises(AssertionError,d.validate,c)

    def test_source_pins_and_schedule(self):
        self.assertEqual(n.CANDIDATE,'962b0d3981020c08e75c28747a10aa0fe12e1b80')
        self.assertEqual(n.SCHEDULE,('A','B','B','A','B','A','A','B'))
        self.assertEqual({k:n.SCHEDULE.count(k)*25 for k in 'AB'},{'A':100,'B':100})

    def test_stable_warmup_rule(self):
        result=n.calibration([dict(http_ms=x) for x in [180]*12+[101,100,100,101]+[100,99,100,101]])
        self.assertTrue(result['stable']);self.assertEqual(result['initial_reads_per_leg'],4)
        self.assertFalse(result['steady_state_assumed_for_paired'])

    def test_late_pause_invalidates_calibration(self):
        self.assertFalse(n.calibration([dict(http_ms=x) for x in [100]*19+[200]])['stable'])

    def test_continued_warming_invalidates_calibration(self):
        self.assertFalse(n.calibration([dict(http_ms=x) for x in [500]*16+[100]*4])['stable'])

    def test_incomplete_calibration_rejected(self):
        self.assertRaises(RuntimeError,n.calibration,[dict(http_ms=1)]*19)

    def test_calibration_nonfinite_rejected(self):
        self.assertRaises(RuntimeError,n.calibration,[dict(http_ms=float('nan'))]*20)

    def command_runner(self):
        obj=object.__new__(n.Run);obj.deadline=100;obj.cleaning=False;obj.cleanup_deadline=None
        return obj

    def test_process_timeout_clamped_to_whole_experiment(self):
        with patch.object(n.time,'monotonic',return_value=90),patch.object(n.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='',stderr='')) as call:
            self.command_runner().command(['fake','probe'],timeout=30)
            self.assertEqual(call.call_args.kwargs['timeout'],10)

    def test_expired_experiment_starts_no_process(self):
        with patch.object(n.time,'monotonic',return_value=101),patch.object(n.subprocess,'run') as call:
            self.assertRaisesRegex(RuntimeError,'RUN_DEADLINE',self.command_runner().command,['fake','probe'])
            call.assert_not_called()

    def test_cleanup_uses_separate_bounded_window(self):
        obj=self.command_runner();obj.cleaning=True;obj.cleanup_deadline=110
        with patch.object(n.time,'monotonic',return_value=105),patch.object(n.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='',stderr='')) as call:
            obj.command(['fake','cleanup'],timeout=30)
            self.assertEqual(call.call_args.kwargs['timeout'],5)

    def test_quantile_interpolated_not_small_sample_claim(self):
        self.assertEqual(n.percentile(list(range(1,101)),.95),95.05)
        self.assertAlmostEqual(n.percentile(list(range(1,101)),.99),99.01)

    def test_native_entry_not_admitted_on_mac(self):
        with patch.object(n.sys,'argv',['native_stage','--out','/tmp/not-created','--mode','calibration']),patch.object(n.sys,'platform','darwin'):
            self.assertRaisesRegex(RuntimeError,'OFFICIAL_UBUNTU_ACTIONS_ONLY',n.main)

    def test_no_generic_native_admission(self):
        with patch.object(n.sys,'argv',['native_stage','--out','/tmp/not-created','--mode','calibration']),patch.object(n.sys,'platform','linux'),patch.dict(n.os.environ,{'GITHUB_ACTIONS':'true','RUNNER_OS':'Linux','G1_NATIVE_ADMISSION':'wrong'}):
            self.assertRaisesRegex(RuntimeError,'NATIVE_ADMISSION_REQUIRED',n.main)

    def test_docker_entrypoint_never_overridden_for_app(self):
        tree=ast.parse(Path(n.__file__).read_text())
        method=next(x for x in ast.walk(tree) if isinstance(x,ast.FunctionDef) and x.name=='start')
        strings=[x.value for x in ast.walk(method) if isinstance(x,ast.Constant) and isinstance(x.value,str)]
        self.assertNotIn('--entrypoint',strings);self.assertNotIn('--publish',strings)
        self.assertIn('1024m',strings);self.assertIn('--memory-swap',strings)

    def test_seed_synthetic_owner_guard_and_no_loop_volume_reduction(self):
        text=(Path(n.__file__).parent/'scale_seed.py').read_text()
        self.assertIn('generate_series(0,{n-1})',text)
        self.assertIn("owner+'-pg'",text);self.assertIn("owner.removeprefix('g1-serial-')",text)
        self.assertIn("},100000)",text)

if __name__=='__main__':unittest.main()
