import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from compare_elf import compare

class ElfComparisonTests(unittest.TestCase):
    def fixture(self):
        report={k:{} for k in ('host','modes','tools','sources','runners','instruction_checks','memory_checks','qualification')}
        report.update(schema=1,iterations=1,repeats=3,scope='test',skipped=0,mismatches=0,
          workloads={'checksum':dict(words=32,function='checksum',entry=1,guest_memory_bytes=4096,binaries={'elf':'hash'},
             benchmark=dict(count=1,seed=0,output_sha256='hash',medians_ns={'linked':100,'qemu':200}))})
        return report

    def test_optional_gate_detects_deliberate_slowdown(self):
        old=self.fixture();new=copy.deepcopy(old);new['workloads']['checksum']['benchmark']['medians_ns']['linked']=120
        self.assertEqual(compare(old,new)[1],[]);self.assertEqual(len(compare(old,new,10)[1]),1)

    def test_refuses_changed_binary_memory_or_qualification(self):
        old=self.fixture()
        for mutate in (lambda r:r['workloads']['checksum']['binaries'].update(elf='changed'),
            lambda r:r['workloads']['checksum'].update(guest_memory_bytes=8192),
            lambda r:r['qualification'].update(skipped=1),lambda r:r.update(mismatches=1)):
            new=copy.deepcopy(old);mutate(new)
            with self.assertRaises(ValueError):compare(old,new)
