import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import execution_suite
import state_codegen

class ExecutionTests(unittest.TestCase):
    def test_dispatch_options_and_indirect_instructions_are_admitted(self):
        for mode,options in execution_suite.MODES.items():
            with self.subTest(mode=mode):
                asm=state_codegen.emit([0xd63f03c0,0xd61f00a0,0xd65f03c0],**options)
                self.assertIn('.Ldispatch:',asm)
                if options['dispatch']=='table':self.assertIn('.long .Li0-.Ltargets',asm)
        with self.assertRaises(ValueError):state_codegen.emit([0xd503201f],dispatch='unknown')

    def test_random_flow_generation_is_reproducible_and_admitted(self):
        cases=list(execution_suite.random_programs(42,10))
        self.assertEqual(cases,list(execution_suite.random_programs(42,10)))
        self.assertNotEqual(cases,list(execution_suite.random_programs(43,10)))
        for _,words in cases:
            for options in execution_suite.MODES.values():state_codegen.emit(words,**options)
