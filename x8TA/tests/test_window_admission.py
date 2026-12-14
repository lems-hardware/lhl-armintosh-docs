from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import state_codegen

class WindowAdmissionTests(unittest.TestCase):
    def test_rejects_incompatible_or_invalid_permission_spans(self):
        for value in ((0,0),(4096,0),(-4096,4096),(0,8192),(1,4096),(0,4095),(0,),('0',4096),1,False):
            with self.subTest(value=value),self.assertRaises(ValueError):
                state_codegen.emit([0xf9400280],paged=True,memory_size=4096,rw_window=value)
        with self.assertRaises(ValueError):state_codegen.emit([0xf9400280],memory_size=4096,rw_window=(0,4096))
