#!/usr/bin/env python3
"""Reject incomplete reviewer evidence without performing performance measurements."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

m = load('review', 'review-protocol.py')
fixtures = load('fixtures', 'test-native-campaign.py')


def telemetry(language, measured):
    snapshot = dict(capture_start_ns=1, capture_end_ns=2, os_threads=1,
                    voluntary=10, involuntary=2, main_thread_voluntary=10,
                    main_thread_involuntary=2, threads=[dict(tid=1, voluntary=10, involuntary=2)],
                    source='getrusage(RUSAGE_SELF); /proc/self/status', error=None)
    scheduling = dict(start=copy.deepcopy(snapshot), end=copy.deepcopy(snapshot), voluntary=0,
                      involuntary=0, main_thread_voluntary=0, main_thread_involuntary=0)
    runtime = dict(processor_count=1, tcp_nodelay=True, executor='tokio current_thread')
    if language == 'CSharp':
        runtime.update(server_gc=False, latency_mode_start='Interactive', latency_mode_end='Interactive',
                       framework='.NET 10.0.12', threadpool_spin_limit=None, tcp_nodelay='SocketsHttpHandler default')
    return dict(language=language, instrumented=measured, scheduling=scheduling,
                runtime=runtime, measured_duration_ns=10,
                gc=dict(total_pause_ns=0, event_listener_enabled=measured, dropped_pauses=0 if measured else None,
                        recorded_pause_count=0, pauses=[], by_generation=[],
                        measurement_start_monotonic_ns=1, measurement_end_monotonic_ns=2))


class ReviewProtocolTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.NativeCampaignTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root

    def campaign(self):
        summary = self.fixture.fixture(50)
        summary.update(client_affinity='2', baseline_repetitions=5, exact_deterministic_equivalence=True,
                       simulator_revision='revision', simulator_sha256='binary',
                       paired_measured_work_differences=[dict(pair=n, direction='Rust minus CSharp', values={k:0 for k in m.native.EXPECTED}) for n in range(1,51)])
        order = [('correctness','CSharp'),('correctness','Rust'),('repeat-correctness','Rust'),('repeat-correctness','CSharp')]
        for prefix,count in [('baseline',5),('run',50)]:
            for n in range(1,count+1):
                order.extend((f'{prefix}-{n}',lang) for lang in (['CSharp','Rust'] if n%2 else ['Rust','CSharp']))
        summary['runs'].sort(key=lambda r:order.index((r['label'],r['language'])))
        for run in summary['runs']:
            p=self.root/run['file'];d=json.loads(p.read_text())
            d.update(telemetry(run['language'],run['label'].startswith('run-')),mode=run['mode'])
            m.native.save(p,d)
        m.native.save(self.root/'closed-loop-comparison.json',summary)
        policy=dict(status='snapshot',cpus={str(cpu):{'cpufreq/scaling_cur_freq':'1000','cpufreq/scaling_governor':'powersave'} for cpu in [2,3,*m.SIMULATOR_CPUS]})
        provenance=dict(exit_code=0,app_cpus=[2],simulator_cpus=m.SIMULATOR_CPUS,
                        recording_file_sha256=m.RECORDING,simulator_revision='revision',csharp_revision='revision',
                        simulator_binary_sha256='binary',cpu_policy_start=policy,cpu_policy_end=copy.deepcopy(policy))
        m.native.save(self.root/'provenance.json',provenance)
        return summary,provenance

    def test_accepts_complete_review_shape(self):
        self.campaign()
        self.assertEqual(114,m.validate(self.root,'2',50)['accepted_runs'])
        self.assertTrue((self.root/'requirements-validation.json').is_file())

    def test_rejects_missing_gc_listener_and_scheduler(self):
        for mutate in [lambda d:d['gc'].update(event_listener_enabled=False),
                       lambda d:d['scheduling']['start'].update(error='read failed'),
                       lambda d:d['runtime'].update(processor_count=2),
                       lambda d:d['scheduling'].update(voluntary=1)]:
            d=telemetry('CSharp',True);mutate(d)
            with self.assertRaises(RuntimeError):m.validate_telemetry(d,1)

    def test_rejects_wrong_pair_order_and_work_differences(self):
        for wrong_order in [True,False]:
            s,_=self.campaign()
            if wrong_order:s['runs'][4],s['runs'][5]=s['runs'][5],s['runs'][4]
            else:s['paired_measured_work_differences'][0]['values']['fills']=1
            m.native.save(self.root/'closed-loop-comparison.json',s)
            with self.assertRaises(RuntimeError):m.validate(self.root,'2',50)

    def test_rejects_missing_or_changed_frequency_policy(self):
        for missing in [True,False]:
            _,p=self.campaign()
            field='cpufreq/scaling_cur_freq' if missing else 'cpufreq/scaling_governor'
            p['cpu_policy_end']['cpus']['2'][field]=None if missing else 'performance'
            m.native.save(self.root/'provenance.json',p)
            with self.assertRaises(RuntimeError):m.validate(self.root,'2',50)

    def test_rejects_wrong_simulator_revision(self):
        _,p=self.campaign();p['simulator_revision']='other'
        m.native.save(self.root/'provenance.json',p)
        with self.assertRaisesRegex(RuntimeError,'simulator provenance'):m.validate(self.root,'2',50)

    def test_rejects_changed_sources_between_configurations(self):
        _,p=self.campaign()
        p.update({key:'same' for key in ['sources','artifacts','rust_revision','dotnet_info','rust_build','runtime_environment']})
        m.native.save(self.root/'provenance.json',p)
        with tempfile.TemporaryDirectory() as old:
            p['sources']='changed';m.native.save(Path(old)/'provenance.json',p)
            with self.assertRaisesRegex(RuntimeError,'sources changed'):m.validate(self.root,'2',50,Path(old))

if __name__=='__main__':unittest.main()
