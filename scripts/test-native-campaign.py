#!/usr/bin/env python3
"""Campaign acceptance and prerequisite checks without lengthy benchmark runs."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('native', Path(__file__).with_name('native-campaign.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class NativeCampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='az-native-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture(self, pairs=None):
        self.root.mkdir(exist_ok=True)
        keys = [(label, lang, 'deterministic') for label in ['correctness', 'repeat-correctness'] for lang in ['CSharp', 'Rust']]
        if pairs is not None:
            keys += [(f'{prefix}-{n}', lang, 'async') for prefix, count in [('baseline', 5), ('run', pairs)] for n in range(1, count+1) for lang in ['CSharp', 'Rust']]
        summary = dict(dataset_sha256=m.DATASET, messages=500000, warmup_messages=50000,
                       target_seconds=135, client_affinity=None, requested_threadpool_spin_limit=None, runs=[])
        for label, lang, mode in keys:
            measured = label.startswith('run-')
            data = dict(completed=True, frames=500000, schema_version=2,
                        sample_buffers={'growth_detected': False}, resident_bytes=1000000,
                        cpu_nanoseconds=10000, total_work=m.EXPECTED.copy(),
                        warmup_work={k: 0 for k in m.EXPECTED}, drain_work={k: 0 for k in m.EXPECTED},
                        measured_work=m.EXPECTED.copy(), trace_hash=m.TRACE, instrumented=measured,
                        gc={'dropped_pauses': 0 if measured else None})
            for metric in ['processing_ns', 'report_application_ns', 'report_delivery_and_apply_ns', 'command_creation_to_response_apply_ns']:
                data[metric] = dict(count=450000, p50=1, p99=2, p999=3, maximum=4)
            file = f'{label}-{lang}.json'
            m.save(self.root / file, data)
            if measured:
                (self.root / (file + '.samples.csv')).write_text('metric,index,nanoseconds\n')
            summary['runs'].append(dict(label=label, language=lang, mode=mode, file=file))
        m.save(self.root / 'closed-loop-comparison.json', summary)
        return summary

    def change_run(self, name, change):
        p = self.root / name
        d = json.loads(p.read_text()); change(d); m.save(p,d)

    def test_accepts_deterministic_and_pilot_shapes(self):
        self.fixture()
        self.assertEqual(4, m.validate_results(self.root)['accepted_runs'])
        self.fixture(5)
        self.assertEqual(24, m.validate_results(self.root,5)['accepted_runs'])

    def test_rejects_changed_trace(self):
        self.fixture()
        self.change_run('correctness-Rust.json', lambda d:d.update(trace_hash='wrong'))
        with self.assertRaisesRegex(RuntimeError, 'Deterministic'):
            m.validate_results(self.root)

    def test_rejects_wrong_recording_and_affinity(self):
        for key, value in [('dataset_sha256','wrong'), ('client_affinity','2'), ('target_seconds',600)]:
            s=self.fixture();s[key]=value;m.save(self.root/'closed-loop-comparison.json',s)
            with self.assertRaises(RuntimeError):m.validate_results(self.root)

    def test_rejects_missing_and_duplicate_runs(self):
        for duplicate in [False,True]:
            s=self.fixture(5)
            if duplicate:s['runs'].append(s['runs'][0])
            else:s['runs'].pop()
            m.save(self.root/'closed-loop-comparison.json',s)
            with self.assertRaisesRegex(RuntimeError,'runs'):m.validate_results(self.root,5)

    def test_rejects_missing_native_memory(self):
        self.fixture()
        self.change_run('correctness-Rust.json',lambda d:d.update(resident_bytes=0))
        with self.assertRaisesRegex(RuntimeError,'native'):m.validate_results(self.root)

    def test_rejects_invalid_work_window(self):
        self.fixture()
        self.change_run('correctness-Rust.json',lambda d:d['measured_work'].update(fills=0))
        with self.assertRaisesRegex(RuntimeError,'sum'):m.validate_results(self.root)

    def test_rejects_dropped_gc_and_missing_samples(self):
        self.fixture(5)
        self.change_run('run-1-CSharp.json',lambda d:d['gc'].update(dropped_pauses=1))
        with self.assertRaisesRegex(RuntimeError,'GC'):m.validate_results(self.root,5)
        self.fixture(5);(self.root/'run-1-Rust.json.samples.csv').unlink()
        with self.assertRaisesRegex(RuntimeError,'samples'):m.validate_results(self.root,5)

    def test_refuses_newer_runtime(self):
        runtimes='Microsoft.NETCore.App 10.0.12 [x]\nMicrosoft.AspNetCore.App 10.0.12 [x]'
        m.check_versions(m.SDK,runtimes,'rustc 1.98.1 (abc)')
        with self.assertRaisesRegex(RuntimeError,'isolated'):
            m.check_versions(m.SDK,runtimes+'\nMicrosoft.NETCore.App 10.0.15 [x]','rustc 1.98.1 (abc)')
        with self.assertRaisesRegex(RuntimeError,'Rust'):
            m.check_versions(m.SDK,runtimes,'rustc 1.99.0 (abc)')

    def test_native_architecture_aliases(self):
        for name in ['AMD64','x86_64','amd64']:
            self.assertEqual('x64',m.native_architecture(name))
        for name in ['ARM64','arm64','aarch64']:
            self.assertEqual('arm64',m.native_architecture(name))
        self.assertIsNone(m.native_architecture('x86'))

    def test_environment_does_not_mutate_parent(self):
        source=dict(PATH='unchanged',DOTNET_gcServer='1',COMPlus_ThreadPool_UnfairSemaphoreSpinLimit='0',RUSTFLAGS='-C target-cpu=native',APP_CPUS='2',CARGO_BUILD_TARGET='foreign')
        env,removed=m.clean_environment(source,'/sdk/dotnet','/cargo')
        self.assertEqual('1',source['DOTNET_gcServer'])
        self.assertNotIn('APP_CPUS',env);self.assertNotIn('RUSTFLAGS',env)
        self.assertEqual(m.RUST,env['RUSTUP_TOOLCHAIN']);self.assertEqual('unchanged',env['PATH'])
        self.assertIn('CARGO_BUILD_TARGET',removed)

    def test_package_integrity_and_path_containment(self):
        (self.root/'source').write_text('one');m.save(self.root/'kit-manifest.json',{'files':{'source':m.digest(self.root/'source')}})
        m.verify_kit(self.root)
        (self.root/'source').write_text('two')
        with self.assertRaisesRegex(RuntimeError,'changed'):m.verify_kit(self.root)
        m.save(self.root/'kit-manifest.json',{'files':{'../outside':'x'}})
        with self.assertRaisesRegex(RuntimeError,'Invalid'):m.verify_kit(self.root)

    def test_lock_prevents_concurrent_campaign(self):
        with m.locked(self.root):
            with self.assertRaisesRegex(RuntimeError,'Another'):
                with m.locked(self.root):pass
        self.assertFalse((self.root/'.native-campaign.lock').exists())

    def test_archive_excludes_duplicate_archives_and_never_overwrites(self):
        (self.root/'data').write_text('important')
        (self.root/'duplicated.tar.gz').write_bytes(b'duplicate')
        archive=m.collect(self.root)
        import tarfile
        with tarfile.open(archive) as t:
            self.assertFalse(any(n.endswith('duplicated.tar.gz') for n in t.getnames()))
            self.assertTrue(any(n.endswith('SHA256SUMS') for n in t.getnames()))
        try:
            with self.assertRaises(FileExistsError):m.collect(self.root)
        finally:archive.unlink()

    def test_full_requires_an_accepted_pilot_before_launching(self):
        from types import SimpleNamespace
        metadata = dict(system={'node':'test'}, dotnet_info='sdk', rust='rust')
        with patch.object(m.sys, 'argv', ['start.py','full','--kit',str(self.root)]), \
             patch.object(m, 'doctor', return_value=({},metadata)), \
             patch.object(m.shutil, 'disk_usage', return_value=SimpleNamespace(free=200*2**30)), \
             patch.object(m, 'run_logged') as run:
            with self.assertRaisesRegex(RuntimeError,'prepare, then pilot'):
                m.main()
            run.assert_not_called()

    def test_failed_build_never_launches_correctness_or_creates_acceptance(self):
        from types import SimpleNamespace
        with patch.object(m.sys, 'argv', ['start.py','prepare','--kit',str(self.root)]), \
             patch.object(m, 'doctor', return_value=({},{})), \
             patch.object(m.shutil, 'disk_usage', return_value=SimpleNamespace(free=200*2**30)), \
             patch.object(m, 'run_logged', side_effect=RuntimeError('build failed')) as run:
            with self.assertRaisesRegex(RuntimeError,'build failed'):m.main()
            self.assertEqual(1, run.call_count)
            self.assertFalse((self.root/'prepare-accepted.json').exists())
            status = list((self.root/'results').glob('*/status.json'))
            self.assertEqual('failed',json.loads(status[0].read_text())['status'])

    def test_low_disk_prevents_start(self):
        from types import SimpleNamespace
        with patch.object(m.sys,'argv',['start.py','prepare','--kit',str(self.root)]), \
             patch.object(m,'doctor',return_value=({},{})), \
             patch.object(m.shutil,'disk_usage',return_value=SimpleNamespace(free=1)), \
             patch.object(m,'run_logged') as run:
            with self.assertRaisesRegex(RuntimeError,'GiB'):m.main()
            run.assert_not_called()

if __name__=='__main__':unittest.main()
