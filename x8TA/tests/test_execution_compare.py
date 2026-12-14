import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import compare_execution

class RegressionTests(unittest.TestCase):
    def fixture(self):
        return dict(schema=1,scope='test',host={},tools={},sources={'emitter':'hash'},runner_sha256='hash',iterations=1,repeats=3,
          seed=42,random_programs=1,modes={},skipped=0,mismatches=0,qualification={'cases':['passed']},
          benchmarks={'branch':dict(words=['word'],iterations=1,qemu_sha256='q',native_c_sha256='c',output_sha256='o',
             compilation={'linked':{'artifacts':{'code.so':'hash'}}},medians_ns={'linked':100,'qemu':200})})

    def test_detects_slowdown_and_does_not_require_threshold(self):
        old=self.fixture();new=copy.deepcopy(old);new['benchmarks']['branch']['medians_ns']['linked']=120
        self.assertEqual(compare_execution.compare(old,new)[1],[])
        self.assertEqual(len(compare_execution.compare(old,new,10)[1]),1)

    def test_refuses_changed_sources_output_binaries_or_failed_qualification(self):
        old=self.fixture()
        mutations=[lambda d:d['sources'].update(emitter='changed'),
           lambda d:d['benchmarks']['branch'].update(output_sha256='changed'),
           lambda d:d['benchmarks']['branch']['compilation']['linked']['artifacts'].update({'code.so':'changed'}),
           lambda d:d.update(skipped=1),lambda d:d.update(mismatches=1)]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                new=copy.deepcopy(old);mutate(new)
                with self.assertRaises(ValueError):compare_execution.compare(old,new,10)
