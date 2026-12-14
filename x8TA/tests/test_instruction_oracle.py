import importlib.util
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location('instruction_oracle', TOOLS / 'instruction_oracle.py')
oracle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oracle)


class OracleAcceptanceTests(unittest.TestCase):
    def test_equal_but_empty_or_truncated_outputs_fail(self):
        for size in (0, 1, oracle.RECORD_BYTES - 1, oracle.RECORD_BYTES + 1):
            with self.subTest(size=size), self.assertRaises(RuntimeError):
                oracle.validate_outputs(bytes(size), bytes(size), 1)
        with self.assertRaises(RuntimeError):
            oracle.validate_outputs(b'', b'', 0)

    def test_mutations_in_every_compared_state_region_fail(self):
        expected = bytes(oracle.RECORD_BYTES * 2)
        for offset in (0, 240, 248, 256, 264, 272, 280, 288, 799, 800, 1055, 2111):
            actual = bytearray(expected)
            actual[offset] = 1
            with self.subTest(offset=offset), self.assertRaisesRegex(RuntimeError, 'state mismatch'):
                oracle.validate_outputs(expected, actual, 2)

    def test_nonzero_oracle_exit_is_fatal(self):
        with self.assertRaisesRegex(RuntimeError, 'failed \\(7\\)'):
            oracle.invoke([sys.executable, '-c', 'import sys; sys.exit(7)'])


if __name__ == '__main__':
    unittest.main()
