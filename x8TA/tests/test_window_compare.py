import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from window_suite import compare

class ComparisonTests(unittest.TestCase):
    def fixture(self):
        d={k:{} for k in ('host','modes','tools','sources','runners','memory_checks','window_checks')}
        d.update(schema=1,iterations=1,repeats=3,scope='test',published_control_sha256='old',skipped=0,mismatches=0,
          workloads={'checksum':dict(binaries={},qualification={},benchmark=dict(count=1,seed=0,budget=10,output_sha256='out',medians_ns={'checked':100,'window':80}))})
        return d

    def test_gate_detects_slowdown_and_identity_changes_are_rejected(self):
        old=self.fixture();new=copy.deepcopy(old);new['workloads']['checksum']['benchmark']['medians_ns']['window']=100
        self.assertEqual(compare(old,new)[1],[]);self.assertEqual(len(compare(old,new,10)[1]),1)
        for mutate in (lambda d:d['sources'].update(emitter='changed'),lambda d:d.update(skipped=1),
            lambda d:d['workloads']['checksum']['benchmark'].update(output_sha256='changed')):
            new=copy.deepcopy(old);mutate(new)
            with self.assertRaises(ValueError):compare(old,new)
