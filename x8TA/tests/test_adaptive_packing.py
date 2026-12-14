import sys
from pathlib import Path
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import adaptive_packing
import simd_packing
import state_codegen
from elf_runtime import Runtime

def add(rd,rn,rm,q=True):return 0x0e208400|(int(q)<<30)|(2<<22)|(rm<<16)|(rn<<5)|rd

class AdaptivePackingTests(unittest.TestCase):
    def test_nonadjacent_partners_come_from_operands(self):
        words=[add(7,7,3),add(19,19,28)]
        p=adaptive_packing.plan(words)
        self.assertIn(0,p['fusions'])
        self.assertIn([7,19],p['pairing'])
        asm=state_codegen.emit(words,simd_mode='adaptive')
        self.assertIn('vpaddd %ymm',asm)
        self.assertIn('.Li1:',asm)

    def test_forward_dependency_and_duplicate_destination_not_fused(self):
        for second in [add(19,7,28),add(7,19,28)]:
            self.assertFalse(adaptive_packing.plan([add(7,7,3),second])['fusions'])

    def test_no_overlapping_instruction_fusions(self):
        words=[add(i,i,(i+4)%8) for i in range(4)]
        starts=adaptive_packing.plan(words)['fusions']
        self.assertTrue(all(i+1 not in starts for i in starts))

    def test_merge_rejects_conflicting_partner_or_orientation(self):
        self.assertIsNone(adaptive_packing.merge(((7,19),),((7,28),)))
        self.assertIsNone(adaptive_packing.merge(((7,19),),((19,7),)))

    def test_unpaired_half_width_work_stays_in_individual_registers(self):
        words=[add(7,7,3,False)]
        p=adaptive_packing.plan(words)
        self.assertFalse(p['groups'])
        asm=state_codegen.emit(words,simd_mode='adaptive',batch_budget=False)
        self.assertIn('vmovq %xmm',asm)
        self.assertNotIn('vinserti128',asm)

    def test_precise_mode_is_unfused(self):
        asm=state_codegen.emit([add(7,7,3),add(19,19,28)],simd_mode='adaptive',batch_budget=False)
        self.assertNotIn('vpaddd %ymm',asm)

    def test_allocated_units_are_disjoint_and_bounded(self):
        words=[add(i,i,(i+2)%32) for i in range(32)]
        p=simd_packing.plan(words,'adaptive');members=list(p['registers'])
        for g in p['groups']:members+=g['members']
        self.assertEqual(len(members),len(set(members)))
        self.assertLessEqual(len(p['groups'])+len(p['registers']),14)
        self.assertTrue(all(value['host'] is not None for f in p['fusions'].values() for value in f.values()))

    def test_runtime_gates_usable_avx2(self):
        with self.assertRaisesRegex(ValueError,'caller-verified AVX2'):
            Runtime(SimpleNamespace(entry=0),None,None,None,compiler_options={'simd_mode':'adaptive'})

    def test_permuted_full_pressure_keeps_every_pair_resident(self):
        permutation=[(11*n+7)%32 for n in range(32)]
        words=[add(permutation[i],permutation[i],permutation[(i+2)%32]) for i in range(32)]
        p=adaptive_packing.plan(words)
        self.assertEqual({tuple(edge) for edge in p['pairing']},{tuple(g['members']) for g in p['groups']})
        self.assertLessEqual(len(p['groups']),14)
