#!/usr/bin/env python3
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys
sys.dont_write_bytecode=True
spec=importlib.util.spec_from_file_location('campaign',Path(__file__).with_name('aot-campaign.py'))
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

class AotCampaignTests(unittest.TestCase):
    def test_schedule_balances_all_variants_and_reverses_adjacent_orders(self):
        orders=c.schedule(250)
        self.assertEqual(len(orders),250)
        self.assertEqual(orders,c.schedule(250))
        for i,order in enumerate(orders):
            self.assertEqual(sorted(order),sorted(c.VARIANTS))
            if i%2:self.assertEqual(order,list(reversed(orders[i-1])))
        for variant in c.VARIANTS:
            self.assertEqual(sum(row.count(variant) for row in orders),250)
            self.assertEqual(sum(row.index(variant) for row in orders),500)

    def test_manifest_rejects_changed_missing_and_extra_payloads(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'file';p.write_text('a');manifest={'file':c.sha(p)}
            c.check_manifest(root,manifest)
            p.write_text('b')
            with self.assertRaises(RuntimeError):c.check_manifest(root,manifest)
            p.unlink()
            with self.assertRaises(RuntimeError):c.check_manifest(root,manifest)
            p.write_text('a');(root/'extra').write_text('b')
            with self.assertRaises(RuntimeError):c.check_manifest(root,manifest)

    def test_compression_preserves_exact_raw_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'run.json.samples.csv';raw=b'metric,index,nanoseconds\nframe,0,123\n'*5000;p.write_bytes(raw)
            c.compress_samples(root)
            self.assertFalse(p.exists())
            self.assertEqual(gzip.decompress(Path(str(p)+'.gz').read_bytes()),raw)
            record=json.loads(Path(str(p)+'.integrity.json').read_text())
            self.assertEqual(record['raw_bytes'],len(raw))
            self.assertEqual(record['gzip_sha256'],c.sha(Path(str(p)+'.gz')))

    def test_resume_preserves_partial_attempt_and_retains_only_whole_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);orders=c.schedule(2);completed=[]
            for block,variants in [(1,orders[0]),(2,orders[1][:2])]:
                for variant in variants:
                    label=f'block-{block}-{variant}';folder=root/label;folder.mkdir()
                    (folder/'result.json').write_text('{}')
                    c.save(folder/'SHA256SUMS.json',{'result.json':c.sha(folder/'result.json')})
                    (root/(label+'.log')).write_text('saved log')
                    completed.append(label)
            # The second variant in the unfinished block failed after writing files.
            completed.pop()
            status={'completed':completed}
            c.prepare_resume(root,orders,status,{'boot_id':'test'})
            self.assertEqual(status['completed'],[f'block-1-{v}' for v in orders[0]])
            for variant in orders[1][:2]:
                label=f'block-2-{variant}'
                self.assertFalse((root/label).exists())
                self.assertEqual(len(list((root/'interrupted').glob('*/'+label+'/result.json'))),1)
                self.assertEqual(len(list((root/'interrupted').glob('*/'+label+'.log'))),1)
            records=list(root.glob('resume-*.json'));self.assertEqual(len(records),1)
            self.assertEqual(json.loads(records[0].read_text())['retained'],status['completed'])

    def test_analyzer_excludes_partial_blocks_and_keeps_paired_differences(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);completed=[]
            for block in [1,2]:
                for i,v in enumerate(c.VARIANTS if block==1 else c.VARIANTS[:2]):
                    label=f'block-{block}-{v}';folder=root/label;folder.mkdir();completed.append(label)
                    lang='Rust' if v=='rust' else 'CSharp'
                    data={'cpu_nanoseconds':(i+1)*1e9,'resident_bytes':2**20,'processing_ns':{'p99':1000,'p999':2000},
                        'command_creation_to_response_apply_ns':{'p99':3000,'p999':4000},
                        'measured_work':dict(commands=5,reports=6,decisions=7,ready_decisions=8)}
                    (folder/f'run-1-{lang}.json').write_text(json.dumps(data))
            (root/'status.json').write_text(json.dumps(dict(state='failed',completed=completed)))
            (root/'plan.json').write_text(json.dumps(dict(blocks=c.schedule(2))))
            subprocess.run([sys.executable,str(Path(__file__).with_name('analyze-aot.py')),str(root)],check=True,stdout=subprocess.DEVNULL)
            result=json.loads((root/'summary.json').read_text())
            self.assertEqual(result['complete_blocks'],[1]);self.assertEqual(result['runs'],5)
            self.assertEqual(result['paired']['aot_minus_jit_zero']['cpu_seconds']['median'],2)

if __name__=='__main__':unittest.main()
