import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('compare', Path(__file__).resolve().parents[1] / 'tools/compare.py')
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class RegressionTests(unittest.TestCase):
    def fixture(self):
        d = {field: 1 for field in ['schema', 'scope', 'host', 'iterations', 'seed',
                                   'warmup_iterations', 'sources', 'binaries', 'tools']}
        d['summary'] = {'integer': {b: {'median_ns': 100} for b in ['native', 'qemu_tcg_user']}}
        return d

    def test_detects_deliberate_slowdown(self):
        old = self.fixture()
        new = copy.deepcopy(old)
        new['summary']['integer']['qemu_tcg_user']['median_ns'] = 150
        self.assertTrue(c.compare(old, new, 10)[0])
        self.assertFalse(c.compare(old, old, 10)[0])

    def test_refuses_different_hardware(self):
        old = self.fixture()
        new = copy.deepcopy(old)
        new['host'] = 2
        with self.assertRaises(ValueError):
            c.compare(old, new, 10)
