#!/usr/bin/env python3
"""Check campaign orchestration without launching long benchmarks."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts/run-review-campaigns.sh'

class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='az-campaign-test-')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/'Cargo.toml').write_text('')
        (self.root/'recording.azr').write_bytes(b'fixture')
        stub=self.root/'python3'
        stub.write_text('''#!/bin/bash
printf '%s\\n' "$*" >> "$AZ_TEST_CALLS"
if [[ "$1" == - ]]; then cat >/dev/null; exit 0; fi
if [[ "$2" == "${AZ_TEST_FAIL:-never}" ]]; then exit 41; fi
if [[ "$2" == run ]]; then
  for ((i=1;i<=$#;i++)); do
    if [[ "${!i}" == --out ]]; then j=$((i+1)); mkdir -p -- "${!j}"; fi
  done
fi
if [[ "$1" == */review-protocol.py && "$2" == validate ]]; then
  for ((i=1;i<=$#;i++)); do
    if [[ "${!i}" == --out ]]; then j=$((i+1)); printf '{}\\n' > "${!j}/requirements-validation.json"; fi
  done
fi
if [[ "$1" == */analyze-closed-loop.py ]]; then
  printf '{}\\n' > "$2/analysis.json"
  printf 'Test summary\\n' > "$2/analysis.md"
fi
''')
        stub.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.root)+os.pathsep+os.environ['PATH'],AZ_TEST_CALLS=str(self.root/'calls'))
    def run_script(self,*args):
        return subprocess.run(['bash',str(SCRIPT),'--rust-root',str(self.root),'--recording-file',str(self.root/'recording.azr'),'--out',str(self.root/'results'),*args],env=self.env,text=True,capture_output=True)
    def test_complete_sequence_and_separate_summaries(self):
        r=self.run_script();self.assertEqual(0,r.returncode,r.stderr)
        calls=(self.root/'calls').read_text()
        self.assertLess(calls.index('--repetitions 50 '),calls.index('--repetitions 500 '))
        self.assertEqual(2,calls.count('--max-messages 500000 --target-duration-seconds 135 --baseline-repetitions 5'))
        for name in ['single-cpu-50','whole-core-500']:
            self.assertTrue((self.root/'results'/f'{name}-analysis.tar.gz').is_file())
        self.assertIn('stage=complete exit=0',(self.root/'results/status.txt').read_text())
    def test_failed_prerequisites_never_build_or_record(self):
        self.env['AZ_TEST_FAIL']='preflight';r=self.run_script()
        self.assertNotEqual(0,r.returncode)
        calls=(self.root/'calls').read_text()
        self.assertNotIn(' prepare ',calls)
        self.assertNotIn(' --repetitions ',calls)
        self.assertFalse((self.root/'results').exists())

    def test_failed_prepare_never_runs_campaign(self):
        self.env['AZ_TEST_FAIL']='prepare';r=self.run_script()
        self.assertNotEqual(0,r.returncode)
        self.assertNotIn(' --repetitions ',(self.root/'calls').read_text())
        self.assertIn('stage=preparation exit=41',(self.root/'results/status.txt').read_text())
    def test_failed_first_campaign_stops_second(self):
        self.env['AZ_TEST_FAIL']='run';r=self.run_script()
        self.assertNotEqual(0,r.returncode)
        self.assertNotIn('--repetitions 500',(self.root/'calls').read_text())
        self.assertIn('stage=single-cpu-50 exit=41',(self.root/'results/status.txt').read_text())
    def test_failed_required_telemetry_stops_second_campaign(self):
        self.env['AZ_TEST_FAIL']='validate';r=self.run_script()
        self.assertNotEqual(0,r.returncode)
        self.assertNotIn('--repetitions 500',(self.root/'calls').read_text())
        self.assertFalse((self.root/'results/single-cpu-50-analysis.tar.gz').exists())

    def test_whole_phase_skips_single(self):
        r=self.run_script('--phase','whole');self.assertEqual(0,r.returncode,r.stderr)
        calls=(self.root/'calls').read_text()
        self.assertNotIn('--repetitions 50 ',calls)
        self.assertIn('--repetitions 500 ',calls)
    def test_existing_results_are_preserved(self):
        (self.root/'results').mkdir();(self.root/'results/keep').write_text('keep')
        r=self.run_script();self.assertNotEqual(0,r.returncode)
        self.assertEqual('keep',(self.root/'results/keep').read_text())
        self.assertFalse((self.root/'calls').exists())

if __name__=='__main__':unittest.main()
