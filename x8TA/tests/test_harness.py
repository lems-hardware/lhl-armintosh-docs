import importlib.util
from pathlib import Path
import struct
import unittest
import tempfile

spec = importlib.util.spec_from_file_location('baseline', Path(__file__).resolve().parents[1] / 'tools/baseline.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class ProtocolTests(unittest.TestCase):
    def test_explicit_tool_preserves_driver_symlink_name(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'lld'
            target.write_text('placeholder')
            driver = Path(d) / 'ld.lld'
            driver.symlink_to(target)
            self.assertEqual(b.tool('ld.lld', str(driver)), str(driver))

    def test_reject_truncated_and_extra_output(self):
        for size in [0, 8, 23, 25, 48]:
            with self.assertRaises(ValueError):
                b.decode(bytes(size), 1)

    def test_reject_wrong_work_amount(self):
        with self.assertRaises(ValueError):
            b.decode(struct.pack('<QQQ', 42, 100, 9), 10)

    def test_zero_iterations_integer_preserves_seed(self):
        self.assertEqual(b.reference(0, b.MASK, 0), b.MASK)


if __name__ == '__main__':
    unittest.main()
