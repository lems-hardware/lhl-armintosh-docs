import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import state_codegen


class AdmissionTests(unittest.TestCase):
    def test_rejects_unknown_reserved_and_out_of_range_words(self):
        for words in [[], [0xffffffff], [1<<32], [-1], [0x4a008000], [0x12c00000]]:
            with self.subTest(words=words), self.assertRaises(ValueError):
                state_codegen.emit(words)

    def test_rejects_branch_targets_outside_program(self):
        for words in [[0x14000002], [0x17ffffff], [0x54000041]]:
            with self.subTest(words=words), self.assertRaises(ValueError):
                state_codegen.emit(words)
