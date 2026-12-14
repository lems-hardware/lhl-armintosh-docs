import sys
from pathlib import Path
import unittest
from types import SimpleNamespace
from elf_runtime import Runtime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import simd_packing
import state_codegen

class PackingTests(unittest.TestCase):
    PAIR=[0x4e228400,0x4e238421] # ADD V0.16B,V0.16B,V2.16B; V1,V1,V3
    def test_retains_both_guest_halves(self):
        p=simd_packing.plan(self.PAIR,'packed')
        self.assertEqual(len(p['pairs']),2)
        self.assertIn(0,p['fusions'])
        asm=state_codegen.emit(self.PAIR,simd_mode='packed')
        self.assertIn('vpaddb %ymm',asm)
        self.assertIn('vzeroupper',asm)
        self.assertIn('.Li1:',asm) # independent entry survives pairing

    def test_precise_mode_never_combines_guest_instructions(self):
        asm=state_codegen.emit(self.PAIR,simd_mode='packed',batch_budget=False)
        self.assertNotIn('vpaddb %ymm',asm)

    def test_shape_and_dependency_mismatch_do_not_combine(self):
        for second in [0x6e238421,0x4e238401,0x0e238421]:
            self.assertFalse(simd_packing.plan([self.PAIR[0],second],'packed')['fusions'])

    def test_modes_reject_typo(self):
        with self.assertRaises(ValueError):state_codegen.emit(self.PAIR,simd_mode='avx512')

    def test_packed_single_write_preserves_other_half(self):
        asm=state_codegen.emit(self.PAIR[:1],simd_mode='packed',batch_budget=False)
        self.assertIn('vinserti128 $0,',asm)

    def test_auto_retains_sse_for_unpaired_in_place_work(self):
        self.assertEqual(simd_packing.plan(self.PAIR[:1],'auto')['mode'],'sse2')

    def test_runtime_requires_verified_avx2_capability(self):
        for mode in ('avx2','packed','auto'):
            with self.subTest(mode=mode),self.assertRaisesRegex(ValueError,'caller-verified AVX2'):
                Runtime(SimpleNamespace(entry=0),None,None,None,compiler_options={'simd_mode':mode})
