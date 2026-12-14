import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import codegen_bench


class AdmissionTests(unittest.TestCase):
    def test_unsupported_or_modified_programs_are_rejected(self):
        for program in [[], [0xffffffff], codegen_bench.words(False)[:-1],
                        codegen_bench.words(True)[:-1] + [0x14000000]]:
            with self.subTest(program=program), self.assertRaises(ValueError):
                codegen_bench.translate(program)
