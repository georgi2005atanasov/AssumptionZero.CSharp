#!/usr/bin/env python3
"""Tests for the design, aggregation, integrity and partial-thread accounting."""
import collections
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys
sys.dont_write_bytecode=True
spec=importlib.util.spec_from_file_location('diagnostic',Path(__file__).with_name('diagnostic-campaign.py'))
diagnostic=importlib.util.module_from_spec(spec);spec.loader.exec_module(diagnostic)
results=diagnostic.results


class DiagnosticCampaignTests(unittest.TestCase):
    def test_equal_affinity_and_language_orders(self):
        rows=[r for r in diagnostic.schedule('full') if r['name'].startswith('affinity-')]
        self.assertEqual(len(rows),20)
        for cpus in ['2','2,3']:
            subset=[r for r in rows if r['cpus']==cpus]
            self.assertEqual(sum(r['pairs'] for r in subset),250)
            self.assertEqual(collections.Counter(r['first_language'] for r in subset),{'CSharp':5,'Rust':5})
        self.assertEqual(collections.Counter(r['cpus'] for r in rows[::2]),{'2':5,'2,3':5})

    def test_spin_and_instrumentation_designs(self):
        rows=diagnostic.schedule('diagnostics')
        for spin in [None,0]:
            subset=[r for r in rows if r['name'].startswith('spin-') and r['spin']==spin]
            self.assertEqual(sum(r['pairs'] for r in subset),20)
            self.assertEqual(collections.Counter(r['first_language'] for r in subset),{'CSharp':2,'Rust':2})
        counts=collections.Counter()
        for r in rows:
            if r['name'].startswith('instrumentation-'):
                counts[r['variant'],r['classify']]+=r['pairs']
        self.assertEqual(counts,{('baseline',False):10,('diagnostic',False):10,('diagnostic',True):10})
        self.assertEqual(rows,diagnostic.schedule('diagnostics'))

    def test_histogram_uses_nearest_rank_and_preserves_ties(self):
        histogram={10:4,20:5,200:1}
        self.assertEqual(results.summary(histogram),{'count':10,'p50':20,'p90':20,'p99':200,'p999':200,'maximum':200})
        self.assertEqual(results.summary({})['p99'],0)

    def test_thread_id_reuse_does_not_create_false_delta(self):
        def thread(tid,start,user):
            return dict(tid=tid,start_time_ticks=start,user_ticks=user,system_ticks=2,name='worker')
        data=dict(cpu_nanoseconds=400000000,scheduling=dict(
            start=dict(clock_ticks_per_second=100,threads=[thread(1,10,5),thread(2,20,10)]),
            end=dict(clock_ticks_per_second=100,threads=[thread(1,10,15),thread(2,30,3)])))
        report=results.thread_cpu(data)
        self.assertEqual(report['matched_thread_cpu_seconds'],.1)
        self.assertEqual(collections.Counter(t['status'] for t in report['threads']),
                         {'observed_at_both_boundaries':1,'appeared_by_end':1,'absent_at_end':1})

    def test_kit_manifest_detects_added_changed_and_deleted_files(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'a').write_text('before')
            original=diagnostic.manifest(root)
            (root/'a').write_text('after');self.assertNotEqual(original,diagnostic.manifest(root))
            (root/'a').write_text('before');self.assertEqual(original,diagnostic.manifest(root))
            (root/'b').write_text('new');self.assertNotEqual(original,diagnostic.manifest(root))
            (root/'a').unlink();self.assertNotEqual(original,diagnostic.manifest(root))

    def test_clean_environment_discards_experiment_overrides(self):
        from unittest.mock import patch
        with patch.dict(diagnostic.os.environ,{'RUSTFLAGS':'-C target-cpu=native','DOTNET_TieredPGO':'0','SIM_CLASSIFY':'true','PG_CONNECTION':'not-logged'}):
            env=diagnostic.clean_environment()
            self.assertNotIn('RUSTFLAGS',env);self.assertNotIn('DOTNET_TieredPGO',env);self.assertNotIn('SIM_CLASSIFY',env)
            self.assertEqual(env['DOTNET_HOST_PATH'],'/home/sparrow/.dotnet/dotnet')

    def test_power_guard_ignores_dynamic_frequency_but_detects_policy_changes(self):
        import copy
        before=dict(boot_id='boot',power={'AC':{'type':'Mains','online':'1'}},cpus={'2':{
            'cpufreq/scaling_governor':'powersave','cpufreq/scaling_min_freq':'100',
            'cpufreq/scaling_max_freq':'500','cpufreq/scaling_cur_freq':'200',
            'cpufreq/energy_performance_preference':'balance_performance'}})
        after=copy.deepcopy(before);after['cpus']['2']['cpufreq/scaling_cur_freq']='400'
        self.assertEqual(diagnostic.host_changes(before,after),[])
        after['power']['AC']['online']='0'
        self.assertIn('Mains power disconnected',diagnostic.host_changes(before,after))
        after['cpus']['2']['cpufreq/scaling_governor']='performance'
        self.assertEqual(len(diagnostic.host_changes(before,after)),2)


if __name__=='__main__':
    unittest.main()
